"""Appeal posture module (§5 of DESIGN.md).

Given an examiner's docket (list of apps), find any PTAB appeal decisions
that reference those apps and summarize outcome distribution, grounds
distribution, reversal rate, and appeal rate.

The PTAB appeal search endpoint supports field-scoped queries on
``appellantData.applicationNumberText`` — so a full cross-reference costs
only one API call per batch of 20 app numbers (URL-length safety bound),
which is typically 2–5 API calls for a whole docket. Essentially free
PTAB posture data without any per-app iteration.

Everything that lands in the profile dict is wrapped in the reasoning
trace provenance struct ``{value, source_apps, source_calls, threshold,
what_would_change_it}`` so the dashboard's "Why" buttons have real data
to surface.

For examiners with no appeals in their docket (common for newer
examiners since appeals take ~2 years to work through PTAB), the module
returns an empty-but-structured posture dict that the renderer treats
as "no appeal data yet" rather than an error.
"""

from __future__ import annotations

import time
from collections import Counter
from typing import Optional

from scripts.uspto.ptab_search import search_appeal_decisions

_BATCH_SIZE = 20                    # URL-length safety bound for OR'd app nums
_MAX_RECORDS_PER_BATCH = 100        # PTAB API's hard cap is 100 per request — 200 returns 400
_SMALL_SAMPLE_THRESHOLD = 10        # below this, reversal rate is flagged unreliable


# ── Provenance helper ────────────────────────────────────────────────

def _provenance(value, source_apps, source_calls, threshold, what_would_change_it):
    return {
        "value": value,
        "source_apps": source_apps,
        "source_calls": source_calls,
        "threshold": threshold,
        "what_would_change_it": what_would_change_it,
    }


# ── Main entry point ─────────────────────────────────────────────────

def fetch_appeal_posture(apps: list) -> dict:
    """Fetch PTAB appeal decisions for the given apps and summarize.

    Args:
        apps: List of app dicts from ``profile_examiner``'s ``all_apps``.
              Each must have an ``application_number`` key.

    Returns:
        An appeal posture dict with the following keys, all wrapped in
        reasoning-trace provenance where applicable:

        - ``total_apps`` — int, size of the input docket
        - ``appeals_found`` — int, unique apps with at least one appeal
        - ``appeals`` — list of appeal records (full decision data)
        - ``outcome_distribution`` — provenance dict {outcome: count}
        - ``grounds_distribution`` — provenance dict {ground: count}
        - ``reversal_rate`` — float or None (reversed / total decided)
        - ``reversal_rate_metric`` — provenance dict wrapping the above
        - ``appeal_rate`` — float (appeals_found / total_apps)
        - ``appeal_rate_metric`` — provenance dict wrapping the above
        - ``small_sample`` — bool, True if <10 decided appeals
        - ``api_calls`` — list of call records (for the profile ``_meta``)
    """
    app_nums = [a.get("application_number", "") for a in apps if a.get("application_number")]

    if not app_nums:
        return _empty_posture(total_apps=0)

    found_records = []
    api_calls = []

    # Batch the app numbers into groups of _BATCH_SIZE to keep URL length
    # reasonable. Each batch becomes one field-scoped OR query.
    for i in range(0, len(app_nums), _BATCH_SIZE):
        chunk = app_nums[i:i + _BATCH_SIZE]
        batch_q = (
            "appellantData.applicationNumberText:("
            + " OR ".join(chunk)
            + ")"
        )
        call_label = f"search_appeal_decisions(batch {i // _BATCH_SIZE + 1}, {len(chunk)} apps)"
        call_start = time.time()
        try:
            resp = search_appeal_decisions(query=batch_q, limit=_MAX_RECORDS_PER_BATCH)
        except Exception as e:
            api_calls.append({
                "call": call_label,
                "duration_s": round(time.time() - call_start, 3),
                "error": str(e),
            })
            continue

        batch_records = resp.get("patentAppealDataBag", []) if isinstance(resp, dict) else []
        api_calls.append({
            "call": call_label,
            "duration_s": round(time.time() - call_start, 3),
            "returned": len(batch_records),
        })

        # Defensive filter: only keep records whose app number is actually in
        # our chunk — the API's free-text matching could surface false positives
        # that we should drop.
        chunk_set = set(chunk)
        for r in batch_records:
            an = r.get("appellantData", {}).get("applicationNumberText", "")
            if an in chunk_set:
                found_records.append(r)

    # An app can produce multiple appeal records (Decision + Rehearing + Request).
    # For reversal-rate counting we want one final outcome per app — pick the
    # record with the latest ``decisionIssueDate`` per app number.
    by_app: dict[str, tuple[str, dict]] = {}
    for r in found_records:
        an = r.get("appellantData", {}).get("applicationNumberText", "")
        d = r.get("decisionData", {}).get("decisionIssueDate", "") or ""
        existing = by_app.get(an)
        if existing is None or d > existing[0]:
            by_app[an] = (d, r)

    final_decisions = [t[1] for t in by_app.values()]

    # Outcome + grounds distributions
    outcomes: Counter = Counter()
    grounds: Counter = Counter()
    for r in final_decisions:
        d = r.get("decisionData", {})
        outcomes[d.get("appealOutcomeCategory") or "Unknown"] += 1
        for g in d.get("issueTypeBag", []) or []:
            label = f"§{g}" if str(g).isdigit() else str(g)
            grounds[label] += 1

    total_decided = sum(outcomes.values())
    reversed_count = outcomes.get("Reversed", 0)
    reversal_rate = (reversed_count / total_decided) if total_decided > 0 else None
    appeal_rate = (len(by_app) / len(app_nums)) if app_nums else 0.0

    canonical_call = (
        f"search_appeal_decisions("
        f"appellantData.applicationNumberText batched OR over "
        f"{len(app_nums)} apps)"
    )

    return {
        "total_apps": len(app_nums),
        "appeals_found": len(by_app),
        "appeals": final_decisions,
        "outcome_distribution": _provenance(
            value=dict(outcomes),
            source_apps=list(by_app.keys()),
            source_calls=[canonical_call],
            threshold=(
                "PTAB appeal decision records joined to the examiner's docket "
                "by appellantData.applicationNumberText. Deduplicated to one "
                "final decision per app (latest decisionIssueDate)."
            ),
            what_would_change_it=(
                "Pending appeal decisions landing; new appellant filings; "
                "post-decision rehearing outcomes replacing prior final decisions."
            ),
        ),
        "grounds_distribution": _provenance(
            value=dict(grounds),
            source_apps=list(by_app.keys()),
            source_calls=[canonical_call],
            threshold=(
                "decisionData.issueTypeBag entries on each final decision — the "
                "statutory basis the Board ruled on (§101/§102/§103/§112/DP)."
            ),
            what_would_change_it=(
                "New decisions with different grounds; PTAB re-categorization "
                "of prior grounds."
            ),
        ),
        "reversal_rate": reversal_rate,
        "reversal_rate_metric": _provenance(
            value=reversal_rate,
            source_apps=list(by_app.keys()),
            source_calls=[canonical_call],
            threshold=(
                f"Count of 'Reversed' outcomes ({reversed_count}) divided by "
                f"total decided appeals ({total_decided}). "
                f"Reliable only when total decided ≥ {_SMALL_SAMPLE_THRESHOLD}."
            ),
            what_would_change_it="Any new final appeal decision.",
        ),
        "appeal_rate": appeal_rate,
        "appeal_rate_metric": _provenance(
            value=appeal_rate,
            source_apps=list(by_app.keys()),
            source_calls=[canonical_call],
            threshold=(
                f"Unique apps with at least one appeal ({len(by_app)}) divided "
                f"by total apps in docket ({len(app_nums)})."
            ),
            what_would_change_it="New appeals filed on existing cases in the docket.",
        ),
        "small_sample": total_decided < _SMALL_SAMPLE_THRESHOLD,
        "api_calls": api_calls,
    }


# ── Empty-state helper ───────────────────────────────────────────────

def _empty_posture(total_apps: int) -> dict:
    """Return a structurally-valid posture dict for the zero-apps case."""
    empty_prov = _provenance(
        value=None,
        source_apps=[],
        source_calls=[],
        threshold="no applications in docket to query",
        what_would_change_it="a non-empty docket",
    )
    return {
        "total_apps": total_apps,
        "appeals_found": 0,
        "appeals": [],
        "outcome_distribution": _provenance(
            value={}, source_apps=[], source_calls=[],
            threshold="no applications in docket to query",
            what_would_change_it="a non-empty docket",
        ),
        "grounds_distribution": _provenance(
            value={}, source_apps=[], source_calls=[],
            threshold="no applications in docket to query",
            what_would_change_it="a non-empty docket",
        ),
        "reversal_rate": None,
        "reversal_rate_metric": empty_prov,
        "appeal_rate": 0.0,
        "appeal_rate_metric": _provenance(
            value=0.0, source_apps=[], source_calls=[],
            threshold="no applications in docket",
            what_would_change_it="a non-empty docket",
        ),
        "small_sample": True,
        "api_calls": [],
    }
