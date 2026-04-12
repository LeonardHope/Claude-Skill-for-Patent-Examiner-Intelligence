"""Twin-case matching module (§6 of DESIGN.md).

Finds the structurally-closest cases in the examiner's docket to the
user's application, using CPC classification overlap as the similarity
measure. For each twin case, reports:

- Outcome (allowed / pending / abandoned)
- Winning pattern (from winning_patterns, if allowed)
- Rejection bases asserted
- Number of OAs before resolution

This is a V1 approximation. V2+ could use semantic claim similarity
(embedding-based) for more precise matching. CPC overlap is a
reasonable proxy: cases in the same CPC subclass face similar prior
art landscapes and similar examiner rejection patterns.

Requires NO additional API calls — everything is derived from the
existing profile dict.
"""

from __future__ import annotations

from collections import Counter


def _provenance(value, source_apps, source_calls, threshold, what_would_change_it):
    return {
        "value": value,
        "source_apps": source_apps,
        "source_calls": source_calls,
        "threshold": threshold,
        "what_would_change_it": what_would_change_it,
    }


def find_twin_cases(
    user_cpc: list,
    user_app_number: str | None,
    profile: dict,
    max_twins: int = 8,
) -> dict:
    """Find structurally-closest cases in the examiner's docket.

    Args:
        user_cpc: List of CPC codes from the user's application
            (e.g., ['G06Q  10/1093']).
        user_app_number: The user's own app number (excluded from results
            so the user's case doesn't show up as its own twin).
        profile: The full profile dict.
        max_twins: Maximum twins to return.

    Returns:
        A twin-case analysis dict with:
        - ``twins``: list of twin case dicts ranked by CPC overlap
        - ``predicted_rejection``: most likely rejection bases for
          cases with matching CPC
        - ``predicted_outcome``: outcome distribution for twin cases
        - ``recommended_pattern``: most common winning pattern in
          allowed twin cases
    """
    apps = profile.get("apps", [])
    rf = profile.get("rejection_fingerprint", {})
    wp = profile.get("winning_patterns", {})
    per_app_oa = rf.get("per_app_oa_count", {})
    per_app_rej = rf.get("per_app_rejection_count", {})

    # Normalize CPC codes for matching (strip whitespace)
    user_cpc_set = {c.replace(" ", "").strip().upper() for c in user_cpc if c}
    if not user_cpc_set:
        return _empty_twins()

    # Score each app by CPC overlap
    scored = []
    for app in apps:
        app_num = app.get("application_number", "")
        # Skip the user's own case
        if user_app_number and app_num == user_app_number.replace("/", "").replace(",", ""):
            continue

        app_cpc_set = {c.replace(" ", "").strip().upper() for c in app.get("cpc", []) if c}
        overlap = user_cpc_set & app_cpc_set
        if not overlap:
            # Try prefix matching (e.g., G06Q10 matches G06Q10/1093)
            for uc in user_cpc_set:
                prefix = uc[:4]  # e.g., G06Q
                for ac in app_cpc_set:
                    if ac.startswith(prefix):
                        overlap.add(f"{prefix}*")
        if not overlap:
            continue

        # Find winning pattern if allowed
        winning = None
        if wp:
            for p in wp.get("patterns", []):
                if p.get("application_number") == app_num:
                    winning = p.get("pattern", {}).get("primary", None)
                    break

        scored.append({
            "application_number": app_num,
            "title": app.get("title", ""),
            "status": app.get("status", ""),
            "status_bucket": app.get("status_bucket", "other"),
            "filing_date": app.get("filing_date", ""),
            "cpc_overlap": sorted(overlap),
            "overlap_count": len(overlap),
            "oa_count": per_app_oa.get(app_num, 0),
            "winning_pattern": winning,
        })

    # Sort by overlap count (desc), then by filing date (desc)
    scored.sort(key=lambda x: (-x["overlap_count"], x.get("filing_date", "") or ""), reverse=False)
    scored.sort(key=lambda x: x["overlap_count"], reverse=True)
    twins = scored[:max_twins]

    # Predicted rejection: aggregate rejection bases from twin cases
    twin_app_nums = {t["application_number"] for t in twins}
    # We don't have per-app rejection basis data directly, but we can
    # note what the overall rejection profile says
    predicted_bases = profile.get("rejection_fingerprint", {}).get(
        "first_action_basis_distribution", {}
    ).get("value", {})

    # Predicted outcome for twin CPC cases
    twin_outcomes = Counter(t["status_bucket"] for t in twins)

    # Recommended pattern from allowed twins
    allowed_twins = [t for t in twins if t["status_bucket"] == "allowed" and t["winning_pattern"]]
    pattern_counts = Counter(t["winning_pattern"] for t in allowed_twins)
    top_pattern = pattern_counts.most_common(1)[0] if pattern_counts else None

    canonical = "CPC overlap matching against existing profile data (no new API calls)"

    return {
        "user_cpc": sorted(user_cpc_set),
        "twins_found": len(twins),
        "twins": _provenance(
            value=twins,
            source_apps=[t["application_number"] for t in twins],
            source_calls=[canonical],
            threshold=(
                f"Apps in the examiner's docket with CPC codes overlapping "
                f"the user's CPC ({', '.join(sorted(user_cpc_set))}). "
                f"Ranked by number of overlapping CPC codes. Prefix matching "
                f"(e.g., G06Q matches G06Q10/1093) used as fallback."
            ),
            what_would_change_it=(
                "New cases entering the docket with matching CPC; status "
                "changes on existing twin cases."
            ),
        ),
        "predicted_outcome": _provenance(
            value=dict(twin_outcomes),
            source_apps=[t["application_number"] for t in twins],
            source_calls=[canonical],
            threshold="Outcome distribution of CPC-matched twin cases.",
            what_would_change_it="Status changes on twin cases.",
        ),
        "predicted_rejection_bases": _provenance(
            value=predicted_bases,
            source_apps=[],
            source_calls=[canonical],
            threshold=(
                "First-action rejection basis distribution from the "
                "examiner's overall docket (not filtered to twin CPC). "
                "More precise twin-specific prediction requires per-app "
                "rejection basis data (future improvement)."
            ),
            what_would_change_it="New first-action rejections.",
        ),
        "recommended_pattern": _provenance(
            value={
                "pattern": top_pattern[0] if top_pattern else None,
                "count": top_pattern[1] if top_pattern else 0,
                "total_allowed_twins": len(allowed_twins),
            },
            source_apps=[t["application_number"] for t in allowed_twins],
            source_calls=[canonical],
            threshold=(
                "Most common winning pattern among allowed twin cases "
                "(CPC-matched cases that were allowed). If no allowed "
                "twins exist, no recommendation can be made."
            ),
            what_would_change_it="New twin cases being allowed with different patterns.",
        ),
    }


def _empty_twins() -> dict:
    empty = _provenance([], [], [], "no CPC codes provided", "valid CPC codes")
    return {
        "user_cpc": [],
        "twins_found": 0,
        "twins": empty,
        "predicted_outcome": _provenance({}, [], [], "", ""),
        "predicted_rejection_bases": _provenance({}, [], [], "", ""),
        "recommended_pattern": _provenance({"pattern": None, "count": 0, "total_allowed_twins": 0}, [], [], "", ""),
    }
