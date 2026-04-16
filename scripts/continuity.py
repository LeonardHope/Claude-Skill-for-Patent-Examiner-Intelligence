"""Continuity chains module — parent/child application relationships.

For each app in the docket, fetches the continuity record from the
ODP ``applications/{num}/continuity`` endpoint and classifies:

- Is this app itself a continuation (CON/CIP/DIV) of an earlier case?
- How many child continuations has it spawned?
- What was the parent's outcome (if any)?

Aggregates to examiner-level signals:

- **Continuation dependency rate** — % of docket that are continuations.
  High rate indicates applicants rely on continuations to work around
  this examiner (potentially a sign of scope-inflexible rejections).
- **Outcome by parentage** — do CONs allow at a higher or lower rate
  than original filings? Tells the attorney whether a continuation
  strategy historically pays off with this examiner.
- **Average children per allowed case** — do successful cases lead to
  continuation filings? Indicates cases have scope that's worth
  protecting further.

Cost: 1 API call per app in the docket. Rate-limited to ~60/min (ODP
limit). For a 137-app docket this is ~2-3 minutes.
"""

from __future__ import annotations

import sys
import time
from collections import Counter, defaultdict
from typing import Optional

from scripts.uspto.file_wrapper import get_continuity


_PROGRESS_INTERVAL = 20
# ODP parentage type codes → display labels
_TYPE_LABELS = {
    "CON": "Continuation",
    "CIP": "Continuation-in-Part",
    "DIV": "Divisional",
    "PRO": "Provisional",
    "NST": "Non-Provisional from Provisional",
}


def _provenance(value, source_apps, source_calls, threshold, what_would_change_it):
    return {
        "value": value,
        "source_apps": source_apps,
        "source_calls": source_calls,
        "threshold": threshold,
        "what_would_change_it": what_would_change_it,
    }


def fetch_continuity_patterns(apps: list, verbose: bool = False) -> dict:
    """Build continuity patterns for the examiner's docket.

    Args:
        apps: List of app dicts from ``profile_examiner()``. Each must
            have ``application_number`` and ``status_bucket``.
        verbose: Print progress to stderr.

    Returns:
        A continuity dict with:
        - ``per_app`` — dict mapping app_number → parentage info
        - ``parentage_distribution`` — provenance {type_label: count}
        - ``outcome_by_parentage`` — provenance {type: {allowed,
          abandoned, pending, rate}}
        - ``continuation_dependency_rate`` — provenance float
        - ``children_distribution`` — provenance {0, 1, 2, 3+: count}
        - ``api_calls`` — list of call records
    """
    if not apps:
        return _empty_continuity()

    api_calls = []
    per_app: dict[str, dict] = {}

    total = len(apps)
    for idx, app in enumerate(apps):
        app_num = app.get("application_number", "")
        if not app_num:
            continue

        call_label = f"get_continuity({app_num})"
        call_start = time.time()
        try:
            resp = get_continuity(app_num)
        except Exception as e:
            api_calls.append({
                "call": call_label,
                "duration_s": round(time.time() - call_start, 3),
                "error": str(e),
            })
            continue

        bag_item = {}
        if isinstance(resp, dict):
            bag_list = resp.get("patentFileWrapperDataBag", [])
            if bag_list:
                bag_item = bag_list[0]

        parents = bag_item.get("parentContinuityBag", []) or []
        children = bag_item.get("childContinuityBag", []) or []

        # Determine the primary parentage type — take the first non-PRO
        # parent relationship (provisional-only parents don't count as
        # "this is a continuation"; they're just priority claims)
        primary_type = None
        primary_parent_num = None
        for p in parents:
            tc = p.get("claimParentageTypeCode", "")
            if tc and tc != "PRO":
                primary_type = tc
                primary_parent_num = p.get("parentApplicationNumberText", "")
                break

        per_app[app_num] = {
            "parentage_type": primary_type,  # None = original filing
            "parent_application_number": primary_parent_num,
            "parent_count": len([p for p in parents if p.get("claimParentageTypeCode", "") != "PRO"]),
            "child_count": len(children),
            "child_types": Counter(
                c.get("claimParentageTypeCode", "") for c in children
            ),
        }

        api_calls.append({
            "call": call_label,
            "duration_s": round(time.time() - call_start, 3),
            "parents": len(parents),
            "children": len(children),
        })

        if verbose and (idx + 1) % _PROGRESS_INTERVAL == 0:
            print(
                f"  [continuity] {idx + 1}/{total} apps processed",
                file=sys.stderr, flush=True,
            )

    # ── Aggregate ─────────────────────────────────────────────────
    status_by_app = {a["application_number"]: a.get("status_bucket", "other") for a in apps}

    # Parentage distribution (what fraction of the docket is CON vs CIP vs original)
    parentage_counts: Counter = Counter()
    for app_num, info in per_app.items():
        t = info["parentage_type"] or "Original"
        parentage_counts[t] += 1

    # Outcome by parentage type
    outcome_by_type: dict[str, dict] = defaultdict(
        lambda: {"allowed": 0, "abandoned": 0, "pending": 0, "other": 0, "total": 0}
    )
    for app_num, info in per_app.items():
        t = info["parentage_type"] or "Original"
        status = status_by_app.get(app_num, "other")
        outcome_by_type[t][status] += 1
        outcome_by_type[t]["total"] += 1

    # Compute allowance rate per parentage type
    for t, counts in outcome_by_type.items():
        counts["allowance_rate"] = (
            counts["allowed"] / counts["total"] if counts["total"] > 0 else 0.0
        )

    # Continuation dependency rate
    non_original = sum(
        1 for info in per_app.values()
        if info["parentage_type"] is not None
    )
    continuation_dependency_rate = (
        non_original / len(per_app) if per_app else 0.0
    )

    # Children distribution — for allowed cases only (the "did this case
    # get continuations" signal is most meaningful on allowed cases)
    allowed_children: Counter = Counter()
    for app_num, info in per_app.items():
        if status_by_app.get(app_num) != "allowed":
            continue
        c = info["child_count"]
        if c >= 3:
            allowed_children["3+"] += 1
        else:
            allowed_children[str(c)] += 1

    canonical_call = f"get_continuity(per-app iteration over {total} apps)"
    app_nums = list(per_app.keys())

    return {
        "per_app": per_app,
        "total_apps_processed": total,
        "parentage_distribution": _provenance(
            value=dict(parentage_counts),
            source_apps=app_nums,
            source_calls=[canonical_call],
            threshold=(
                "For each app, the primary parent-continuity type from "
                "parentContinuityBag (first non-PRO entry). 'Original' "
                "means no non-provisional parent — a direct first filing. "
                "CON/CIP/DIV/NST labels are the ODP claimParentageTypeCode "
                "values for each relationship type."
            ),
            what_would_change_it=(
                "New filings in the docket; changes to published "
                "continuity relationships."
            ),
        ),
        "outcome_by_parentage": _provenance(
            value={k: dict(v) for k, v in outcome_by_type.items()},
            source_apps=app_nums,
            source_calls=[canonical_call],
            threshold=(
                "For each parentage type, count apps by status bucket "
                "(allowed/pending/abandoned/other). allowance_rate = "
                "allowed / total per type. Compares how Continuations "
                "fare vs. Originals with this examiner."
            ),
            what_would_change_it=(
                "Pending cases being allowed or abandoned; new cases "
                "entering the docket."
            ),
        ),
        "continuation_dependency_rate": _provenance(
            value=continuation_dependency_rate,
            source_apps=app_nums,
            source_calls=[canonical_call],
            threshold=(
                f"Fraction of docket that has a non-provisional parent "
                f"(CON, CIP, DIV, NST) — i.e. cases filed as continuations "
                f"of earlier cases. High rates suggest applicants rely on "
                f"continuations to work around this examiner's rejections. "
                f"{non_original} of {len(per_app)} apps."
            ),
            what_would_change_it=(
                "New originals filed (lowers rate); new continuations "
                "filed (raises rate)."
            ),
        ),
        "children_distribution_allowed": _provenance(
            value=dict(allowed_children),
            source_apps=[
                a for a in app_nums
                if status_by_app.get(a) == "allowed"
            ],
            source_calls=[canonical_call],
            threshold=(
                "Among allowed cases, the number of child continuation "
                "apps spawned (from childContinuityBag). A '0' bucket "
                "means the case was allowed and the applicant did not "
                "file a continuation off it. '1' means they filed one, "
                "'3+' means three or more. High children count suggests "
                "cases have valuable scope worth protecting further."
            ),
            what_would_change_it=(
                "Applicants filing new continuations off already-allowed "
                "cases in this docket."
            ),
        ),
        "api_calls": api_calls,
    }


def _empty_continuity() -> dict:
    empty_prov = _provenance(
        value={}, source_apps=[], source_calls=[],
        threshold="no applications in docket to query",
        what_would_change_it="a non-empty docket",
    )
    return {
        "per_app": {},
        "total_apps_processed": 0,
        "parentage_distribution": empty_prov,
        "outcome_by_parentage": empty_prov,
        "continuation_dependency_rate": _provenance(
            value=0.0, source_apps=[], source_calls=[],
            threshold="no applications in docket",
            what_would_change_it="a non-empty docket",
        ),
        "children_distribution_allowed": empty_prov,
        "api_calls": [],
    }
