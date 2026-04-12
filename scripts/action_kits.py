"""Action Kits — data-driven tactical recommendations.

Generates structured recommendations from the profile data that appear
in the dashboard. These are MECHANICAL derivations from the data (not
LLM judgment), so they're always available — even when the dashboard is
emailed to someone who isn't a Claude user.

Four kits, rendered conditionally:
- **Response Kit** — what to do when drafting a response to an OA
- **Interview Kit** — whether interviews are worth it for this examiner
- **Strategic Kit** — appeal vs RCE guidance
- **Expectations Kit** — what to expect from a newly-assigned examiner

Each recommendation is a dict with:
- ``recommendation`` — the prescriptive call (what to do)
- ``evidence`` — the supporting data (the receipt)
- ``confidence`` — how confident the recommendation is

When Claude is in conversation, it can enhance these with richer
narrative. But the data-driven versions stand alone.
"""

from __future__ import annotations


def generate_action_kits(profile: dict) -> dict:
    """Generate all four Action Kits from the profile data.

    Returns a dict with keys: response_kit, interview_kit, strategic_kit,
    expectations_kit. Each is a list of recommendation dicts.
    """
    rf = profile.get("rejection_fingerprint", {})
    wp = profile.get("winning_patterns", {})
    ap = profile.get("appeal_posture", {})
    ds = profile.get("disposition_stats", {})
    conf = profile.get("confidence", {})

    basis = rf.get("rejections_by_basis", {}).get("value", {})
    total_rej = rf.get("total_rejections", 0)
    multi_rate = rf.get("multi_basis_rate", {}).get("value", 0)
    allow_rate = ds.get("allowance_rate", {}).get("value", 0) if ds else 0
    abandon_rate = ds.get("abandonment_rate", {}).get("value", 0) if ds else 0
    first_action = ds.get("first_action_allowance_rate", {}).get("value", 0) if ds else 0

    wp_dist = wp.get("primary_pattern_distribution", {}).get("value", {}) if wp else {}
    wp_total = wp.get("total_allowed_analyzed", 0) if wp else 0
    interview_rate = wp.get("interview_rate_in_allowed", {}).get("value", 0) if wp else 0
    claims_rate = wp.get("claims_change_rate_in_allowed", {}).get("value", 0) if wp else 0

    rev_rate = ap.get("reversal_rate") if ap else None
    appeals_found = ap.get("appeals_found", 0) if ap else 0

    return {
        "response_kit": _response_kit(
            basis, total_rej, multi_rate, wp_dist, wp_total,
            interview_rate, claims_rate, allow_rate,
        ),
        "interview_kit": _interview_kit(
            interview_rate, wp_total, claims_rate, allow_rate,
        ),
        "strategic_kit": _strategic_kit(
            rev_rate, appeals_found, wp_dist, wp_total, abandon_rate,
        ),
        "expectations_kit": _expectations_kit(
            rf, multi_rate, first_action, allow_rate, total_rej,
        ),
    }


def _response_kit(basis, total_rej, multi_rate, wp_dist, wp_total,
                   interview_rate, claims_rate, allow_rate):
    recs = []

    # Basis-specific insights (from the winning patterns breakdown)
    # This is injected by the caller if available
    # For now, generate actionable recs from the aggregate data

    # Claims vs argument-only — this IS useful when the rate is extreme
    if claims_rate > 0.7 and wp_total > 3:
        arg_only_count = sum(v for k, v in wp_dist.items() if "argument" in k.lower())
        recs.append({
            "recommendation": "Claim amendments were required in nearly all allowed cases.",
            "evidence": (
                f"Claims were changed in {claims_rate:.0%} of {wp_total} allowed cases. "
                f"Argument-only responses succeeded in {arg_only_count} of {wp_total} cases. "
                f"See the 'How Applicants Overcame Rejections' section below for basis-specific detail."
            ),
            "confidence": "high" if wp_total >= 10 else "medium",
        })
    elif claims_rate < 0.3 and wp_total > 5:
        recs.append({
            "recommendation": "Argument-only responses have worked with this examiner.",
            "evidence": (
                f"Claims were changed in only {claims_rate:.0%} of allowed cases. "
                f"This examiner has been persuaded by arguments alone in {1-claims_rate:.0%} of cases."
            ),
            "confidence": "medium",
        })

    # §101 specific guidance if it's the dominant rejection
    if basis.get("101", 0) > 0 and total_rej > 0:
        pct_101 = basis["101"] / total_rej * 100
        if pct_101 > 50:
            recs.append({
                "recommendation": f"§101 is this examiner's primary weapon ({pct_101:.0f}% of all rejection records).",
                "evidence": (
                    f"Overcoming §101 is likely the critical path to allowance. "
                    f"Check the basis-specific breakdown in 'How Applicants Overcame Rejections' "
                    f"for what worked in allowed cases that faced §101. "
                    f"V2 of this tool will add the exact claim language that satisfied the examiner's §101 analysis."
                ),
                "confidence": "high",
            })

    return recs


def _interview_kit(interview_rate, wp_total, claims_rate, allow_rate):
    recs = []

    if wp_total == 0:
        recs.append({
            "recommendation": "Insufficient data to assess interview value.",
            "evidence": "No allowed cases in the docket to analyze.",
            "confidence": "low",
        })
        return recs

    if interview_rate > 0.3:
        recs.append({
            "recommendation": "Schedule an interview — this examiner has a strong interview-to-allowance pattern.",
            "evidence": f"Interviews appeared in {interview_rate:.0%} of allowed cases. This examiner is responsive to interview discussions.",
            "confidence": "high" if wp_total >= 10 else "medium",
        })
    elif interview_rate == 0:
        recs.append({
            "recommendation": "Interviews have not contributed to allowances for this examiner.",
            "evidence": f"0% of {wp_total} allowed cases involved an interview. Focus effort on written responses instead.",
            "confidence": "high" if wp_total >= 10 else "medium",
        })
    else:
        recs.append({
            "recommendation": "Interviews may help but are not the primary driver.",
            "evidence": f"Interviews appeared in {interview_rate:.0%} of allowed cases — present but not dominant.",
            "confidence": "medium",
        })

    return recs


def _strategic_kit(rev_rate, appeals_found, wp_dist, wp_total, abandon_rate):
    recs = []

    # Appeal guidance
    if rev_rate is not None and appeals_found >= 3:
        if rev_rate > 0.4:
            recs.append({
                "recommendation": "Appeal may be worth pursuing — this examiner has a meaningful reversal rate.",
                "evidence": f"PTAB reversal rate: {rev_rate:.0%} ({appeals_found} decided appeals).",
                "confidence": "medium" if appeals_found < 10 else "high",
            })
        elif rev_rate < 0.2:
            recs.append({
                "recommendation": "Appeal is unlikely to succeed against this examiner.",
                "evidence": f"PTAB reversal rate: {rev_rate:.0%} ({appeals_found} decided appeals). PTAB has consistently sided with the examiner.",
                "confidence": "medium" if appeals_found < 10 else "high",
            })
    elif appeals_found == 0:
        recs.append({
            "recommendation": "No PTAB appeal data available to assess reversal posture.",
            "evidence": "No appeals in the current docket. This examiner may be too new, or applicants haven't appealed.",
            "confidence": "low",
        })

    # RCE guidance
    if wp_dist and wp_total > 0:
        rce_count = sum(v for k, v in wp_dist.items() if "rce" in k.lower())
        if rce_count > 0:
            recs.append({
                "recommendation": "RCE has been productive with this examiner.",
                "evidence": f"RCE appeared in {rce_count} of {wp_total} allowed cases.",
                "confidence": "medium",
            })

    # Abandonment warning
    if abandon_rate > 0.5:
        recs.append({
            "recommendation": "Be realistic about prosecution costs — more than half of applicants gave up.",
            "evidence": f"Abandonment rate: {abandon_rate:.0%}. Most applicants decided the prosecution cost wasn't worth it. Factor this into your budget and timeline expectations.",
            "confidence": "high",
        })

    return recs


def _expectations_kit(rf, multi_rate, first_action, allow_rate, total_rej):
    recs = []
    first_action_dist = rf.get("first_action_basis_distribution", {}).get("value", {})

    if first_action_dist:
        top_basis = max(first_action_dist, key=first_action_dist.get)
        top_count = first_action_dist[top_basis]
        total_first = sum(first_action_dist.values())
        recs.append({
            "recommendation": f"Expect a §{top_basis} rejection on the first office action.",
            "evidence": f"§{top_basis} appeared in {top_count} of {total_first} first actions ({top_count/total_first*100:.0f}%).",
            "confidence": "high" if total_first >= 10 else "medium",
        })

    if multi_rate > 0.8:
        recs.append({
            "recommendation": "Expect multiple rejection bases stacked in each OA.",
            "evidence": f"Multi-basis stacking rate: {multi_rate:.0%}. This examiner almost always asserts 2+ statutory grounds.",
            "confidence": "high",
        })

    if first_action > 0.1:
        recs.append({
            "recommendation": f"There is a {first_action:.0%} chance of first-action allowance.",
            "evidence": f"First-action allowance rate: {first_action:.0%} of all cases in the docket.",
            "confidence": "medium",
        })
    elif first_action == 0:
        recs.append({
            "recommendation": "First-action allowance is extremely unlikely with this examiner.",
            "evidence": "0% first-action allowance rate. Every case in the docket received at least one rejecting OA.",
            "confidence": "high" if total_rej > 0 else "low",
        })

    return recs
