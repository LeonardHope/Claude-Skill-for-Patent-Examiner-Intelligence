# Patent Examiner Intelligence

*A Claude skill for patent attorneys.*

Produces deep, evidence-grounded profiles of USPTO patent examiners — tailored to a specific application when claims are available — to support response drafting, interview preparation, and appeal/RCE decisions.

## Status

**Pre-build.** Design phase complete. Ready to begin V1 scaffold.

See [`DESIGN.md`](./DESIGN.md) for the full architectural specification, the insight taxonomy, the dashboard layout, and the V1 implementation plan.

## What it does

Most "examiner analytics" tools stop at descriptive dashboards of raw numbers — rejection rates, citation counts, allowance percentages. This skill is designed to push further: to give an attorney **decision-grade information based on verifiable data about an examiner's examination history**, with explicit recommendations and the supporting evidence visible alongside every call.

For an attorney drafting a response or preparing for an interview, the questions that actually matter are:

- Which of her references are weak, and which never get overcome?
- What amendments have actually worked on this examiner in cases like mine?
- Is an interview worth the time, and what should I lead with?
- Should I appeal, file an RCE, amend, or continue?

This skill answers those questions by mining the examiner's full prosecution record from public USPTO data.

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
2. **A standalone interactive HTML dashboard written to disk** — the deep deliverable, fully self-contained, opens in any browser, works offline forever, lives in the matter folder, can be emailed or archived

The dashboard is the primary deliverable for serious work — it's where the attorney spends twenty minutes when actually drafting. Both outputs come from the same Python data layer; the dashboard is not a separate code path.

## Design principles

- **Decision-grade or nothing.** Every feature is measured against a single test: does it draw from the examiner's verifiable examination record, and does it produce something an attorney can actually act on? If not, it belongs in a different skill.

- **Prescriptive with receipts.** Every recommendation carries its supporting number adjacent. Not *"schedule an interview"* alone. Not *"post-interview allowance rate is 67%"* alone. Both: ***"Schedule an interview — her post-interview allowance rate is 67% vs. 43% paper-only."*** The attorney can override the call if they disagree with the data.

- **Reasoning trace as the trust unlock.** If the attorney can't see how the AI arrived at a recommendation, they won't trust it — and a recommendation an attorney won't trust is worse than no recommendation at all. Every prescription in the dashboard has a "Why" button that exposes the supporting cases, the threshold logic, and what would change the recommendation. The dashboard *is* the receipts layer.

- **Consulting-firm aesthetic with a fixed classic palette.** McKinsey-style: deep navy, charcoal, cream, single restrained accent color. No theming engine, no color picker, no firm branding. The visual restraint is part of the deliverable's authority.

- **Self-contained, offline, archivable.** The dashboard is one HTML file that opens in any browser, works without an Internet connection, and lives in the matter folder forever. It can be emailed to a colleague or archived with the case record. No server, no install ritual for the end user.

## Roadmap

### V1 — Examiner profile + Action Kits + Dashboard
The core profile (rejection fingerprint, citation behavior, tells, disposition, appeal posture, twin case matching, implicit allowance standard, confidence/data quality), all four **Action Kits** tuned to the moment of invocation (Interview / Response / Strategic / Expectations), and the standalone HTML dashboard with reasoning-trace surfacing throughout. Built entirely on USPTO public APIs — no PDF mining required.

### V2 — Verbatim language layer
Adds PDF extraction of interview summaries and successful applicant responses to attach the *exact phrasings* that worked. The V1 dashboard tells the attorney *what* worked; V2 supplies *the words to use*.

## Architecture overview

- **Standalone Claude skill**, not a submodule. Vendors a small set of USPTO API client scripts so it can be installed and run independently.
- **Natural-language invocation.** The user talks to Claude; the skill's `SKILL.md` is the routing brain that extracts context, asks follow-ups, and orchestrates the Python data layer.
- **Dual-path context resolution.** Either the attorney provides an application number (and the examiner is auto-pulled from the file wrapper), or the attorney names the examiner and art unit directly (for nonpublication or pre-publication cases).
- **Per-examiner caching is non-optional.** A deep profile takes 150–400 API calls across rate-limited endpoints; profiles are cached per `(examiner, art unit, years)` and refreshed on demand.
- **Reasoning trace baked into the data layer from day one.** Every metric and recommendation is wrapped in a provenance struct so the dashboard's "Why" affordances have real data to surface — adding this later would be a rebuild.

## Data sources and caveats

The skill uses the public USPTO Open Data Portal (ODP) and DSAPI endpoints. Coverage caveats are documented in [`DESIGN.md`](./DESIGN.md), but in summary: published pending applications are fully accessible (file wrapper, OAs, citations, examiner search notes); unpublished and nonpublication-request cases are not in ODP until grant; the structured rejections dataset covers June 2018 onward with a ~180-day delay from current date.

## Why this exists

Generic examiner analytics dashboards already exist. They show numbers. They don't make calls. This skill is built on the bet that what an attorney actually needs at 9pm before a response is due is **a clear recommendation, the data behind it, and a path to verify it** — not another dashboard to interpret. The reasoning trace is what makes the recommendation trustworthy enough to act on; without it, you're back to interpreting raw data, and the tool has added nothing.

## License

This project is licensed under the **PolyForm Noncommercial License 1.0.0**. See [`LICENSE`](./LICENSE) for the full text.

In short: free for non-commercial use (hobbyists, individual practitioners, students, researchers, and evaluation). Commercial use requires a separate license — please contact the author for terms.

---

For the full architectural specification — the insight taxonomy, the dashboard layout, the data layer plumbing, and the V1 implementation checklist — see [`DESIGN.md`](./DESIGN.md).
