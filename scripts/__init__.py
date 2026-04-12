"""Examiner Profile Claude Skill - Python scripts.

Contains:
- ``uspto/`` - vendored USPTO ODP API client scripts (see VENDORED.md)
- Data layer modules (context_resolver, examiner_profile, rejection_fingerprint,
  citation_fingerprint, disposition_stats, appeal_posture, claim_comparator, cache)
- Rendering layer modules (format_profile, dashboard_renderer, action_kits)

All LLM work (qualitative analysis, narrative generation, Action Kit content)
is done by Claude in conversation, not by these Python scripts. See
``DESIGN.md`` section "Analysis split: data layer, Claude, rendering layer".

Side effect on import: loads ``.env`` from the project root so the vendored
USPTO client (which computes its own project-root path assuming the original
flat layout and therefore looks in the wrong place under our nested
``scripts/uspto/`` vendoring) finds ``USPTO_ODP_API_KEY`` already present in
``os.environ`` by the time it checks. This preserves the vendored-verbatim
principle — we don't touch ``uspto_client.py``'s path computation, we just
front-load the env vars before its first use.
"""

from pathlib import Path as _Path

try:
    from dotenv import load_dotenv as _load_dotenv
    _PROJECT_ROOT = _Path(__file__).resolve().parent.parent
    _load_dotenv(dotenv_path=_PROJECT_ROOT / ".env")
except ImportError:
    # python-dotenv not installed — fall back to whatever env vars the shell
    # provides. ``uspto_client.require_odp_key()`` will surface a clear error
    # if the key is still missing when an actual API call is attempted.
    pass
