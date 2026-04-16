"""RCE patterns module — RCE analysis across abandoned cases.

Extends the RCE analysis in winning_patterns (which covers allowed
apps) to include ABANDONED cases. The key signal: applicants who
filed one or more RCEs and then still abandoned. If this rate is
high, RCEs with this examiner are often unproductive.

Allowed-case RCE metrics live in winning_patterns (already fetched).
This module adds:

- RCE histogram for abandoned cases
- Fraction of abandoned cases that had filed ≥1 RCE before giving up
- Combined RCE-to-outcome view: "applicants who filed 2 RCEs with this
  examiner had a X% allowance rate, Y% abandonment rate"

Cost: 1 API call per abandoned app (typically 10-40 per profile).
"""

from __future__ import annotations

import sys
import time
from collections import Counter

from scripts.uspto.file_wrapper import get_application_documents


_RCE_CODES = {"RCE", "RCEX", "RCE.REQ", "N570"}
_PROGRESS_INTERVAL = 10


def _provenance(value, source_apps, source_calls, threshold, what_would_change_it):
    return {
        "value": value,
        "source_apps": source_apps,
        "source_calls": source_calls,
        "threshold": threshold,
        "what_would_change_it": what_would_change_it,
    }


def fetch_rce_patterns(
    apps: list,
    winning_patterns: dict,
    verbose: bool = False,
) -> dict:
    """Compute combined RCE metrics across allowed and abandoned apps.

    Args:
        apps: Full app list from the profile.
        winning_patterns: Already-computed winning_patterns dict. Provides
            per-app RCE counts for allowed apps.
        verbose: Print progress to stderr.

    Returns:
        An RCE patterns dict with:
        - ``abandoned_rce_histogram`` — provenance {0, 1, 2, 3+: count}
        - ``abandoned_with_rce_rate`` — provenance float (fraction of
          abandoned cases that had ≥1 RCE)
        - ``outcome_by_rce_count`` — provenance: for each RCE bucket,
          outcome distribution {allowed, abandoned}
        - ``api_calls`` — list of call records
    """
    abandoned_apps = [a for a in apps if a.get("status_bucket") == "abandoned"]
    wp_patterns = winning_patterns.get("patterns", []) if winning_patterns else []

    # Build allowed RCE-count map from winning_patterns (already fetched)
    allowed_rce_map: dict[str, int] = {}
    for p in wp_patterns:
        app_num = p.get("application_number", "")
        if app_num:
            allowed_rce_map[app_num] = p.get("pattern", {}).get("rce_count", 0)

    # Fetch file wrappers for abandoned apps and count RCEs
    api_calls = []
    abandoned_rce_map: dict[str, int] = {}
    total = len(abandoned_apps)
    for idx, app in enumerate(abandoned_apps):
        app_num = app.get("application_number", "")
        if not app_num:
            continue

        call_start = time.time()
        try:
            resp = get_application_documents(app_num, limit=200)
        except Exception as e:
            api_calls.append({
                "call": f"get_application_documents({app_num})",
                "duration_s": round(time.time() - call_start, 3),
                "error": str(e),
            })
            continue

        docs = resp.get("documentBag", []) if isinstance(resp, dict) else []
        rce_count = sum(
            1 for d in docs
            if d.get("documentCode", "") in _RCE_CODES
        )
        abandoned_rce_map[app_num] = rce_count

        api_calls.append({
            "call": f"get_application_documents({app_num})",
            "duration_s": round(time.time() - call_start, 3),
            "returned": len(docs),
        })

        if verbose and (idx + 1) % _PROGRESS_INTERVAL == 0:
            print(
                f"  [rce patterns] {idx + 1}/{total} abandoned apps processed",
                file=sys.stderr, flush=True,
            )

    # ── Aggregate ─────────────────────────────────────────────────
    abandoned_rce_counts = list(abandoned_rce_map.values())
    abandoned_histogram: Counter = Counter()
    for c in abandoned_rce_counts:
        bucket = "3+" if c >= 3 else str(c)
        abandoned_histogram[bucket] += 1

    with_rce = sum(1 for c in abandoned_rce_counts if c >= 1)
    abandoned_with_rce_rate = (
        with_rce / len(abandoned_rce_counts)
        if abandoned_rce_counts else 0.0
    )

    # Outcome by RCE count — cross-tab of allowed vs abandoned at each bucket
    outcome_by_rce: dict[str, dict] = {}
    all_buckets = set(abandoned_histogram.keys())
    for c in allowed_rce_map.values():
        b = "3+" if c >= 3 else str(c)
        all_buckets.add(b)

    for bucket in sorted(all_buckets, key=lambda x: (x == "3+", x)):
        allowed_n = sum(
            1 for c in allowed_rce_map.values()
            if ("3+" if c >= 3 else str(c)) == bucket
        )
        abandoned_n = sum(
            1 for c in abandoned_rce_counts
            if ("3+" if c >= 3 else str(c)) == bucket
        )
        total_n = allowed_n + abandoned_n
        outcome_by_rce[bucket] = {
            "allowed": allowed_n,
            "abandoned": abandoned_n,
            "total": total_n,
            "allowance_rate": allowed_n / total_n if total_n > 0 else 0.0,
        }

    canonical_call = (
        f"get_application_documents(per abandoned app, {total} apps) + "
        f"reuses winning_patterns file wrapper data for allowed apps"
    )
    source_apps = sorted(allowed_rce_map.keys() | abandoned_rce_map.keys())

    return {
        "abandoned_apps_processed": len(abandoned_rce_map),
        "abandoned_rce_histogram": _provenance(
            value=dict(abandoned_histogram),
            source_apps=sorted(abandoned_rce_map.keys()),
            source_calls=[canonical_call],
            threshold=(
                "Count of RCE document codes (RCEX/RCE/N570) per abandoned "
                "app, bucketed 0/1/2/3+. Tells the attorney whether "
                "abandonment-after-RCE is common with this examiner."
            ),
            what_would_change_it=(
                "Abandoned cases being revived; new abandonments with "
                "different RCE histories."
            ),
        ),
        "abandoned_with_rce_rate": _provenance(
            value=abandoned_with_rce_rate,
            source_apps=sorted(abandoned_rce_map.keys()),
            source_calls=[canonical_call],
            threshold=(
                f"Fraction of abandoned apps that had filed ≥1 RCE before "
                f"abandonment ({with_rce} of {len(abandoned_rce_counts)}). "
                f"High rate means applicants frequently try RCE and still "
                f"give up — a signal that RCEs with this examiner are "
                f"unproductive."
            ),
            what_would_change_it=(
                "New abandonments; currently-pending cases abandoning after "
                "filing RCEs."
            ),
        ),
        "outcome_by_rce_count": _provenance(
            value=outcome_by_rce,
            source_apps=source_apps,
            source_calls=[canonical_call],
            threshold=(
                "Cross-tab of outcome (allowed vs. abandoned) against total "
                "RCE count per app. allowance_rate within each bucket tells "
                "the attorney: 'applicants who filed N RCEs with this "
                "examiner allowed X%, abandoned Y% of the time.'"
            ),
            what_would_change_it=(
                "New outcomes on currently-pending cases; new abandonments; "
                "new allowances."
            ),
        ),
        "api_calls": api_calls,
    }


def _empty_rce_patterns() -> dict:
    empty_prov = _provenance(
        value={}, source_apps=[], source_calls=[],
        threshold="no abandoned apps in docket",
        what_would_change_it="an app being abandoned",
    )
    return {
        "abandoned_apps_processed": 0,
        "abandoned_rce_histogram": empty_prov,
        "abandoned_with_rce_rate": _provenance(
            value=0.0, source_apps=[], source_calls=[],
            threshold="no abandoned apps",
            what_would_change_it="an app being abandoned",
        ),
        "outcome_by_rce_count": empty_prov,
        "api_calls": [],
    }
