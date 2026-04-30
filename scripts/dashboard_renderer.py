"""dashboard_renderer — render a profile_dict as a standalone HTML dashboard.

Loads ``templates/dashboard.html.j2``, inlines:
  - the profile data as JSON (so the JS has everything it needs)
  - the ECharts library from ``vendor/echarts.min.js`` (so the file is
    self-contained and works offline)
  - the CSS (already in the template itself)

Writes the result to ``output/<cache_key>.html`` (or a caller-specified
path) and returns the file path.

The output is a single self-contained HTML file that works offline in any
browser, with no external dependencies. It can be emailed, archived in a
matter folder, or opened 5 years from now with the same result.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional


def _slugify_examiner(examiner: str) -> str:
    """Slug-safe examiner name: keep alphanumerics, replace anything else
    with hyphens, collapse runs of hyphens, strip leading/trailing hyphens.

    "LABOGIN, DORETHEA L" → "LABOGIN-DORETHEA-L"
    "Chen, Sarah M." → "Chen-Sarah-M"
    """
    slug = re.sub(r"[^A-Za-z0-9]+", "-", examiner or "").strip("-")
    return slug or "examiner"

try:
    from jinja2 import Environment, FileSystemLoader, select_autoescape
except ImportError:
    raise ImportError(
        "Jinja2 is required for dashboard rendering. "
        "Install with: pip install -r requirements.txt"
    )

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
TEMPLATE_DIR = _PROJECT_ROOT / "templates"
VENDOR_DIR = _PROJECT_ROOT / "vendor"
DEFAULT_OUTPUT_DIR = _PROJECT_ROOT / "output"


# ── Helpers ───────────────────────────────────────────────────────────

def _load_echarts_js() -> str:
    """Load the bundled ECharts minified JS for inlining."""
    echarts_path = VENDOR_DIR / "echarts.min.js"
    if not echarts_path.exists():
        raise FileNotFoundError(
            f"ECharts library not found at {echarts_path}. "
            "The dashboard needs a bundled charting library — re-run "
            "the vendoring step or fetch it from jsdelivr."
        )
    with open(echarts_path, "r", encoding="utf-8") as f:
        return f.read()


# ── Main rendering entry point ────────────────────────────────────────

def render_dashboard(
    profile: dict,
    output_dir: Optional[Path] = None,
    filename: Optional[str] = None,
    recent_apps_limit: int = 12,
    narrative: Optional[dict] = None,
) -> Path:
    """Render the profile as a self-contained HTML dashboard.

    Args:
        profile: The profile dict produced by
            ``examiner_profile.profile_examiner()``.
        output_dir: Directory to write the HTML file to. Defaults to
            ``output/`` in the project root.
        filename: Output filename. Defaults to ``<cache_key>.html`` if
            a ``cache_key`` is present on the profile, or a timestamped
            filename otherwise.
        recent_apps_limit: How many recent apps to show in the table
            (the remaining apps are still in the inlined JSON, available
            to JavaScript interactions).
        narrative: Optional dict of Claude-generated narrative sections
            to embed in the dashboard. Keys:
            - ``synthesis_101``: Claude's analysis of the §101 amendment
              pattern across the examiner's allowed cases. Plain text,
              rendered as-is in the dashboard. This is the big value-add —
              Claude reads the claim texts and explains the pattern.

    Returns:
        Path to the written HTML file.
    """
    if output_dir is None:
        output_dir = DEFAULT_OUTPUT_DIR
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    if filename is None:
        examiner = profile.get("examiner", "")
        art_unit = profile.get("art_unit", "")
        # Use the profile's generated_at date so re-rendering a cached
        # profile preserves the date the data was actually fetched, not
        # the date of the re-render. Falls back to today if missing.
        date_str = ""
        try:
            gen = profile.get("generated_at", "")
            if gen:
                date_str = datetime.fromisoformat(
                    gen.replace("Z", "+00:00")
                ).strftime("%Y-%m-%d")
        except (ValueError, TypeError):
            date_str = ""
        if not date_str:
            date_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")

        if examiner:
            slug = _slugify_examiner(examiner)
            base = f"{slug}-AU{art_unit}" if art_unit else slug
            filename = f"{base}-{date_str}.html"
        else:
            key = profile.get("cache_key")
            if key:
                filename = f"{key}-{date_str}.html"
            else:
                ts = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
                filename = f"profile-{ts}.html"

    # Sort apps by filing date (desc) for the recent-applications table.
    # Each app already carries a pre-computed ``status_bucket`` from the
    # data layer, so the renderer doesn't re-bucket here.
    all_apps = profile.get("apps", [])
    recent_apps = sorted(
        all_apps,
        key=lambda a: a.get("filing_date", "") or "",
        reverse=True,
    )[:recent_apps_limit]

    # Jinja2 environment
    env = Environment(
        loader=FileSystemLoader(str(TEMPLATE_DIR)),
        autoescape=select_autoescape(["html"]),
    )
    template = env.get_template("dashboard.html.j2")

    # Load ECharts for inlining into the page
    echarts_js = _load_echarts_js()

    # Serialize the profile dict to JSON for embedding. The ``</`` →
    # ``<\/`` replacement is a standard defensive escape — without it,
    # any ``</script>`` substring that happens to appear inside a string
    # in the profile (e.g. an application title with literal HTML) would
    # prematurely close the <script> tag that wraps the inlined data.
    # JSON allows ``<\/`` as an alternate spelling for ``/``, so the
    # JavaScript parser sees an identical value.
    profile_json = json.dumps(profile, default=str, ensure_ascii=False)
    profile_json = profile_json.replace("</", "<\\/")

    html = template.render(
        profile=profile,
        recent_apps=recent_apps,
        profile_json=profile_json,
        echarts_js=echarts_js,
        narrative=narrative or {},
    )

    output_path = output_dir / filename
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(html)

    return output_path
