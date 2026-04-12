"""Markdown chat headline renderer.

Produces the in-conversation Markdown summary that Claude shows inline
when the skill runs. This is the "fast check" — the attorney reads it
in 10 seconds and decides whether to open the full dashboard.

The headline includes:
- Examiner identity + art unit + sample size
- Key numbers: allowance rate, abandonment rate, first-action rate
- Top rejection basis
- Winning pattern summary (if available)
- Confidence level + any red flags
- File path to the dashboard for the full drill-down

This module does NOT generate the dashboard — that's dashboard_renderer.py.
Both consume the same profile_dict.
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional


def format_as_markdown(profile: dict, dashboard_path: Optional[Path] = None) -> str:
    """Render a profile dict as a Markdown chat headline.

    Args:
        profile: The profile dict from ``profile_examiner()``.
        dashboard_path: Path to the generated HTML dashboard file.
            If provided, included as a clickable link at the end.

    Returns:
        A Markdown-formatted string suitable for inline display in the
        Claude conversation.
    """
    examiner = profile.get("examiner", "Unknown")
    art_unit = profile.get("art_unit", "?")
    eff = profile.get("effective_date_range", {})
    sample_size = profile.get("metrics", {}).get("sample_size", {}).get("value", 0)

    lines = []

    # Header
    lines.append(f"## {examiner} (AU {art_unit})")
    span = eff.get("span_description", "")
    pretty_from = eff.get("pretty_from", "")
    pretty_to = eff.get("pretty_to", "")
    if pretty_from and pretty_to:
        lines.append(f"*{sample_size} applications · {pretty_from} – {pretty_to} ({span})*")
    else:
        lines.append(f"*{sample_size} applications*")
    lines.append("")

    # Key numbers
    ds = profile.get("disposition_stats", {})
    if ds:
        allow = ds.get("allowance_rate", {}).get("value", 0)
        abandon = ds.get("abandonment_rate", {}).get("value", 0)
        first_action = ds.get("first_action_allowance_rate", {}).get("value", 0)
        lines.append(f"**Allowance rate: {allow:.0%}** · "
                      f"Abandonment: {abandon:.0%} · "
                      f"First-action allowance: {first_action:.0%}")
        lines.append("")

    # Rejection fingerprint summary
    rf = profile.get("rejection_fingerprint", {})
    basis = rf.get("rejections_by_basis", {}).get("value", {})
    if basis:
        total_rej = rf.get("total_rejections", 0)
        multi = rf.get("multi_basis_rate", {}).get("value", 0)
        top_basis = max(basis, key=basis.get) if basis else "?"
        top_count = basis.get(top_basis, 0)
        top_pct = (top_count / total_rej * 100) if total_rej else 0
        lines.append(f"**Top rejection basis: §{top_basis}** ({top_count} of {total_rej} "
                      f"records, {top_pct:.0f}%) · Multi-basis stacking: {multi:.0%}")
        lines.append("")

    # Winning patterns
    wp = profile.get("winning_patterns", {})
    if wp and wp.get("total_allowed_analyzed", 0) > 0:
        dist = wp.get("primary_pattern_distribution", {}).get("value", {})
        interview_rate = wp.get("interview_rate_in_allowed", {}).get("value", 0)
        claims_rate = wp.get("claims_change_rate_in_allowed", {}).get("value", 0)
        if dist:
            top_pattern = max(dist, key=dist.get)
            top_count = dist[top_pattern]
            total = wp["total_allowed_analyzed"]
            lines.append(f"**What worked:** {top_pattern} ({top_count} of {total} "
                          f"allowed) · Interview rate in allowed: {interview_rate:.0%} · "
                          f"Claims changed: {claims_rate:.0%}")
            lines.append("")

    # Appeal posture
    ap = profile.get("appeal_posture", {})
    if ap and ap.get("appeals_found", 0) > 0:
        rev_rate = ap.get("reversal_rate")
        found = ap["appeals_found"]
        if rev_rate is not None:
            lines.append(f"**PTAB:** {rev_rate:.0%} reversal rate "
                          f"({found} appeal{'s' if found != 1 else ''} decided)")
        else:
            lines.append(f"**PTAB:** {found} appeal{'s' if found != 1 else ''} found, no decisions yet")
        lines.append("")
    elif ap:
        lines.append("**PTAB:** No appeals in this docket.")
        lines.append("")

    # Confidence
    conf = profile.get("confidence", {})
    if conf:
        overall = conf.get("overall", {}).get("value", "?")
        flags = conf.get("red_flags", [])
        flag_labels = [f["label"] for f in flags]
        if flag_labels:
            lines.append(f"**Confidence: {overall}** — {', '.join(flag_labels)}")
        else:
            lines.append(f"**Confidence: {overall}**")
        lines.append("")

    # Dashboard link
    if dashboard_path:
        lines.append(f"**Dashboard:** `{dashboard_path}`")
        lines.append("")

    # Generation metadata
    meta = profile.get("_meta", {})
    lines.append(f"*{meta.get('total_api_calls', '?')} API calls · "
                  f"{meta.get('total_duration_seconds', '?')}s · "
                  f"{'from cache' if meta.get('from_cache') else 'fresh fetch'}*")

    return "\n".join(lines)
