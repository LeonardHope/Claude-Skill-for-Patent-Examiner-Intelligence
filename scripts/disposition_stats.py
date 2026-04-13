"""Disposition statistics module (§4 of DESIGN.md).

Computes outcome and timing metrics from the profile dict's existing
data — no additional API calls required. Cross-references the app list
(with status buckets) against the rejection fingerprint's per-app
rejection counts to derive:

- Allowance rate, abandonment rate
- First-action allowance rate (allowed apps with zero rejection records)
- Actions-to-allowance histogram (rejection count distribution for allowed apps)

Future additions (require per-app file-wrapper lookups, deferred):
- RCE rate (needs event data or document codes)
- Interview event detection (needs eventDataBag or document codes)
- AFCP 2.0 / post-final behavior
- Continuation treatment
- Median time from assignment to first OA
"""

from __future__ import annotations

from collections import Counter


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

def compute_disposition_stats(profile: dict) -> dict:
    """Compute disposition statistics from the existing profile dict.

    This function requires NO new API calls — it derives everything from
    data already present in the profile:

    - ``profile["apps"]`` — each app's ``status_bucket``
    - ``profile["rejection_fingerprint"]["per_app_rejection_count"]`` —
      how many rejection records each app has
    - ``profile["rejection_fingerprint"]["rejections_by_basis"]["source_apps"]`` —
      which apps have rejections at all

    Args:
        profile: The full profile dict from ``profile_examiner()``.

    Returns:
        A disposition stats dict with provenance-wrapped metrics.
    """
    apps = profile.get("apps", [])
    if not apps:
        return _empty_stats()

    total = len(apps)
    rf = profile.get("rejection_fingerprint", {})
    # Use per_app_oa_count (unique OAs, deduplicated by submissionDate)
    # rather than per_app_rejection_count (raw records — one OA with
    # §101+§102+§103 produces 3 records but only 1 OA).
    per_app_counts = rf.get("per_app_oa_count", rf.get("per_app_rejection_count", {}))
    apps_with_rejections = set(rf.get("rejections_by_basis", {}).get("source_apps", []))

    # ── Outcome counts ────────────────────────────────────────────
    buckets = Counter(a.get("status_bucket", "other") for a in apps)
    allowed_count = buckets.get("allowed", 0)
    abandoned_count = buckets.get("abandoned", 0)
    pending_count = buckets.get("pending", 0)

    allowance_rate = allowed_count / total if total else 0.0
    abandonment_rate = abandoned_count / total if total else 0.0

    # ── First-action allowance ────────────────────────────────────
    # Prefer file-wrapper ground truth from winning_patterns when
    # available — the DSAPI rejections dataset has a documented ~180-day
    # indexing lag, so a recent CTNF may be invisible to DSAPI while
    # still present in the file wrapper. The file-wrapper-derived
    # first_action_allowance classification from winning_patterns (NOA
    # with no CTNF/CTFR in the docs) is the correct source of truth.
    # Fall back to DSAPI-only detection if winning_patterns is missing.
    allowed_apps = [a for a in apps if a.get("status_bucket") == "allowed"]
    wp = profile.get("winning_patterns") or {}
    wp_patterns = wp.get("patterns") or []
    if wp_patterns:
        fa_nums = {
            p["application_number"] for p in wp_patterns
            if p.get("pattern", {}).get("primary") == "first-action allowance"
        }
        first_action_allowed = [a for a in allowed_apps if a["application_number"] in fa_nums]
    else:
        first_action_allowed = [
            a for a in allowed_apps
            if a["application_number"] not in apps_with_rejections
        ]
    first_action_rate = (
        len(first_action_allowed) / total if total else 0.0
    )

    # ── Actions-to-allowance histogram ────────────────────────────
    # For each allowed app, how many rejection records (OAs) did it
    # take before the examiner allowed? Display as a histogram:
    # "0 OAs" = first-action allowance, "1 OA" = allowed after one
    # rejection, etc.
    actions_histogram: Counter = Counter()
    for a in allowed_apps:
        app_num = a["application_number"]
        oa_count = per_app_counts.get(app_num, 0)
        actions_histogram[oa_count] += 1

    # Sort by key for display
    actions_histogram_sorted = dict(sorted(actions_histogram.items()))

    # ── Build the result ──────────────────────────────────────────
    canonical_source = "derived from profile apps + rejection_fingerprint.per_app_rejection_count (no new API calls)"

    return {
        "total_apps": total,
        "outcome_counts": _provenance(
            value=dict(buckets),
            source_apps=[a["application_number"] for a in apps],
            source_calls=[canonical_source],
            threshold=(
                "Count of apps in each status bucket "
                "(allowed / pending / abandoned / other) based on the "
                "applicationStatusDescriptionText field at the time of "
                "the profile fetch."
            ),
            what_would_change_it="Prosecution events changing case status.",
        ),
        "allowance_rate": _provenance(
            value=allowance_rate,
            source_apps=[a["application_number"] for a in allowed_apps],
            source_calls=[canonical_source],
            threshold=(
                f"Allowed apps ({allowed_count}) divided by total apps "
                f"in docket ({total}). Note: this is not the same as "
                f"'grant rate' — it counts currently-allowed cases in a "
                f"mixed docket that includes pending cases."
            ),
            what_would_change_it=(
                "Pending cases being allowed or abandoned; new cases "
                "entering the docket."
            ),
        ),
        "abandonment_rate": _provenance(
            value=abandonment_rate,
            source_apps=[
                a["application_number"] for a in apps
                if a.get("status_bucket") == "abandoned"
            ],
            source_calls=[canonical_source],
            threshold=(
                f"Abandoned apps ({abandoned_count}) divided by total "
                f"apps in docket ({total})."
            ),
            what_would_change_it="Pending cases being abandoned or revived.",
        ),
        "first_action_allowance_rate": _provenance(
            value=first_action_rate,
            source_apps=[a["application_number"] for a in first_action_allowed],
            source_calls=[canonical_source],
            threshold=(
                f"Apps that are currently allowed AND have zero rejection "
                f"records in the DSAPI ({len(first_action_allowed)} of "
                f"{total}). Zero rejection records implies the examiner "
                f"allowed without issuing a rejecting office action — a "
                f"first-action allowance. Caveat: the DSAPI covers "
                f"rejections from June 2018 onward; older first-action "
                f"allowances might appear as zero-rejection apps even if "
                f"they were rejected before 2018."
            ),
            what_would_change_it=(
                "New first-action allowances on recently-examined cases."
            ),
        ),
        "actions_to_allowance_histogram": _provenance(
            value=actions_histogram_sorted,
            source_apps=[a["application_number"] for a in allowed_apps],
            source_calls=[canonical_source],
            threshold=(
                "For each allowed app, count the number of rejection "
                "records in the DSAPI (proxy for office actions). '0' = "
                "first-action allowance, '1' = one rejection before "
                "allowance, etc. Histogram keys are OA counts; values "
                "are how many apps had that many OAs. This is intentionally "
                "a histogram (not an average) per DESIGN.md's §4 spec."
            ),
            what_would_change_it="New allowances with different OA counts.",
        ),
        "pending_count": pending_count,
    }


def _empty_stats() -> dict:
    empty_prov = _provenance(
        value={}, source_apps=[], source_calls=[],
        threshold="no applications in profile",
        what_would_change_it="a non-empty profile",
    )
    return {
        "total_apps": 0,
        "outcome_counts": empty_prov,
        "allowance_rate": _provenance(0.0, [], [], "", ""),
        "abandonment_rate": _provenance(0.0, [], [], "", ""),
        "first_action_allowance_rate": _provenance(0.0, [], [], "", ""),
        "actions_to_allowance_histogram": _provenance({}, [], [], "", ""),
        "pending_count": 0,
    }
