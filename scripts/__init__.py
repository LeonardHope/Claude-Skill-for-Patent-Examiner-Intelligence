"""Examiner Profile Claude Skill - Python scripts.

Contains:
- ``uspto/`` - vendored USPTO ODP API client scripts (see VENDORED.md)
- Data layer modules (context_resolver, examiner_profile, rejection_fingerprint,
  citation_fingerprint, disposition_stats, appeal_posture, claim_comparator, cache)
- Rendering layer modules (format_profile, dashboard_renderer, action_kits)

All LLM work (qualitative analysis, narrative generation, Action Kit content)
is done by Claude in conversation, not by these Python scripts. See
``DESIGN.md`` section "Analysis split: data layer, Claude, rendering layer".
"""
