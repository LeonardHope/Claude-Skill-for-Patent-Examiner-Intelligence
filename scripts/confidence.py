"""Confidence and data quality module (§7 of DESIGN.md).

Computes per-profile confidence indicators and red flags from the
existing profile dict — no additional API calls. This is the module
that tells the attorney "how much should you trust these numbers."

Red flags:
- New examiner (effective date range < 2 years)
- Thin sample (< 20 apps in docket)
- Very thin sample (< 10 apps)
- High abandonment (> 40% of docket abandoned — may skew stats)
- No rejection data (DSAPI returned zero rejection records)
- No citation data
- No appeal data (can't assess PTAB reversal posture)
- Data recency gap (most recent filing > 1 year old)

Future additions (per DESIGN.md, deferred):
- SPE shadow detection (junior examiner under supervisor review)
- Current workload / queue depth inference
- Per-insight confidence tiers (high/medium/low)
"""

from __future__ import annotations

from datetime import datetime, timezone


def _provenance(value, source_apps, source_calls, threshold, what_would_change_it):
    return {
        "value": value,
        "source_apps": source_apps,
        "source_calls": source_calls,
        "threshold": threshold,
        "what_would_change_it": what_would_change_it,
    }


def compute_confidence(profile: dict) -> dict:
    """Compute confidence indicators and red flags from the profile.

    Args:
        profile: The full profile dict from ``profile_examiner()``.

    Returns:
        A confidence dict with:
        - ``overall``: "high" / "medium" / "low"
        - ``red_flags``: list of {flag, severity, description}
        - ``data_freshness``: most recent filing date in the docket
        - ``sample_size_assessment``: human-readable assessment
    """
    apps = profile.get("apps", [])
    total = len(apps)
    eff = profile.get("effective_date_range", {})
    rf = profile.get("rejection_fingerprint", {})
    cf = profile.get("citation_fingerprint", {})
    ap = profile.get("appeal_posture", {})
    ds = profile.get("disposition_stats", {})

    red_flags: list[dict] = []
    canonical = "derived from profile metadata (no new API calls)"

    # ── Sample size ───────────────────────────────────────────────
    if total < 10:
        red_flags.append({
            "flag": "very_thin_sample",
            "severity": "high",
            "label": "Very thin sample",
            "description": (
                f"Only {total} apps in the docket. Statistical patterns are "
                f"unreliable at this sample size. Use directionally, not as "
                f"a prediction."
            ),
        })
    elif total < 20:
        red_flags.append({
            "flag": "thin_sample",
            "severity": "medium",
            "label": "Thin sample",
            "description": (
                f"{total} apps in the docket — enough for directional signals "
                f"but not for high-confidence predictions."
            ),
        })

    # ── Examiner tenure ───────────────────────────────────────────
    span_years = eff.get("span_years")
    if span_years is not None and span_years < 2.0:
        red_flags.append({
            "flag": "new_examiner",
            "severity": "medium",
            "label": "New examiner",
            "description": (
                f"Docket covers only ~{span_years:.1f} years of activity. "
                f"This examiner may still be developing their examination "
                f"style. Patterns observed may not be stable."
            ),
        })

    # ── Abandonment rate ──────────────────────────────────────────
    if ds:
        abandon_rate = ds.get("abandonment_rate", {}).get("value", 0)
        if abandon_rate > 0.5:
            red_flags.append({
                "flag": "high_abandonment",
                "severity": "medium",
                "label": "High abandonment rate",
                "description": (
                    f"{abandon_rate:.0%} of cases abandoned. Allowance-rate "
                    f"and disposition stats are computed over a docket where "
                    f"most applicants gave up — the examiner's true difficulty "
                    f"level may be even higher than the numbers suggest."
                ),
            })

    # ── Missing data modules ──────────────────────────────────────
    if rf.get("total_rejections", 0) == 0:
        red_flags.append({
            "flag": "no_rejection_data",
            "severity": "medium",
            "label": "No rejection data",
            "description": (
                "The DSAPI returned zero rejection records for this docket. "
                "Either the examiner hasn't issued rejections (unlikely), or "
                "the data hasn't been indexed yet. Rejection fingerprint is "
                "not available."
            ),
        })

    if cf.get("total_citations", 0) == 0:
        red_flags.append({
            "flag": "no_citation_data",
            "severity": "low",
            "label": "No citation data",
            "description": (
                "No citation records found. Citation fingerprint "
                "(kryptonite/paper tiger analysis) is not available."
            ),
        })

    if ap.get("appeals_found", 0) == 0:
        red_flags.append({
            "flag": "no_appeal_data",
            "severity": "low",
            "label": "No appeal data",
            "description": (
                "No PTAB appeals in this docket. Reversal rate and appeal "
                "posture cannot be assessed. This is common for newer "
                "examiners (appeals take ~2 years to reach PTAB)."
            ),
        })

    # ── Data freshness ────────────────────────────────────────────
    latest_filing = eff.get("to", "")
    data_freshness = None
    if latest_filing:
        try:
            latest = datetime.fromisoformat(latest_filing)
            age_days = (datetime.now(timezone.utc) - latest.replace(
                tzinfo=timezone.utc
            )).days
            data_freshness = {
                "latest_filing": latest_filing,
                "age_days": age_days,
                "pretty": eff.get("pretty_to", latest_filing),
            }
            if age_days > 365:
                red_flags.append({
                    "flag": "stale_data",
                    "severity": "medium",
                    "label": "Data may be stale",
                    "description": (
                        f"Most recent filing in the docket is from "
                        f"{eff.get('pretty_to', latest_filing)} "
                        f"({age_days} days ago). The examiner may have "
                        f"changed behavior or been reassigned since then."
                    ),
                })
        except (ValueError, TypeError):
            pass

    # ── Overall confidence ────────────────────────────────────────
    high_flags = sum(1 for f in red_flags if f["severity"] == "high")
    medium_flags = sum(1 for f in red_flags if f["severity"] == "medium")

    if high_flags > 0:
        overall = "low"
    elif medium_flags >= 2:
        overall = "medium"
    elif medium_flags == 1 and total >= 30:
        overall = "medium"
    elif total >= 30 and not red_flags:
        overall = "high"
    else:
        overall = "medium"

    # Sample size assessment
    if total >= 50:
        size_assessment = f"Strong sample ({total} apps) — statistical patterns are reliable."
    elif total >= 20:
        size_assessment = f"Adequate sample ({total} apps) — patterns are directionally reliable."
    elif total >= 10:
        size_assessment = f"Thin sample ({total} apps) — use patterns directionally, not as predictions."
    else:
        size_assessment = f"Very thin sample ({total} apps) — patterns are not statistically reliable."

    return {
        "overall": _provenance(
            value=overall,
            source_apps=[],
            source_calls=[canonical],
            threshold=(
                f"Composite: {high_flags} high-severity flags, "
                f"{medium_flags} medium-severity flags, "
                f"{total} apps in docket. "
                f"High = no flags + 30+ apps. Medium = 1-2 medium flags "
                f"or <30 apps. Low = any high-severity flag."
            ),
            what_would_change_it=(
                "More apps entering the docket; missing data modules "
                "becoming available; time passing (new examiner flag clears "
                "after ~2 years of activity)."
            ),
        ),
        "red_flags": red_flags,
        "data_freshness": data_freshness,
        "sample_size_assessment": size_assessment,
    }
