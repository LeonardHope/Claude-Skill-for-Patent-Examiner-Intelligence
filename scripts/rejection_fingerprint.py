"""Rejection fingerprint module (§1 of DESIGN.md).

Per-app iteration through the oa_rejections DSAPI to build up the
examiner's rejection pattern:

- Total rejections across the docket
- Distribution by statutory basis (§101/§102/§103/§112/DP)
- First-action type distribution (the "opening shot" on each case)
- Multi-basis stacking rate (OAs with ≥2 statutory bases)
- Trend by submission year

All metrics are wrapped in the reasoning-trace provenance struct so
the dashboard's "Why" buttons have real data to surface.

This is the first module to use the per-app iteration pattern — later
modules (citation fingerprint, disposition stats) will reuse it. For
a 41-app docket like XIE's, expect ~60-90 seconds on a fresh run
(rate-limited to ~30 ODP calls/min). Subsequent runs are cache hits
at the profile level, so near-instant.
"""

from __future__ import annotations

import sys
import time
from collections import Counter, defaultdict

from scripts.uspto.office_actions_search import search_rejections

_PROGRESS_INTERVAL = 10  # print progress every N apps processed (when verbose)


# ── Provenance helper ────────────────────────────────────────────────

def _provenance(value, source_apps, source_calls, threshold, what_would_change_it):
    return {
        "value": value,
        "source_apps": source_apps,
        "source_calls": source_calls,
        "threshold": threshold,
        "what_would_change_it": what_would_change_it,
    }


# ── Record parsing helpers ───────────────────────────────────────────

def _extract_rejection_bases(rec: dict) -> list:
    """From one oa_rejections API record, extract the statutory bases it covers.

    One office action can assert multiple bases — the API stores each as
    a separate boolean flag (``hasRej101``/``hasRej102``/etc.) plus §101
    subtype indicators for Alice/Mayo/Myriad/Bilski.
    """
    bases = []
    if (
        rec.get("hasRej101")
        or rec.get("aliceIndicator")
        or rec.get("mayoIndicator")
        or rec.get("myriadIndicator")
        or rec.get("bilskiIndicator")
    ):
        bases.append("101")
    if rec.get("hasRej102"):
        bases.append("102")
    if rec.get("hasRej103"):
        bases.append("103")
    if rec.get("hasRej112"):
        bases.append("112")
    if rec.get("hasRejDP"):
        bases.append("DP")
    return bases


# ── Main entry point ─────────────────────────────────────────────────

def fetch_rejection_fingerprint(apps: list, verbose: bool = False) -> dict:
    """Build a rejection fingerprint for the given apps.

    Args:
        apps: List of app dicts from ``profile_examiner``'s ``all_apps``.
              Each must have an ``application_number`` key.
        verbose: If True, print progress to stderr every
                 ``_PROGRESS_INTERVAL`` apps (useful for long runs).

    Returns:
        A fingerprint dict with the following keys:

        - ``total_apps_processed`` — int
        - ``total_apps_with_rejections`` — int
        - ``total_rejections`` — int (total OA records across all apps)
        - ``rejections_by_basis`` — provenance dict {basis: count}
        - ``multi_basis_rate`` — provenance dict wrapping a float
        - ``first_action_basis_distribution`` — provenance dict {basis: count}
        - ``trend_by_year`` — provenance dict {year: count}
        - ``api_calls`` — list of call records for the profile ``_meta``
    """
    if not apps:
        return _empty_fingerprint()

    api_calls = []
    all_rejections: list[tuple[str, dict]] = []
    apps_with_rejections: set[str] = set()

    total_apps = len(apps)
    for idx, app in enumerate(apps):
        app_num = app.get("application_number", "")
        if not app_num:
            continue

        call_label = f"search_rejections(app={app_num})"
        call_start = time.time()
        try:
            resp = search_rejections(application_number=app_num, rows=100)
        except Exception as e:
            api_calls.append({
                "call": call_label,
                "duration_s": round(time.time() - call_start, 3),
                "error": str(e),
            })
            continue

        docs = (
            resp.get("response", {}).get("docs", [])
            if isinstance(resp, dict)
            else []
        )
        api_calls.append({
            "call": call_label,
            "duration_s": round(time.time() - call_start, 3),
            "returned": len(docs),
        })

        if docs:
            apps_with_rejections.add(app_num)
            for doc in docs:
                all_rejections.append((app_num, doc))

        if verbose and (idx + 1) % _PROGRESS_INTERVAL == 0:
            print(
                f"  [rejection fingerprint] {idx + 1}/{total_apps} apps "
                f"processed, {len(all_rejections)} rejections so far",
                file=sys.stderr,
                flush=True,
            )

    # ── Aggregate ─────────────────────────────────────────────────

    total_rejections = len(all_rejections)

    # Basis distribution: count each basis across all rejection records.
    # One OA can assert multiple bases, so sum(counts) > total_rejections.
    basis_counts: Counter = Counter()
    multi_basis_count = 0
    for _, rec in all_rejections:
        bases = _extract_rejection_bases(rec)
        for b in bases:
            basis_counts[b] += 1
        if len(bases) >= 2:
            multi_basis_count += 1

    # First-action analysis: per app, find the earliest CTNF (non-final)
    # office action and record its primary statutory basis.
    by_app: dict[str, list] = defaultdict(list)
    for app_num, rec in all_rejections:
        by_app[app_num].append(rec)

    first_action_basis: Counter = Counter()
    for app_num, recs in by_app.items():
        recs_sorted = sorted(recs, key=lambda r: r.get("submissionDate", "") or "")
        first_ctnf = next(
            (r for r in recs_sorted if r.get("legacyDocumentCodeIdentifier") == "CTNF"),
            recs_sorted[0] if recs_sorted else None,
        )
        if first_ctnf:
            bases = _extract_rejection_bases(first_ctnf)
            if bases:
                # Record all bases of the first action, not just the first one —
                # so an OA with §102 + §112 shows up in both buckets.
                for b in bases:
                    first_action_basis[b] += 1

    # Per-app rejection RECORD count — total records, not unique OAs.
    # One OA with §101+§102+§103 produces 3 records.
    per_app_rejection_count = Counter(app_num for app_num, _ in all_rejections)

    # Per-app rejection BASES — which §-types were ever asserted on each app.
    # Used by winning_patterns to break down "what worked" by rejection basis.
    per_app_bases: dict[str, set] = defaultdict(set)
    for app_num, rec in all_rejections:
        for b in _extract_rejection_bases(rec):
            per_app_bases[app_num].add(b)

    # Per-app unique OFFICE ACTION count — deduplicated by submissionDate.
    # This is what disposition_stats uses for the "OAs to allowance" histogram.
    _oa_keys: set[tuple[str, str]] = set()
    per_app_oa_count: Counter = Counter()
    for app_num, rec in all_rejections:
        sd = rec.get("submissionDate", "") or ""
        key = (app_num, sd)
        if key not in _oa_keys:
            _oa_keys.add(key)
            per_app_oa_count[app_num] += 1

    # Trend by submission year + the latest activity date overall.
    # latest_activity_date is the last time this examiner mailed a
    # rejection — the real signal of "is this examiner currently active?"
    # Filing dates can lag examiner activity by years.
    year_counts: Counter = Counter()
    latest_activity_date = ""
    for _, rec in all_rejections:
        sd = rec.get("submissionDate", "") or ""
        year = sd[:4]
        if year.isdigit():
            year_counts[year] += 1
        if sd and sd > latest_activity_date:
            latest_activity_date = sd

    canonical_call = f"search_rejections(per-app iteration over {total_apps} apps)"

    return {
        "total_apps_processed": total_apps,
        "total_apps_with_rejections": len(apps_with_rejections),
        "total_rejections": total_rejections,
        "total_oas": sum(per_app_oa_count.values()),
        "rejections_by_basis": _provenance(
            value=dict(basis_counts),
            source_apps=sorted(apps_with_rejections),
            source_calls=[canonical_call],
            threshold=(
                "Count of each statutory basis (§101/§102/§103/§112/DP) across "
                "every office action rejection record returned by the "
                "oa_rejections DSAPI for apps in the docket. One rejection "
                "record can contribute to multiple bases (e.g., §102 + §112 "
                "in the same OA), so the sum of basis counts exceeds the total "
                "rejection record count."
            ),
            what_would_change_it=(
                "New rejections issued by the examiner on existing or new cases; "
                "re-categorization of existing rejections via the API's data "
                "pipeline."
            ),
        ),
        "multi_basis_rate": _provenance(
            value=(multi_basis_count / total_rejections) if total_rejections > 0 else 0.0,
            source_apps=sorted(apps_with_rejections),
            source_calls=[canonical_call],
            threshold=(
                f"Fraction of rejection records that assert 2 or more statutory "
                f"bases in the same office action ({multi_basis_count} of "
                f"{total_rejections}). High multi-basis rate = this examiner "
                f"stacks grounds; low = single-basis OAs."
            ),
            what_would_change_it=(
                "Changes in the examiner's stacking behavior — e.g., a shift "
                "toward single-basis §103 or away from combined §102+§112."
            ),
        ),
        "first_action_basis_distribution": _provenance(
            value=dict(first_action_basis),
            source_apps=sorted(apps_with_rejections),
            source_calls=[canonical_call],
            threshold=(
                "Per app, find the earliest non-final rejection (CTNF) and "
                "count every basis asserted in it. This measures the opening "
                "shot on each case — what does the examiner lead with?"
            ),
            what_would_change_it=(
                "New first-action rejections on recently-assigned cases "
                "reaching the CTNF stage."
            ),
        ),
        "trend_by_year": _provenance(
            value=dict(year_counts),
            source_apps=sorted(apps_with_rejections),
            source_calls=[canonical_call],
            threshold=(
                "Count of rejection records grouped by the year in "
                "submissionDate."
            ),
            what_would_change_it="New rejections being issued; API data refresh.",
        ),
        "per_app_rejection_count": dict(per_app_rejection_count),
        "per_app_oa_count": dict(per_app_oa_count),
        "per_app_bases": {k: sorted(v) for k, v in per_app_bases.items()},
        "latest_activity_date": latest_activity_date,
        "api_calls": api_calls,
    }


def _empty_fingerprint() -> dict:
    empty_prov = _provenance(
        value={}, source_apps=[], source_calls=[],
        threshold="no applications in docket to query",
        what_would_change_it="a non-empty docket",
    )
    return {
        "total_apps_processed": 0,
        "total_apps_with_rejections": 0,
        "total_rejections": 0,
        "rejections_by_basis": empty_prov,
        "multi_basis_rate": _provenance(
            value=0.0, source_apps=[], source_calls=[],
            threshold="no applications in docket",
            what_would_change_it="a non-empty docket",
        ),
        "first_action_basis_distribution": empty_prov,
        "trend_by_year": empty_prov,
        "per_app_rejection_count": {},
        "per_app_oa_count": {},
        "per_app_bases": {},
        "api_calls": [],
    }
