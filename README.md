# Patent Examiner Intelligence

Patent Examiner Intelligence is a Claude skill — an AI-powered tool that a patent attorney invokes through natural conversation with Claude. The attorney asks Claude to profile an examiner, and the skill handles the rest: fetching data from the USPTO's public APIs, computing the analysis, and producing an interactive HTML dashboard that can be opened in any browser, emailed to a colleague, or archived with the case file.

The skill builds a comprehensive, data-driven profile of any USPTO patent examiner using their publicly available examination history. It surfaces the patterns that matter for prosecution strategy — rejection tendencies, allowance rates, appeal outcomes, and what actually worked to get cases allowed — and delivers them with full provenance so every number can be verified.

## Dashboard

The dashboard is the primary deliverable — a self-contained HTML file that works offline and can be emailed or archived with the case record.

![Header with examiner identity, confidence assessment, and Action Kit cards](assets/dashboard-01-header-and-action-kits.png)

The header identifies the examiner, art unit, docket size, and coverage window at a glance. A color-coded confidence assessment flags data quality issues (thin sample, high abandonment, stale data) as a bulleted list. Below that, four Action Kit cards deliver specific, data-backed recommendations for response strategy, interview value, appeal/RCE decisions, and what to expect from a first encounter — each tagged with a high/medium/low confidence badge so the attorney can see how strong each signal is.

![Status breakdown, PTAB appeal posture, disposition stats with RCE histogram, and continuity chains](assets/dashboard-02-stats-and-charts.png)

The status breakdown donut shows the outcome distribution across the examiner's docket (allowed, pending, abandoned). The PTAB appeal posture card surfaces reversal rate, decided outcomes, and grounds — and includes historical appeal decisions on older cases outside the docket window, found via the examiner's name in PTAB decision records. Disposition stats show allowance, abandonment, and first-action allowance rates as large hero numbers, alongside an actions-to-allowance histogram and an RCE-cycles histogram showing how many RCE rounds it typically takes to reach allowance. The Continuity Chains card shows what fraction of the docket is continuations (CON/CIP/DIV) vs. originals, and compares allowance rates across parentage types — telling the attorney whether a continuation strategy historically pays off with this examiner.

![RCE outcomes cross-tab, rejection fingerprint, and filing year trend](assets/dashboard-03-rce-and-rejection-fingerprint.png)

The RCE Outcomes card shows what fraction of abandoned cases had filed an RCE before giving up, plus a cross-tab of outcome (allowed vs. abandoned) by RCE count — answering "is RCEing this examiner productive, or do applicants RCE and still abandon?" The rejection fingerprint breaks down the examiner's statutory basis usage (§101, §102, §103, §112, DP) as a horizontal bar chart with total office actions and multi-basis stacking rate as hero stats. Cases examined by filing year shows the examiner's docket volume over time. Every chart element is clickable — clicking a bar opens a drill-down panel showing the underlying applications.

![How applicants overcame each rejection basis, broken down by §101/§102/§103/§112/DP with per-case detail](assets/dashboard-04-overcoming-breakdown.png)

For each allowed case, the tool examines the file wrapper documents between the last rejecting office action and the notice of allowance to identify what the applicant did to overcome each rejection basis. Per-basis cards show the breakdown — how many cases used amendments, after-final amendments, or interviews — with interview-usage and claims-changed percentages. A per-case detail table lists every allowed case, its path to allowance (amendment, interview + amendment, after-final, first-action allowance), and the details that led to allowance.

![The actual §101-overcoming claim amendment shown as the filed PDF page with redlined claim text](assets/dashboard-05-verbatim-amendment.png)

The verbatim layer identifies the **specific amendment that caused the examiner to withdraw §101** — not the final response to allowance, the exact response that overcame eligibility — by tracking the per-OA rejection timeline. For each §101-overcoming case, the actual PDF pages of the filed claims (with redlines and insertions) are embedded directly in the dashboard. The attorney sees the real document as filed, not a summary or OCR'd text. When invoked through Claude, the dashboard also includes Claude's synthesized analysis of what structurally worked across the successful amendments.

![§101 amendment pattern — OCR'd independent claim 1 text from each successful case, for pattern comparison](assets/dashboard-06-101-pattern.png)

For each §101-overcoming case, claim 1 is OCR'd and presented as structured text alongside the other successful cases. Reading across them side-by-side reveals the structural pattern — what type of limitation this examiner accepts as satisfying subject-matter eligibility. This is the raw material the attorney uses to inform their own claim amendment strategy.

> *Screenshots from a profile of examiner SHEPPERD, ERIC W (AU 2492).*

## Status

**V1 + V2 complete.** All modules built, tested against live USPTO data, and producing full interactive dashboards with verbatim §101-overcoming amendments. See the [module list](#whats-in-the-profile) below.

## The problem it solves

Before drafting a response or walking into an examiner interview, an attorney needs to understand who they're dealing with. The examiner's track record — what they reject, what references they reach for, how often they allow, whether appeals succeed — is all public data. But assembling it manually from USPTO sources takes hours, and existing analytics tools stop at surface-level statistics.

This tool does the assembly automatically and goes further: it shows how many office actions it typically takes to get to allowance, whether the examiner's PTAB appeal record suggests an appeal is worth pursuing, and what applicants specifically did to overcome each type of rejection. Every number links back to the underlying cases on USPTO Patent Center so the attorney can verify any claim the tool makes.

## What's in the profile

| Module | What it computes |
|---|---|
| **§1 Rejection Fingerprint** | Statutory basis distribution (§101/§102/§103/§112/DP), multi-basis stacking rate, first-action basis distribution, rejection trend by year |
| **§3 Tells** | Phrases preceding allowance vs. final rejection (Claude extracts in conversation via SKILL.md prompts) |
| **§4 Disposition Stats** | Allowance rate, abandonment rate, first-action allowance rate, actions-to-allowance histogram |
| **§5 Appeal Posture** | PTAB appeal outcomes, reversal rate, grounds distribution, appeal rate. Searches both the current docket AND the examiner's historical appeal record by name, so it catches affirmed/reversed decisions on older cases outside the 5-year window |
| **§6 Twin Cases** | CPC-matched cases in the docket with outcomes, OA counts, and winning patterns — shows how similar cases fared |
| **§7 Confidence** | Overall confidence level (high/medium/low), red flags (thin sample, new examiner, high abandonment, missing data, stale data) |
| **Winning Patterns** | What applicants did to get allowed — amendment, interview, RCE, after-final, argument-only, first-action allowance. Broken down by rejection basis: "for cases where §101 was asserted, what pattern preceded allowance?" |
| **RCE Analysis** | Average RCEs required to reach allowance, RCE histogram (0/1/2/3+), fraction of allowed cases that needed ≥1 RCE, and a cross-tab of outcome (allowed vs. abandoned) by RCE count. Answers: "is RCEing this examiner productive, or do applicants RCE and still abandon?" |
| **Continuity Chains** | Parent/child continuation relationships across the docket. Shows what fraction of the docket is continuations (CON/CIP/DIV) vs. originals, and compares allowance rates across parentage types. Tells the attorney whether a continuation strategy historically pays off with this examiner. |
| **§101 Overcoming Amendments (V2)** | The actual claim amendments that overcame the examiner's §101 rejections, shown as embedded PDF page images. Tracks the per-OA rejection timeline to find the exact response that caused the examiner to withdraw §101 — not the final response, the specific one that overcame eligibility. Capped at a configurable number of examples (default 10, most recent first) to keep build times and file sizes manageable. |
| **§101 Amendment Pattern (V2)** | OCR'd independent claim 1 text from each §101-overcoming case, presented side-by-side so the attorney can identify the structural pattern across successful amendments. When invoked through Claude, includes Claude's synthesis of the pattern and specific amendment suggestions. |
| **Action Kits** | Data-driven recommendations for Response Strategy, Interview Value, Appeal/RCE Strategy, and What to Expect |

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

A fresh profile takes **3–15 minutes** depending on docket size (the per-app iteration through the rejections, citations, continuity, and file wrapper endpoints is rate-limited to ~30–60 calls/min). A small docket (50 apps) completes in 3–4 min; a large, high-allowance docket (130+ apps with many §101 amendments to embed) can run 10–15 min. Profiles are cached for 30 days; subsequent lookups are near-instant.

## Design principles

- **Decision-grade or nothing.** Every feature is measured against a single test: does it draw from the examiner's verifiable examination record, and does it produce something an attorney can actually act on? If not, it belongs in a different skill.

- **Prescriptive with receipts.** Every recommendation carries its supporting number adjacent. Not *"schedule an interview"* alone. Not *"post-interview allowance rate is 67%"* alone. Both: ***"Schedule an interview — their post-interview allowance rate is 67% vs. 43% paper-only."*** The attorney can override the call if they disagree with the data.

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
2. Install dependencies (`requests`, `python-dotenv`, `Jinja2`, `pypdf`, `pytesseract`, `pdf2image`)
3. Prompt for your USPTO ODP API key ([get one free](https://data.uspto.gov/myodp))
4. Save the key to `.env` (git-ignored, mode 600)

## Roadmap

### V1 — Complete
All modules built and operational:
- Context resolution (app number → examiner + AU auto-pull, with fallback)
- §1–§7 insight modules (rejection fingerprint, tells, disposition stats, appeal posture, twin cases, confidence)
- Winning patterns analysis (what worked to get allowed)
- Data-driven Action Kits (Response / Interview / Strategic / Expectations)
- Standalone HTML dashboard with ECharts, chart drill-down, reasoning-trace "Why" buttons, download (HTML + PDF), and data methodology section
- Markdown chat headline renderer for in-conversation output
- Per-examiner JSON caching (30-day freshness)
- SKILL.md routing brain with prompt templates for Claude-in-conversation tasks

### V2 — Complete
Verbatim amendment layer. For each allowed case in the examiner's docket, identifies the **specific claim amendment that caused the examiner to withdraw each rejection basis** (§101, §102, §103, etc.). Tracks the per-OA rejection timeline to find the exact transition point where each basis was dropped, downloads the CLM document filed in that window, and embeds the actual PDF pages as images in the dashboard. The attorney sees the exact claims as filed — not OCR'd text, not a summary, the real document.

V1 told the attorney *what type of action* worked (amendment, interview, RCE). V2 shows them *the actual claim language* that convinced this specific examiner to withdraw the rejection.

Requires Tesseract OCR and poppler-utils as system dependencies (`brew install tesseract poppler`).

## Data sources and caveats

The skill uses the public USPTO Open Data Portal (ODP) and DSAPI endpoints. Coverage caveats are documented in [`DESIGN.md`](./DESIGN.md), but in summary:

- Published pending applications are fully accessible (file wrapper, OAs, citations, examiner search notes)
- Unpublished and nonpublication-request cases are not in ODP until grant
- The structured rejections dataset covers June 2018 onward with a ~180-day lag
- The `examinerNameText` field reflects the *current* examiner only — historical reassignments are not visible

## License

This project is licensed under the **MIT License**. See [`LICENSE`](./LICENSE) for the full text. Copyright 2026 Leonard J. Hope.

---

For the full architectural specification — the insight taxonomy, the dashboard layout, the data layer plumbing, and the V1 implementation checklist — see [`DESIGN.md`](./DESIGN.md).
