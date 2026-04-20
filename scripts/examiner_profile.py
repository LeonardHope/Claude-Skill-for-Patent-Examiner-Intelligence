"""profile_examiner — the data-layer orchestrator.

Fetches an examiner's docket from the USPTO ODP API, paginates through all
matching applications in the specified years window + art unit, and returns
a structured ``profile_dict`` with provenance.

For the V1 thin slice, this only returns the raw docket — a list of apps
with metadata, plus sample_size and status breakdown wrapped in provenance
structs. Deeper analysis (rejection fingerprint, citation fingerprint,
disposition histogram, Action Kits, tells extraction) is layered on top in
later commits.

The dashboard renderer and the Markdown headline renderer both consume the
same profile_dict. Claude in conversation does the qualitative synthesis
(Short Version, Action Kit content, tells extraction) by reading the dict's
raw material — no LLM calls from Python.
"""

from __future__ import annotations

import time
from collections import Counter
from datetime import datetime, timezone, timedelta
from typing import Optional

from scripts.uspto.patent_search import search_patents

from scripts import cache
from scripts.appeal_posture import fetch_appeal_posture
from scripts.rejection_fingerprint import fetch_rejection_fingerprint
from scripts.citation_fingerprint import fetch_citation_fingerprint
from scripts.disposition_stats import compute_disposition_stats
from scripts.winning_patterns import fetch_winning_patterns
from scripts.action_kits import generate_action_kits
from scripts.synthesis_101 import synthesize_101_patterns
from scripts.verbatim_plays import fetch_verbatim_plays
from scripts.claim_comparator import find_twin_cases
from scripts.confidence import compute_confidence
from scripts.continuity import fetch_continuity_patterns
from scripts.rce_patterns import fetch_rce_patterns


# ── Provenance helpers ────────────────────────────────────────────────

def _provenance(value, source_apps, source_calls, threshold, what_would_change_it):
    """Wrap a metric value with its reasoning-trace provenance struct.

    Every metric in the profile_dict is wrapped in this shape so the
    dashboard's "Why" buttons have real data to surface. The keys match
    DESIGN.md's "Reasoning trace as a first-class principle" section.
    """
    return {
        "value": value,
        "source_apps": source_apps,
        "source_calls": source_calls,
        "threshold": threshold,
        "what_would_change_it": what_would_change_it,
    }


# ── Data extraction helpers ───────────────────────────────────────────

def _compute_effective_range(apps: list) -> dict:
    """Compute the actual data window covered by the app list.

    The "requested" date range (``date_range`` in the profile dict) is what
    the caller asked for — typically a 5-year window ending today. The
    **effective** range is what the data *actually* covers once the API
    responds: the earliest and latest filing dates in the returned apps.

    For a new examiner whose earliest assignment is only 2 years back, the
    effective range is narrower than the requested range. Displaying the
    requested range in the UI would mislead the user into thinking they
    have 5 years of data when they have 2. The dashboard shows the
    effective range to avoid that.

    Returns a dict with:
        ``from``, ``to``: ISO-date strings (earliest and latest filingDate)
        ``span_days``: total span in days
        ``span_years``: span as a float (years, with one-decimal precision)
        ``span_months_only``: whole-month span for short ranges (<1 year)
        ``span_description``: human-readable, e.g. "~3 years" or "~8 months"
        ``pretty_from``, ``pretty_to``: short-format labels like "Jun 2022"

    If the app list is empty, returns a dict with all fields set to ``None``.
    """
    from datetime import datetime as _dt

    dates = [a.get("filing_date", "") for a in apps if a.get("filing_date")]
    if not dates:
        return {
            "from": None, "to": None,
            "span_days": None, "span_years": None, "span_months_only": None,
            "span_description": None,
            "pretty_from": None, "pretty_to": None,
        }

    from_date = min(dates)
    to_date = max(dates)

    try:
        f = _dt.fromisoformat(from_date)
        t = _dt.fromisoformat(to_date)
    except (ValueError, TypeError):
        return {
            "from": from_date, "to": to_date,
            "span_days": None, "span_years": None, "span_months_only": None,
            "span_description": None,
            "pretty_from": from_date, "pretty_to": to_date,
        }

    span_days = max((t - f).days, 0)
    span_years = round(span_days / 365.25, 1)
    span_months_only = round(span_days / 30.44)

    if span_years >= 1.0:
        span_description = f"~{span_years:g} years"
    elif span_months_only >= 1:
        span_description = f"~{span_months_only} months"
    else:
        span_description = "less than 1 month"

    _months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
               "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    pretty_from = f"{_months[f.month - 1]} {f.year}"
    pretty_to = f"{_months[t.month - 1]} {t.year}"

    return {
        "from": from_date,
        "to": to_date,
        "span_days": span_days,
        "span_years": span_years,
        "span_months_only": span_months_only,
        "span_description": span_description,
        "pretty_from": pretty_from,
        "pretty_to": pretty_to,
    }


def status_bucket(status: str) -> str:
    """Classify a raw ODP status string into a coarse bucket.

    Buckets: ``'allowed'``, ``'pending'``, ``'abandoned'``, ``'other'``.
    This is a thin first-pass categorization, not a full disposition
    analysis — that lives in the future ``disposition_stats`` module.
    Exported (not underscore-prefixed) so the renderer can reuse it via
    import rather than duplicating the keyword list.

    **Order matters.** Abandoned is checked before allowed because a
    status like *"Abandoned -- Failure to Pay Issue Fee"* contains both
    an abandonment signal and the substring "issue fee"; the abandonment
    outcome wins because the case is, in fact, abandoned.
    """
    s = (status or "").lower()
    # Abandoned / terminated states (checked first — see docstring).
    # Use "abandon" not "abandoned" so that both "Abandoned --" and
    # "Notice of Abandonment" match (abandonment ⊄ abandoned as substring).
    if any(kw in s for kw in ("abandon", "expired", "terminated")):
        return "abandoned"
    # Allowed / granted states
    if any(kw in s for kw in (
        "patented", "allowance", "allowed", "granted", "issued", "issue fee",
    )):
        return "allowed"
    # Active prosecution states. Note: "advisory action" catches states
    # like "Advisory Action Counted, Not Yet Mailed" which are active
    # prosecution (the examiner has counted an advisory action response
    # after a final rejection). "notice of" is safe here because
    # Notice-of-Allowance and Notice-of-Abandonment are already caught
    # by the higher-priority allowed/abandoned branches above.
    if any(kw in s for kw in (
        "docketed", "non final", "nonfinal", "non-final", "final rejection",
        "office action", "response", "examiner", "exam", "appeal", "rce",
        "amendment", "pending", "pre-exam", "awaiting", "reply",
        "request for continued examination", "ready for examination",
        "advisory action", "notice of",
    )):
        return "pending"
    return "other"


def _extract_app(app: dict) -> dict:
    """Flatten the ODP app response into the dict shape the profile stores.

    Includes a pre-computed ``status_bucket`` so downstream consumers
    (dashboard renderer, chat formatter, disposition stats) can read the
    bucket directly instead of re-running the classifier.
    """
    meta = app.get("applicationMetaData", {})
    status = meta.get("applicationStatusDescriptionText", "") or ""
    return {
        "application_number": app.get("applicationNumberText", ""),
        "title": meta.get("inventionTitle", ""),
        "status": status,
        "status_bucket": status_bucket(status),
        "filing_date": meta.get("filingDate", ""),
        "grant_date": meta.get("grantDate", ""),
        "patent_number": meta.get("patentNumber", ""),
        "examiner": (meta.get("examinerNameText") or "").strip(),
        "art_unit": meta.get("groupArtUnitNumber", ""),
        "cpc": sorted({str(c) for c in meta.get("cpcClassificationBag", []) if c}),
    }


# ── Main orchestrator ─────────────────────────────────────────────────

def profile_examiner(
    examiner: str,
    art_unit: str,
    years: int = 5,
    claims: Optional[str] = None,
    cpc: Optional[str] = None,
    use_cache: bool = True,
    page_size: int = 100,
    max_apps: int = 1000,
    max_101_examples: int = 10,
) -> dict:
    """Build a profile dict for a USPTO examiner in a given art unit.

    Args:
        examiner: Examiner name as it appears in ODP's
            ``applicationMetaData.examinerNameText`` (typically "Last, First").
        art_unit: Art unit number, e.g. "2144".
        years: Years of history to include (default 5).
        claims: Optional independent claim text for twin-case matching
            (not used in the thin slice).
        cpc: Optional CPC subclass filter (not used in the thin slice).
        use_cache: If True, return a cached profile if one exists and is
            less than 30 days old.
        page_size: Results per paginated API request.
        max_apps: Safety cap to prevent unbounded loops on very prolific
            examiners. Defaults to 1000, which covers any reasonable
            examiner's 5-year docket.

    Returns:
        A profile dict with the shape:
        {
            "examiner": str,
            "art_unit": str,
            "years": int,
            "generated_at": str,  # ISO-8601 UTC
            "cache_key": str | None,
            "apps": list of dicts,
            "metrics": dict of provenance-wrapped metrics,
            "_meta": dict with api_calls, total_duration_seconds, etc.
        }
    """
    # Check cache first
    if use_cache:
        cached = cache.load(examiner, art_unit, years)
        if cached is not None:
            cached.setdefault("_meta", {})["from_cache"] = True
            return cached

    start_time = time.time()
    api_calls: list[dict] = []

    # Build the date range filter
    now = datetime.now(timezone.utc)
    end_date = now.strftime("%Y-%m-%d")
    start_date = (now - timedelta(days=365 * years)).strftime("%Y-%m-%d")

    # Query: examiner name (exact match via field-scoped query) + art unit filter + date range
    q = f'applicationMetaData.examinerNameText:"{examiner}"'
    filters = [
        {
            "name": "applicationMetaData.groupArtUnitNumber",
            "value": [str(art_unit)],
        }
    ]
    range_filters = [
        {
            "field": "applicationMetaData.filingDate",
            "valueFrom": start_date,
            "valueTo": end_date,
        }
    ]

    # Paginate through all results
    all_apps: list[dict] = []
    offset = 0
    total_in_api: Optional[int] = None

    while True:
        call_start = time.time()
        call_label = (
            f"search_patents(examiner={examiner!r}, au={art_unit}, "
            f"filingDate=[{start_date}..{end_date}], offset={offset})"
        )
        try:
            resp = search_patents(
                q=q,
                filters=filters,
                range_filters=range_filters,
                limit=page_size,
                offset=offset,
            )
        except Exception as e:
            api_calls.append({
                "call": call_label,
                "duration_s": round(time.time() - call_start, 3),
                "error": str(e),
            })
            # Partial result is still useful — return what we have
            break

        batch = resp.get("patentFileWrapperDataBag", []) if isinstance(resp, dict) else []
        api_calls.append({
            "call": call_label,
            "duration_s": round(time.time() - call_start, 3),
            "returned": len(batch),
        })

        if total_in_api is None and isinstance(resp, dict):
            total_in_api = resp.get("count", 0)

        if not batch:
            break

        for app in batch:
            all_apps.append(_extract_app(app))

        offset += page_size
        if total_in_api is not None and offset >= total_in_api:
            break
        if offset >= max_apps:
            break

    # Derive a simple status breakdown (coarse buckets for the thin slice)
    status_buckets = Counter(a["status_bucket"] for a in all_apps)

    # §5 Appeal Posture — PTAB appeal decisions joined to the docket by
    # application number. This is one of the few "free" lookups in the
    # design: the PTAB endpoint supports batched field-scoped queries, so
    # the whole docket costs 2-5 extra API calls regardless of size.
    appeal_posture = fetch_appeal_posture(all_apps, examiner=examiner, art_unit=art_unit)
    api_calls.extend(appeal_posture.get("api_calls", []))

    # §1 Rejection Fingerprint — per-app iteration through the rejections
    # DSAPI. This is the big latency driver — one API call per app in the
    # docket, rate-limited to ~30/min. A 41-app docket takes ~60-90 seconds
    # on a fresh run; cached profiles skip this entirely.
    rejection_fingerprint = fetch_rejection_fingerprint(all_apps, verbose=True)
    api_calls.extend(rejection_fingerprint.get("api_calls", []))

    # §2 Citation Fingerprint — per-app iteration through the citations
    # DSAPI. Similar latency profile to the rejection fingerprint (~1
    # API call per app). Identifies top-cited references, kryptonite
    # (never overcome), and paper tigers (never blocked allowance).
    citation_fingerprint = fetch_citation_fingerprint(all_apps, verbose=True)
    api_calls.extend(citation_fingerprint.get("api_calls", []))

    # Continuity chains — parent/child continuation relationships across
    # the docket. ~1 API call per app. Tells whether this examiner's
    # docket is continuation-heavy (applicants working around him) and
    # how CONs fare vs. Originals.
    continuity = fetch_continuity_patterns(all_apps, verbose=True)
    api_calls.extend(continuity.get("api_calls", []))

    # Compute the EFFECTIVE data window from the filing dates in the docket.
    # This is the range the data actually covers, which can be narrower than
    # the requested window (e.g., a newer examiner whose earliest assignment
    # is only 2–3 years back, even though `years=5` was requested).
    effective_range = _compute_effective_range(all_apps)

    canonical_source_call = (
        f'search_patents(q="applicationMetaData.examinerNameText:{examiner}"'
        f", art_unit={art_unit}"
        f", filingDate=[{start_date}..{end_date}])"
    )

    profile = {
        "examiner": examiner,
        "art_unit": art_unit,
        "years": years,
        "generated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "cache_key": None,  # set by cache.save()
        "date_range": {
            # What the caller asked for — the 5-year window ending today
            "from": start_date,
            "to": end_date,
        },
        "effective_date_range": effective_range,  # What the data actually covers
        "apps": all_apps,
        "appeal_posture": appeal_posture,  # §5 — PTAB appeal decisions for this docket
        "continuity": continuity,  # parent/child continuation relationships
        "rejection_fingerprint": rejection_fingerprint,  # §1 — per-app rejection analysis
        "citation_fingerprint": citation_fingerprint,  # §2 — per-app citation analysis
        # §4 disposition_stats is computed AFTER the profile dict is built
        # (it reads from both apps and rejection_fingerprint). Placeholder
        # here; filled in below.
        "disposition_stats": None,
        "metrics": {
            "sample_size": _provenance(
                value=len(all_apps),
                source_apps=[a["application_number"] for a in all_apps],
                source_calls=[canonical_source_call],
                threshold=(
                    f"apps where examinerNameText matches '{examiner}' AND "
                    f"groupArtUnitNumber={art_unit} AND "
                    f"filingDate in [{start_date}, {end_date}]"
                ),
                what_would_change_it=(
                    "different examiner name spelling, different art unit, "
                    "different years window, examiner rename events"
                ),
            ),
            "total_in_api": _provenance(
                value=total_in_api or 0,
                source_apps=[],
                source_calls=[canonical_source_call],
                threshold="count field from the first paginated response",
                what_would_change_it="API data freshness; pagination completeness",
            ),
            "status_breakdown": _provenance(
                value=dict(status_buckets),
                source_apps=[a["application_number"] for a in all_apps],
                source_calls=[canonical_source_call],
                threshold=(
                    "coarse bucket classification of applicationStatusDescriptionText "
                    "into allowed/pending/abandoned/other — thin-slice heuristic, "
                    "not the full disposition analysis"
                ),
                what_would_change_it=(
                    "status text changes as prosecution progresses; "
                    "finer bucketing in the full disposition_stats module"
                ),
            ),
        },
        "_meta": {
            "api_calls": api_calls,
            "total_api_calls": len(api_calls),
            "total_duration_seconds": round(time.time() - start_time, 3),
            "from_cache": False,
            "page_size": page_size,
            "max_apps": max_apps,
        },
    }

    # Winning Patterns — what applicants did to get allowed. Only fetches
    # file wrapper documents for ALLOWED apps (not the full docket), so
    # cost is proportional to the allowance rate — a low-allowance
    # examiner with 5 allowed apps adds ~5 API calls.
    # Runs BEFORE disposition_stats so the first-action allowance count
    # can be cross-checked against the file wrapper (DSAPI rejections
    # have a ~180-day indexing lag that causes disposition to overcount
    # first-action allowances by treating recent-OA apps as "no rejections").
    winning = fetch_winning_patterns(all_apps, rejection_fingerprint, verbose=True)
    api_calls.extend(winning.get("api_calls", []))
    profile["winning_patterns"] = winning

    # RCE patterns — extends winning_patterns to also scan abandoned apps
    # for RCE counts. Answers "do applicants file RCEs with this examiner
    # and still abandon?" and the combined outcome-by-RCE-count view.
    # Cost: ~1 API call per abandoned app.
    rce = fetch_rce_patterns(all_apps, winning, verbose=True)
    api_calls.extend(rce.get("api_calls", []))
    profile["rce_patterns"] = rce

    # §4 Disposition Stats — computed from the assembled profile dict
    # (reads apps + rejection_fingerprint + winning_patterns, no new API calls).
    profile["disposition_stats"] = compute_disposition_stats(profile)
    # Update api call count since we added more calls after initial profile build
    profile["_meta"]["api_calls"] = api_calls
    profile["_meta"]["total_api_calls"] = len(api_calls)
    profile["_meta"]["total_duration_seconds"] = round(time.time() - start_time, 3)

    # §6 Twin Cases — CPC-based matching against the user's application.
    # Only computed when CPC codes are provided (via context resolution
    # or explicit parameter). Zero additional API calls.
    if cpc:
        cpc_list = [cpc] if isinstance(cpc, str) else cpc
        profile["twin_cases"] = find_twin_cases(
            user_cpc=cpc_list,
            user_app_number=None,  # filled by Claude when invoking with an app number
            profile=profile,
        )
    else:
        profile["twin_cases"] = None

    # V2: Verbatim Plays — download and OCR the applicant's winning
    # responses for each allowed app. This is the most expensive step
    # (PDF downloads at 4/min) but produces the highest-value insight:
    # the exact words that convinced this examiner.
    try:
        verbatim = fetch_verbatim_plays(
            all_apps, winning, rejection_fingerprint, verbose=True,
            max_101_examples=max_101_examples,
        )
        api_calls.extend(verbatim.get("api_calls", []))
        profile["verbatim_plays"] = verbatim
    except (ImportError, RuntimeError) as e:
        # OCR dependencies not installed — skip V2 gracefully
        profile["verbatim_plays"] = None
        if True:  # verbose
            import sys
            print(f"  [verbatim plays] skipped: {e}", file=sys.stderr)

    # Update api call count after V2
    profile["_meta"]["api_calls"] = api_calls
    profile["_meta"]["total_api_calls"] = len(api_calls)
    profile["_meta"]["total_duration_seconds"] = round(time.time() - start_time, 3)

    # §101 Synthesis — extract claim 1 text from each §101-overcoming
    # amendment so the attorney can see the structural pattern across
    # successful cases. This is the foundation for Claude's amendment
    # suggestions when invoked in conversation.
    if profile.get("verbatim_plays"):
        profile["synthesis_101"] = synthesize_101_patterns(profile["verbatim_plays"])
    else:
        profile["synthesis_101"] = None

    # Action Kits — data-driven recommendations from the profile data.
    # Always available in the dashboard even when emailed to non-Claude users.
    profile["action_kits"] = generate_action_kits(profile)

    # §7 Confidence & Data Quality — red flags and overall confidence
    # assessment. Computed last since it reads from all other modules.
    profile["confidence"] = compute_confidence(profile)

    # Save to cache (best-effort)
    try:
        cache.save(profile)
    except OSError:
        pass

    return profile
