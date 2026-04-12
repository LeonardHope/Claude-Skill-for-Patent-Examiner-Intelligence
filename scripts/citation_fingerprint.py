"""Citation fingerprint module (§2 of DESIGN.md).

Per-app iteration through the oa_citations DSAPI to identify:

- **Top-cited references** — which prior art this examiner reaches for
  most frequently
- **Kryptonite references** — cited in cases that ended up abandoned
  (applicant couldn't overcome)
- **Paper tigers** — cited frequently but in cases that got allowed
  (examiner used them but they didn't block allowance)
- **Patent vs. NPL ratio** — rough classification based on reference
  identifier format

Cross-references citation data with app status buckets to classify
each reference. All metrics wrapped in reasoning-trace provenance.
"""

from __future__ import annotations

import re
import sys
import time
from collections import Counter, defaultdict

from scripts.uspto.office_actions_search import search_office_action_citations

_PROGRESS_INTERVAL = 10
_TOP_N_REFS = 20  # how many top references to surface


# ── Provenance helper ────────────────────────────────────────────────

def _provenance(value, source_apps, source_calls, threshold, what_would_change_it):
    return {
        "value": value,
        "source_apps": source_apps,
        "source_calls": source_calls,
        "threshold": threshold,
        "what_would_change_it": what_would_change_it,
    }


# ── Reference parsing ────────────────────────────────────────────────

_US_PAT_RE = re.compile(r"US\s*\d{6,}", re.IGNORECASE)


def _normalize_ref(raw: str) -> str:
    """Normalize a reference identifier for deduplication.

    Strips leading/trailing whitespace, collapses internal whitespace,
    and lowercases for matching. The original casing is preserved in
    the first-seen form stored as the display name.
    """
    return " ".join(raw.strip().split()).lower()


def _is_patent_ref(raw: str) -> bool:
    """Heuristic: does this look like a US patent or publication?"""
    return bool(_US_PAT_RE.search(raw))


# ── Main entry point ─────────────────────────────────────────────────

def fetch_citation_fingerprint(apps: list, verbose: bool = False) -> dict:
    """Build a citation fingerprint from per-app iteration.

    Args:
        apps: List of app dicts from ``profile_examiner``'s ``all_apps``.
              Each must have ``application_number`` and ``status_bucket``.
        verbose: Print progress to stderr every ``_PROGRESS_INTERVAL`` apps.

    Returns:
        A citation fingerprint dict with:

        - ``total_citations`` — int (examiner-cited records with a ref)
        - ``total_apps_with_citations`` — int
        - ``top_references`` — list of dicts, top N by frequency
        - ``kryptonite`` — list of refs that appear only in abandoned apps
        - ``paper_tigers`` — list of refs that appear only in allowed apps
        - ``patent_vs_npl`` — {patent: N, npl: N}
        - ``api_calls`` — list of call records
    """
    if not apps:
        return _empty_fingerprint()

    api_calls = []
    # ref_key → {display_name, apps: set, legal_sections: Counter}
    ref_data: dict[str, dict] = {}
    # app_num → status_bucket for cross-referencing
    app_status = {a["application_number"]: a.get("status_bucket", "other") for a in apps}
    apps_with_citations: set[str] = set()
    total_citation_records = 0

    total_apps = len(apps)
    for idx, app in enumerate(apps):
        app_num = app.get("application_number", "")
        if not app_num:
            continue

        call_label = f"search_office_action_citations(app={app_num})"
        call_start = time.time()
        try:
            resp = search_office_action_citations(
                application_number=app_num, rows=200
            )
        except Exception as e:
            api_calls.append({
                "call": call_label,
                "duration_s": round(time.time() - call_start, 3),
                "error": str(e),
            })
            continue

        docs = (
            resp.get("response", {}).get("docs", [])
            if isinstance(resp, dict) else []
        )
        api_calls.append({
            "call": call_label,
            "duration_s": round(time.time() - call_start, 3),
            "returned": len(docs),
        })

        for doc in docs:
            raw_ref = (doc.get("referenceIdentifier") or "").strip()
            if not raw_ref:
                continue
            # Only count examiner-cited or OA-cited references (not
            # applicant-cited IDS references that happen to be in the
            # citation record but weren't part of the rejection)
            if not (doc.get("examinerCitedReferenceIndicator")
                    or doc.get("officeActionCitationReferenceIndicator")):
                continue

            total_citation_records += 1
            apps_with_citations.add(app_num)

            key = _normalize_ref(raw_ref)
            if key not in ref_data:
                ref_data[key] = {
                    "display_name": raw_ref.strip(),
                    "apps": set(),
                    "legal_sections": Counter(),
                    "is_patent": _is_patent_ref(raw_ref),
                }
            ref_data[key]["apps"].add(app_num)
            legal = doc.get("legalSectionCode", "")
            if legal:
                ref_data[key]["legal_sections"][legal] += 1

        if verbose and (idx + 1) % _PROGRESS_INTERVAL == 0:
            print(
                f"  [citation fingerprint] {idx + 1}/{total_apps} apps, "
                f"{total_citation_records} citations, "
                f"{len(ref_data)} unique refs",
                file=sys.stderr, flush=True,
            )

    # ── Build top references list ─────────────────────────────────
    sorted_refs = sorted(
        ref_data.values(),
        key=lambda r: len(r["apps"]),
        reverse=True,
    )

    top_refs = []
    for r in sorted_refs[:_TOP_N_REFS]:
        app_statuses = Counter(app_status.get(a, "other") for a in r["apps"])
        top_refs.append({
            "reference": r["display_name"],
            "app_count": len(r["apps"]),
            "is_patent": r["is_patent"],
            "legal_sections": dict(r["legal_sections"]),
            "app_statuses": dict(app_statuses),
        })

    # ── Kryptonite + paper tigers ─────────────────────────────────
    # Kryptonite: reference appears in ≥2 apps, ALL of which are abandoned
    # Paper tiger: reference appears in ≥2 apps, ALL of which are allowed
    kryptonite = []
    paper_tigers = []
    for r in sorted_refs:
        if len(r["apps"]) < 2:
            continue
        statuses = {app_status.get(a, "other") for a in r["apps"]}
        if statuses == {"abandoned"}:
            kryptonite.append({
                "reference": r["display_name"],
                "app_count": len(r["apps"]),
            })
        elif statuses == {"allowed"}:
            paper_tigers.append({
                "reference": r["display_name"],
                "app_count": len(r["apps"]),
            })

    # ── Patent vs NPL ────────────────────────────────────────────
    patent_count = sum(1 for r in ref_data.values() if r["is_patent"])
    npl_count = len(ref_data) - patent_count

    canonical_call = f"search_office_action_citations(per-app iteration over {total_apps} apps)"

    return {
        "total_citations": total_citation_records,
        "total_apps_with_citations": len(apps_with_citations),
        "unique_references": len(ref_data),
        "top_references": _provenance(
            value=top_refs,
            source_apps=sorted(apps_with_citations),
            source_calls=[canonical_call],
            threshold=(
                f"Top {_TOP_N_REFS} references by number of apps they appear "
                f"in. Filtered to examiner-cited or OA-cited records only "
                f"(applicant IDS submissions excluded). Each reference is "
                f"annotated with the status distribution of apps it appears "
                f"in (allowed/pending/abandoned)."
            ),
            what_would_change_it=(
                "New office actions citing different references; status changes "
                "on pending apps reclassifying a reference's outcome profile."
            ),
        ),
        "kryptonite": _provenance(
            value=kryptonite,
            source_apps=sorted(apps_with_citations),
            source_calls=[canonical_call],
            threshold=(
                "References appearing in 2+ apps where ALL of those apps are "
                "abandoned. These references were never overcome — applicants "
                "gave up on every case citing this reference."
            ),
            what_would_change_it=(
                "An abandoned app being revived; a pending app citing this "
                "reference being allowed."
            ),
        ),
        "paper_tigers": _provenance(
            value=paper_tigers,
            source_apps=sorted(apps_with_citations),
            source_calls=[canonical_call],
            threshold=(
                "References appearing in 2+ apps where ALL of those apps are "
                "allowed. The examiner cited these references but they never "
                "stopped an allowance."
            ),
            what_would_change_it=(
                "New apps citing these references that end up abandoned."
            ),
        ),
        "patent_vs_npl": _provenance(
            value={"patent": patent_count, "npl": npl_count},
            source_apps=sorted(apps_with_citations),
            source_calls=[canonical_call],
            threshold=(
                "Heuristic classification: references containing a US patent "
                f"number pattern are counted as patent ({patent_count}); "
                f"others as NPL ({npl_count})."
            ),
            what_would_change_it="New citations with different reference types.",
        ),
        "api_calls": api_calls,
    }


def _empty_fingerprint() -> dict:
    empty_prov = _provenance(
        value=[], source_apps=[], source_calls=[],
        threshold="no applications in docket",
        what_would_change_it="a non-empty docket",
    )
    return {
        "total_citations": 0,
        "total_apps_with_citations": 0,
        "unique_references": 0,
        "top_references": empty_prov,
        "kryptonite": _provenance([], [], [], "", ""),
        "paper_tigers": _provenance([], [], [], "", ""),
        "patent_vs_npl": _provenance({"patent": 0, "npl": 0}, [], [], "", ""),
        "api_calls": [],
    }
