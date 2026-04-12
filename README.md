# Patent Examiner Intelligence

*A Claude skill for patent attorneys.*

Produces deep, evidence-grounded profiles of USPTO patent examiners — tailored to a specific application when claims are available — to support response drafting, interview preparation, and appeal/RCE decisions.

## Status

**V1 in active development.** Core profile pipeline is operational: context resolution, rejection fingerprint, citation fingerprint, disposition stats, appeal posture, and the standalone HTML dashboard are all built and tested against live USPTO data. Remaining for full V1: tells extraction, twin-case matching, confidence flags, Action Kits, and the Markdown chat headline renderer.

See [`DESIGN.md`](./DESIGN.md) for the full architectural specification, and [`SKILL.md`](./SKILL.md) for the Claude routing brain.

## What it does

Most "examiner analytics" tools stop at descriptive dashboards of raw numbers — rejection rates, citation counts, allowance percentages. This skill pushes further: it gives an attorney **decision-grade information based on verifiable data about an examiner's examination history**, with explicit recommendations and the supporting evidence visible alongside every call.

For an attorney drafting a response or preparing for an interview, the questions that actually matter are:

- Which of her references are weak, and which never get overcome?
- What amendments have actually worked on this examiner in cases like mine?
- Is an interview worth the time, and what should I lead with?
- Should I appeal, file an RCE, amend, or continue?

This skill answers those questions by mining the examiner's full prosecution record from public USPTO data.

## What's in the profile today

| Module | Status | What it computes |
|---|---|---|
| **§1 Rejection Fingerprint** | Built | Statutory basis distribution (§101/§102/§103/§112/DP), multi-basis stacking rate, first-action basis distribution, rejection trend by year |
| **§2 Citation Fingerprint** | Built | Top-cited references ranked by frequency, kryptonite refs (never overcome), paper tigers (never blocked allowance), patent vs. NPL ratio |
| **§4 Disposition Stats** | Built | Allowance rate, abandonment rate, first-action allowance rate, actions-to-allowance histogram (OA count distribution for allowed apps) |
| **§5 Appeal Posture** | Built | PTAB appeal outcomes, reversal rate, grounds distribution, appeal rate, small-sample caveat |
| **§3 Tells** | Planned | Phrases preceding allowance vs. final rejection (Claude extracts in conversation) |
| **§6 Twin Cases** | Planned | Structurally-closest cases with outcomes and amendment paths |
| **§7 Confidence** | Planned | Per-insight confidence tiers, red flags, SPE shadow, workload |
| **Action Kits** | Planned | Interview / Response / Strategic / Expectations tactical playbooks |

Every metric is wrapped in a **reasoning-trace provenance struct** (`{value, source_apps, source_calls, threshold, what_would_change_it}`) so the dashboard's "Why" buttons have real data to surface.

## Who it's for

Patent attorneys handling US prosecution who want sharper insight into their assigned examiners — practitioners who already have working drafting habits and want AI augmentation rather than replacement, who prefer decisive, evidence-backed recommendations over raw data dumps, and who often handle pre-publication or non-publication cases.

## When to use it

Four primary moments:

1. **Response drafting** — a non-final OA is in hand and drafting is underway
2. **Interview prep** — an examiner interview is scheduled in the next week or two
3. **Strategic decision** — appeal vs. RCE vs. continuation; deciding which path to take
4. **First encounter** — the examiner is newly assigned, no OA yet, setting expectations

## How it works

The user talks to Claude in natural language. Claude reads the skill, runs the Python data layer, and produces two output artifacts from the same underlying data:

1. **A Markdown headline rendered inline in the chat** — the fast-check summary with the top recommendations and the dashboard's file path
2. **A standalone interactive HTML dashboard written to disk** — the deep deliverable, fully self-contained (~1 MB), opens in any browser, works offline forever, lives in the matter folder, can be emailed or archived

A fresh profile takes **2–5 minutes** depending on docket size (the per-app iteration through the rejections and citations DSAPIs is rate-limited). Profiles are cached for 30 days; subsequent lookups are near-instant.

## Design principles

- **Decision-grade or nothing.** Every feature is measured against a single test: does it draw from the examiner's verifiable examination record, and does it produce something an attorney can actually act on? If not, it belongs in a different skill.

- **Prescriptive with receipts.** Every recommendation carries its supporting number adjacent. Not *"schedule an interview"* alone. Not *"post-interview allowance rate is 67%"* alone. Both: ***"Schedule an interview — her post-interview allowance rate is 67% vs. 43% paper-only."*** The attorney can override the call if they disagree with the data.

- **Reasoning trace as the trust unlock.** If the attorney can't see how the AI arrived at a recommendation, they won't trust it — and a recommendation an attorney won't trust is worse than no recommendation at all. Every chart and metric in the dashboard has a "Why" button that exposes the supporting data, the threshold logic, and what would change the result.

- **Modern analytics product aesthetic.** Bold typography, semantic color (green/amber/red for outcomes), card-based layouts, large hero metrics. Visuals that look high-end when screen-shared to a client. Not a restrained consulting PDF — a product that feels alive.

- **Self-contained, offline, archivable.** The dashboard is one HTML file (ECharts + data + CSS all inlined) that opens in any browser, works without an Internet connection, and lives in the matter folder forever. It can be emailed to a colleague or archived with the case record. No server, no install ritual.

## Architecture

- **Standalone Claude skill**, not a submodule. Vendors a small set of USPTO API client scripts so it can be installed and run independently.
- **Three-stage computation.** Pure Python data layer (fetching, caching, deterministic stats) → Claude in conversation (qualitative analysis, narrative synthesis, recommendations) → Pure Python rendering layer (Markdown headline, HTML dashboard). No Anthropic API key needed — Claude *is* the LLM.
- **Dual-path context resolution.** Either the attorney provides an application number (examiner auto-pulled from the file wrapper) or names the examiner and art unit directly (for nonpublication or pre-publication cases).
- **Per-examiner caching.** A deep profile requires 80–250 API calls across rate-limited endpoints. Profiles are cached per `(examiner, art unit, years)` and refreshed on demand or after 30 days.
- **Reasoning trace baked in from day one.** Every metric is wrapped in a provenance struct so the dashboard's "Why" affordances have real data to surface — adding this later would have been a rebuild.

## Getting started

```bash
# Clone the repo
git clone https://github.com/LeonardHope/Claude-Skill-for-Patent-Examiner-Intelligence.git
cd Claude-Skill-for-Patent-Examiner-Intelligence

# Run the setup wizard (creates venv, installs deps, prompts for API key)
python3 get_started.py
```

The setup wizard will:
1. Create a Python virtual environment (`.venv`)
2. Install dependencies (`requests`, `python-dotenv`, `Jinja2`)
3. Prompt for your USPTO ODP API key ([get one free](https://data.uspto.gov/myodp))
4. Save the key to `.env` (git-ignored, mode 600)

## Roadmap

### V1 — What's built
- Context resolution (app number → examiner + AU auto-pull, with fallback)
- §1 Rejection Fingerprint (per-app DSAPI iteration, statutory basis distribution)
- §2 Citation Fingerprint (top refs, kryptonite/paper tiger classification)
- §4 Disposition Stats (allowance/abandonment rates, first-action rate, OA histogram)
- §5 Appeal Posture (PTAB decisions joined to docket by app number)
- Standalone HTML dashboard with ECharts visualizations and reasoning-trace "Why" buttons
- Per-examiner JSON caching (30-day freshness)
- `SKILL.md` routing brain for Claude invocation

### V1 — What's coming
- §3 Tells extraction (Claude-in-conversation, guided by SKILL.md prompts)
- §6 Twin-case matching (structural claim comparison when claims are provided)
- §7 Confidence & Data Quality (red flags, SPE shadow, workload)
- Action Kits (Interview / Response / Strategic / Expectations tactical playbooks)
- `format_profile.py` (Markdown chat headline renderer)

### V2 — Verbatim language layer
Adds PDF extraction of interview summaries and successful applicant responses to attach the *exact phrasings* that worked. V1 tells you *what* worked; V2 supplies *the words to use*.

## Data sources and caveats

The skill uses the public USPTO Open Data Portal (ODP) and DSAPI endpoints. Coverage caveats are documented in [`DESIGN.md`](./DESIGN.md), but in summary:

- Published pending applications are fully accessible (file wrapper, OAs, citations, examiner search notes)
- Unpublished and nonpublication-request cases are not in ODP until grant
- The structured rejections dataset covers June 2018 onward with a ~180-day lag
- The `examinerNameText` field reflects the *current* examiner only — historical reassignments are not visible

## License

This project is licensed under the **PolyForm Noncommercial License 1.0.0**. See [`LICENSE`](./LICENSE) for the full text.

In short: free for non-commercial use (hobbyists, individual practitioners, students, researchers, and evaluation). Commercial use requires a separate license — please contact the author for terms.

---

For the full architectural specification — the insight taxonomy, the dashboard layout, the data layer plumbing, and the V1 implementation checklist — see [`DESIGN.md`](./DESIGN.md).
