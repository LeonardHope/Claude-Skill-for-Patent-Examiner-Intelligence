---
name: patent-examiner-intelligence
description: Build deep, evidence-grounded profiles of USPTO patent examiners from their public examination history. Use when the user asks to profile an examiner, analyze an examiner, prepare for an examiner interview, draft a response against a specific examiner, decide on appeal-vs-RCE-vs-continuation with a specific examiner, or understand an examiner who has just been assigned. Produces a Markdown chat headline plus a standalone interactive HTML dashboard written to disk.
---

# Patent Examiner Intelligence

> **Status:** V1 **thin slice** — only the data-layer skeleton, a coarse
> status-bucket breakdown, and a minimal dashboard are wired up. Deep
> insights (rejection fingerprint, citation kryptonite, tells, disposition
> histogram, Action Kits, twin cases) are design-complete in
> [`DESIGN.md`](./DESIGN.md) but not yet built. Do not promise the user
> analysis that isn't in the current profile dict.

## What this skill does

Generates a decision-grade profile of a USPTO patent examiner, tailored to
the attorney's specific application when claims are available. The
scaffold produces two output artifacts from the same Python data layer:

1. **A Markdown chat headline** — fast-check summary with the key numbers
   and the dashboard's file path
2. **A standalone interactive HTML dashboard** — self-contained single
   file, opens in any browser, works offline forever, can be emailed or
   archived with the matter record

The dashboard is the primary deliverable for serious drafting work. The
chat headline is the fast check.

## When to fire this skill

Fire when the user says anything along the lines of:

- *"Profile examiner [name]"* / *"Analyze examiner [name]"*
- *"Tell me about examiner [name]"* / *"Who is examiner [name]"*
- *"What should I know about my examiner on [app number]"*
- *"Prep me for an interview with [name]"*
- *"Should I appeal / RCE / continue with [name]"*
- *"New OA from [name], help me draft a response"*
- *"Just got assigned to [name], what can I expect"*

Also fire when the user pastes an office action or mentions an assigned
examiner as part of a prosecution-planning question — even implicitly.

## Context resolution — three paths

Follow DESIGN.md's dual-path context resolution:

**Path A — Application number provided and publicly accessible.**
Call `resolve_from_app(app_number)` to pull the examiner, art unit,
title, status, filing date, and CPC automatically from the file wrapper.
Proceed to profile generation with no follow-up questions.

**Path B — Application number provided but not accessible** (404,
pre-publication, nonpublication request). `resolve_from_app()` returns
`None`. Say to the user in plain English:

> That application doesn't appear to be publicly accessible — that's
> normal for pre-publication or nonpub-request cases. Who's the examiner
> and what's the art unit?

Then proceed with the user's answer to the profile generation step.

**Path C — Direct invocation, no application number.** User says
*"profile examiner Chen, Sarah in AU 2144"*. Skip the resolution step
entirely and go straight to profile generation.

If the user doesn't specify `years`, default to **5**.

## How to run the skill

After resolving the context, run the data-layer orchestrator and the
renderer. Use the project's virtual environment (`.venv/bin/python`)
if the user has already run `get_started.py`; otherwise tell them to
run `python3 get_started.py` first.

```python
import sys
sys.path.insert(0, ".")  # project root

from scripts.context_resolver import resolve_from_app     # Path A only
from scripts.examiner_profile import profile_examiner
from scripts.dashboard_renderer import render_dashboard

# Path A: resolve from app number (if the user gave one)
ctx = resolve_from_app("18345850")  # returns None if inaccessible
examiner = ctx["examiner"]      # e.g. "RICKS, DONNA J"
art_unit = ctx["art_unit"]      # e.g. "2618"

# Build the profile (data layer, no LLM calls from Python)
profile = profile_examiner(
    examiner=examiner,
    art_unit=art_unit,
    years=5,
)

# Render the dashboard (writes to output/<cache_key>.html)
dashboard_path = render_dashboard(profile)
```

A fresh profile takes ~3–10 seconds for a typical examiner (1 API call
per 100 apps, paginated, capped at 1000 apps by default). Subsequent
profiles for the same examiner are cached for 30 days and return in
milliseconds.

## Output — what to show the user

Render the **Markdown chat headline** yourself, in your response to the
user. Use the profile_dict's numeric fields verbatim, and always pair a
prescriptive call with its supporting number (the "prescriptive with
descriptive receipts" voice from DESIGN.md). Example shape:

> **[examiner], AU [unit]**
> *[N] applications in the last [years] years — [breakdown]*
>
> [One-sentence top-level recommendation, if the data supports one]
>
> Dashboard: `file:///.../output/[cache_key].html` — open this for the
> full drill-down and the reasoning trace behind every metric.

Then print the file path so the user can click or `open` it in a browser.

## V1 thin slice — what's in the profile dict

```
profile = {
    "examiner": str,
    "art_unit": str,
    "years": int,
    "generated_at": str (ISO-8601 UTC),
    "cache_key": str,
    "date_range": {"from": str, "to": str},
    "apps": [  # list of dicts, one per app
        {
            "application_number": str,
            "title": str,
            "status": str,
            "status_bucket": "allowed" | "pending" | "abandoned" | "other",
            "filing_date": str,
            "grant_date": str,
            "patent_number": str,
            "examiner": str,
            "art_unit": str,
            "cpc": list of str,
        },
        ...
    ],
    "metrics": {
        "sample_size": {value, source_apps, source_calls, threshold, what_would_change_it},
        "total_in_api": {value, ...},
        "status_breakdown": {value: dict[bucket, count], ...},
    },
    "_meta": {
        "api_calls": list of call records,
        "total_api_calls": int,
        "total_duration_seconds": float,
        "from_cache": bool,
    },
}
```

Every metric is wrapped in a **reasoning-trace provenance struct**:
`{value, source_apps, source_calls, threshold, what_would_change_it}`.
This is what the dashboard's "Why" buttons surface. Do not strip
provenance when summarizing — it's the trust unlock.

## Analysis split — what Python does vs. what Claude does

Per DESIGN.md's "Analysis split" decision, **all LLM work is done by
Claude in conversation**, not by Python. Python returns raw material;
Claude does the qualitative reasoning.

- **Python (data layer)**: fetches apps, computes deterministic stats,
  captures provenance. No LLM calls.
- **Claude in conversation (this file's instructions)**: reads the raw
  material from the profile dict and performs tells extraction,
  twin-case narrative generation, winning-play classification, Action
  Kit recommendations, and Short Version synthesis.
- **Python (rendering layer)**: takes the profile dict + Claude's
  generated narrative content and produces the Markdown chat headline
  and the HTML dashboard.

## What's NOT in V1 thin slice yet

Do not promise these to the user — they are design-complete but not yet
built. If the user asks for any of them, say "that's in the full V1 but
not yet wired up" and offer the thin-slice profile instead.

- **Rejection fingerprint** (§1) — rejection type distribution, signature
  move, trend over time
- **Citation behavior** (§2) — top-cited refs, kryptonite, paper tigers
- **Tells** (§3) — phrases preceding allowance vs. final rejection
- **Full disposition and timing** (§4) — histogram of actions-to-allowance,
  RCE/abandonment/appeal rates, AFCP behavior, continuation treatment
- **Appeal posture** (§5) — PTAB reversal rate via `ptab_search`
- **Your case specifically** (§6) — twin-case matching, predicted
  rejection, recommended response pattern, implicit allowance standard
- **Confidence and data quality** (§7) — per-insight confidence tiers,
  red flags, SPE shadow detection, workload estimate
- **Action Kits** — Interview / Response / Strategic / Expectations
  tactical playbooks
- **Short Version** — the three-paragraph prescriptive summary at the top

## Future prompt templates (placeholders)

When the full insight taxonomy lands, this section will contain the
prompts that guide Claude through each qualitative analysis task:

- `PROMPT_SHORT_VERSION` — how to synthesize the three-paragraph headline
- `PROMPT_TELLS_EXTRACTION` — how to mine tells from raw OA text
- `PROMPT_TWIN_CASE_NARRATIVE` — how to write the twin-case gallery copy
- `PROMPT_INTERVIEW_KIT` — how to populate the Interview Kit cards
- `PROMPT_RESPONSE_KIT` — how to populate the Response Kit cards
- `PROMPT_STRATEGIC_KIT` — how to populate the Strategic Kit cards
- `PROMPT_EXPECTATIONS_KIT` — how to populate the Expectations Kit cards

For now, do not attempt to render these sections — the data layer does
not yet produce the raw material they would operate on.

## Error handling

- **API key missing**: the vendored USPTO client raises
  `APIError("[SETUP_REQUIRED] ...")`. Tell the user to run
  `python3 get_started.py` to configure the key.
- **Application not accessible** (Path B trigger): `resolve_from_app()`
  returns `None`. Ask the user for the examiner and art unit directly.
- **Examiner name format mismatch**: USPTO's `examinerNameText` field is
  typically `"Last, First M"`. If the user gives you a different format,
  try to match it or ask for clarification.
- **Very small sample size** (< 10 apps): say so explicitly in the chat
  headline — tiny samples produce unreliable predictions.
