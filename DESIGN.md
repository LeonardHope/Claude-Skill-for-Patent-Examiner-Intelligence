# Patent Examiner Intelligence — Design Document

**Status:** Design phase, pre-build. All design questions resolved. Ready to begin V1 scaffold.

**Last updated:** 2026-04-12

---

## The Vision

**This tool's job is to give the attorney decision-grade information based on verifiable data about an examiner's examination history — nothing else.** Any feature gets measured against that scope: does it draw from the examiner's verifiable examination record, and does it produce something an attorney can actually act on? If not, it belongs in a different skill.

A standalone Claude skill that generates a deep, evidence-grounded profile of a USPTO patent examiner — tailored to the attorney's specific application when claims are available — to support response drafting, interview preparation, and appeal/RCE decisions.

Unlike generic "examiner analytics" tools that present dashboards of numbers, this skill pushes for Layer 3 (predictive) and Layer 4 (prescriptive) insights: not just *"what this examiner has done"* but *"what she will likely do on your case"* and *"what you should actually do about it."*

The user talks to Claude in natural language. Claude reads this skill, chains the Python function calls, and produces two output artifacts from the same data layer: a **Markdown headline rendered inline in the chat** (the fast-check summary with top recommendations and the dashboard file path) and a **standalone interactive HTML dashboard written to disk** (the deep deliverable, fully self-contained, opens in any browser, works offline, lives in the matter folder, can be emailed or archived).

---

## Who It's For

Patent attorneys who:
- Handle US prosecution and want sharper insight into assigned examiners
- Have existing prosecution workflows and want AI augmentation, not replacement
- Prefer decisive, evidence-backed recommendations over raw data dumps
- May have clients who don't publish (nonpub-request cases)

---

## Primary Use Cases (The Moments It Gets Called)

1. **Response drafting** — attorney just received a non-final OA and needs to draft. Value: "what amendments work on this examiner, which of her references are weak vs. strong, whether to push for an interview."

2. **Interview prep** — examiner interview coming up, attorney has 15–30 minutes of live negotiation. Value: "what she'll concede, what she holds firm on, phrases signaling allowance, topics to lead with." (V2 strength)

3. **Strategic decision** — appeal vs. RCE vs. continuation. Value: "PTAB reversal rate, how she behaves post-RCE, whether she's locked in."

4. **First encounter** — examiner just assigned, no OA yet. Value: expectation-setting, first-action allowance rate, likely rejection profile.

---

## Architectural Decisions (Locked In)

### Standalone, not a submodule
The skill must be installable and usable without the USPTO skill being present. Vendor (copy) the specific USPTO client scripts needed; do not import from a sibling directory.

### Vendored USPTO scripts live in `scripts/uspto/`
Clean boundary between copied infrastructure and new analytical code. Include a `VENDORED.md` noting origin, copy date, and upstream commit hash. Each copied file gets a header comment flagging it as vendored.

### Files to vendor from `/Users/leonard/Projects/USPTO Claude Skill/uspto-patent-search/scripts/`

**V1 minimum (5 files):**
- `uspto_client.py` — shared HTTP client, auth, rate limiting, retry
- `patent_search.py` — `search_by_examiner`, `search_patents`
- `file_wrapper.py` — `get_application`, `get_application_documents`
- `office_actions_search.py` — `search_rejections`, `search_office_action_text`, `search_office_action_citations`
- `format_results.py` — referenced by the above

**V1 recommended addition (+1 file):**
- `ptab_search.py` — `search_appeal_decisions(query=examiner_name)` supports an examiner filter directly, yielding free appeal posture data

**V2 addition (+1 file):**
- `download_documents.py` — for downloading interview summaries and applicant responses as PDFs (for text extraction)

### Dual-path context resolution

The user can either provide an application number or skip it. The skill handles both:

**Path A (app number provided, case accessible):**
1. Call `file_wrapper.get_application(app_num)`
2. If accessible: extract `applicationMetaData.examinerNameText`, `groupArtUnitNumber`, CPC, title, filing date automatically
3. Proceed with profile

**Path B (app number provided but not accessible):**
1. `get_application()` returns 404 or lacks the examiner field
2. Claude asks in plain English: *"That application doesn't appear to be publicly accessible — that's normal for pre-publication or nonpub-request cases. Who's the examiner and what's the art unit?"*
3. User responds in chat
4. Proceed with profile

**Path C (direct, no app number):**
User says *"profile examiner Sarah Chen in AU 2144"* — no app number, straight to `profile_examiner("Sarah Chen", "2144")`.

### This is a Claude skill, not a CLI

- User interface is **natural language** in the chat
- Python scripts expose **functional APIs**: `profile_examiner(examiner, art_unit, years=5, claims=None, cpc=None) -> dict`
- CLI entry points may exist for testing but are not the primary interface
- `SKILL.md` is the routing brain that teaches Claude when to trigger, how to extract context, when to ask follow-ups
- **No blocking `input()` calls** in Python — Claude asks follow-ups in the conversation
- **Claims come from conversation context** (pasted text or attached file read by Claude), not from file path arguments
- **Outputs are dual-format from one data layer**: a Markdown headline rendered inline in the chat AND a standalone interactive HTML dashboard written to disk. Both come from the same Python `profile_examiner()` data layer; Claude shows the chat headline and prints the dashboard's file path so the attorney can double-click to open it.

### Caching is non-optional

A deep profile requires 150–400 API calls across rate-limited endpoints (ODP and DSAPI both 60/min). First run: 3–17 minutes depending on `years`. Cache keyed by normalized `examiner name + art unit + years window`. Refresh on explicit request or if older than 30 days. Incremental updates by diffing against the cached app list.

### Analysis split: data layer, Claude, rendering layer

The skill has three cleanly separated stages:

- **Pure Python data layer** — fetching, caching, deterministic stats (rejection rates, citation frequencies, disposition counts, histograms), provenance capture. Returns a `profile_dict` with raw material (OA text, twin-case amendment text, disposition timelines) and computed metrics. **No LLM calls from Python.**
- **Claude in conversation** — all qualitative analysis (tells extraction, twin-case narrative generation, winning-play classification, Action Kit recommendations, Short Version synthesis). Claude reads raw material from the profile dict and does the LLM work inline during response generation. `SKILL.md` carries the prompts that guide Claude through each qualitative task.
- **Pure Python rendering layer** — `format_profile.py` (Markdown chat headline) and `dashboard_renderer.py` (HTML dashboard) accept the data dict *plus* Claude's generated narrative content as arguments, then produce the final artifacts.

**Implications for the build:**
- No `language_extraction.py` Python file. The data layer returns raw OA text; Claude extracts tells in-conversation.
- Twin-case narratives, winning-play classification, and Action Kit content are Claude's job, guided by `SKILL.md` prompts.
- Zero Python-side LLM dependency, zero Anthropic API key requirement, zero rate limiting beyond USPTO's.

### Reasoning trace as a first-class principle

Every metric and recommendation in the profile dict carries provenance, captured *as it computes*, not bolted on later. Every leaf in the profile dict is wrapped in a provenance struct: `{value, source_apps, source_calls, threshold, what_would_change_it}`.

- **value** — the metric or recommendation itself
- **source_apps** — application numbers that produced this value
- **source_calls** — API calls that produced this value
- **threshold** — the test that was applied
- **what_would_change_it** — what would flip the recommendation

**If the attorney can't see how the AI arrived at a recommendation, they won't trust it — and a recommendation an attorney won't trust is worse than no recommendation at all.** The reasoning trace is what makes the dashboard's "Why" buttons real. Without it, the dashboard is a prettier black box. Bolting it on later is a rebuild — every component (rejection fingerprint, citation classifier, action kits, twin case matcher) has to record provenance during its own computation, so the discipline lands in V1 from the first commit.

The Vision's "decision-grade information based on verifiable data" framing makes this non-optional: an attorney can't act on a recommendation they can't verify, so the verification path has to be one click away from every assertion in the dashboard.

---

## Critical Constraint: No Examiner Filter on Rejections API

The `search_rejections`, `search_office_action_text`, and `search_office_action_citations` endpoints do NOT support filtering by examiner name. Explicit in the vendored `office_actions_search.py`:

> *"The oa_rejections API does not have examiner name or patent number fields. Search by application number or art unit instead."*

The chain is necessarily: `search_by_examiner` (with art unit + date filter via `search_patents`) → iterate per-app for rejections/text/citations. **Not a single query.** This drives latency and caching.

`ptab_search.search_appeal_decisions` DOES support examiner filter — which is why PTAB appeal posture is essentially free in V1.

---

## Data Coverage Caveats

- **Rejections DSAPI:** covers June 1, 2018 to ~180 days before current date. Very recent OAs may be missing from structured data; fall back to parsing OA text.
- **Enriched citations dataset:** frozen October 2017 – April 2019. Useless for current work. Use non-enriched citations endpoint.
- **OA text coverage:** "varies" per script comments. Needs empirical characterization during implementation.
- **Publication boundary:** unpublished applications (< 18 months from priority) are not in ODP. Cases filed under 122(b)(2)(B) nonpublication request are never in ODP until grant.
- **Published pending applications ARE fully accessible**, including file wrapper, examiner OAs, cited references, and even the examiner's internal search strategy notes (SRNT document code). **Verified empirically on 2026-04-09** against Apple application 18/345,850 (mid-prosecution, status "Response to Non-Final Office Action Entered and Forwarded to Examiner"), which returned 42 file wrapper documents including CTNF, 892, SRNT, applicant amendments, and claims — all accessible via the public ODP API with the standard key.

---

## Skill Layout

```
Claude-Skill-for-Patent-Examiner-Intelligence/
  SKILL.md                     # routing brain — trigger patterns, decision matrix
  CLAUDE.md                    # dev guidance
  README.md
  DESIGN.md                    # this document
  get_started.py               # self-contained setup (venv, deps, API key)
  requirements.txt             # V1: requests, python-dotenv
  .env.example
  .gitignore
  scripts/
    uspto/                     # vendored from uspto-patent-search
      __init__.py
      VENDORED.md
      uspto_client.py
      patent_search.py
      file_wrapper.py
      office_actions_search.py
      ptab_search.py           # V1 (for appeal posture)
      format_results.py
      # download_documents.py  # V2 only
    examiner_profile.py        # profile_examiner(examiner, art_unit, years=5, claims=None, cpc=None) -> dict
    context_resolver.py        # resolve_from_app(app_number) -> dict | None
    rejection_fingerprint.py   # compute_rejection_fingerprint(app_data) -> dict
    citation_fingerprint.py
    disposition_stats.py
    appeal_posture.py          # uses ptab_search
    claim_comparator.py        # find_twin_cases(claims, examiner_apps) -> list
    cache.py                   # per-examiner JSON cache, normalized key
    action_kits.py             # render_kits(profile_dict, invocation_context) -> dict[kit_name, str]
    format_profile.py          # format_as_markdown(profile_dict, kits) -> str (chat headline)
    dashboard_renderer.py      # render_dashboard(profile_dict, kits) -> str (HTML), writes to disk
  templates/
    dashboard.html.j2          # Jinja2 template for the standalone dashboard
  vendor/
    echarts.min.js             # bundled charting library (ECharts), inlined into generated HTML
  cache/                       # gitignored
  output/                      # gitignored — generated dashboard HTML files land here
  references/
    amendment_taxonomy.md      # V2: amendment classification taxonomy
    rejection_pattern_templates.md
```

---

## Insight Design

### The Four-Layer Quality Ladder

Most existing examiner analytics tools stop at Layer 1. This skill should push to Layers 3 and 4 whenever possible.

| Layer | Type | Example |
|---|---|---|
| 1 | Descriptive | "Chen issues §103 rejections 78% of the time" |
| 2 | Comparative | "vs. 62% for AU 2144 average" |
| 3 | Predictive | "Based on cases like yours, expect §103 + §112 citing Wang 2019" |
| 4 | Prescriptive | "Add a structural training-data limitation; skip the motivation-to-combine argument" |

### V1 Insight Taxonomy

**§1 — Rejection Fingerprint**
- Rejection type distribution (§101/§102/§103/§112/DP) with AU baseline
- First-action rejection type most likely for cases in user's CPC subclass
- Double-patenting rejection frequency (signals aggression level)
- Trend over time (getting stricter or looser)
- **Signature move** — the most distinctive rejection template reached for repeatedly, with verbatim example

**§2 — Citation Behavior**
- Top 15–20 most-cited references, grouped by rejection type
- Patent literature vs. NPL ratio
- **Kryptonite references** — refs appearing in rejections that never got overcome in her cases
- **Paper tigers** — refs she cites often but have never stopped an allowance

**§3 — Tells**
- **Phrases historically preceding allowance vs. final rejection** — the lexical signal that a rejection is softening or hardening
- *(Narrowed from a broader "language and rhetorical patterns" section. General signature-phrase mining was cut as a parlor trick — attorneys already know what §103 boilerplate sounds like. Only the predictive tells survived.)*

**§4 — Disposition and Timing**
- First-action allowance rate vs. AU average
- **Actions-to-allowance as a histogram, not an average**
- RCE rate, abandonment rate, appeal rate
- Median time from assignment to first OA
- Recent disposition-speed trend
- **AFCP 2.0 / post-final behavior** — does she actually entertain amendments after final, or is final really final? Correlate AFCP requests with outcomes. Drives RCE-vs-AFCP decisions.
- **Continuation treatment** — does a continuation get a fresh look or inherit the parent's rejection posture? Relevant for portfolio strategy.

**§5 — Appeal Posture** (via `ptab_search`)
- Reversal rate with sample size caveat
- Grounds of reversal (§101 vs §103 vs §112)
- Post-reversal behavior (digs in? adapts?)
- Affirmance patterns

**§6 — Your Case Specifically** (Layer 3 + 4, only when claims in conversation context)
- **Twin cases**: 4–8 apps structurally closest to user's claims, with outcomes and amendment paths
- **Predicted rejection**: based on twin-case patterns
- **Predicted references**: which go-to refs are likely to be pulled against these claims
- **Recommended response pattern**: amendment type correlating with allowance in twin cases
- **Interview recommendation**: yes/no based on twin-case interview outcomes + talking points
- **Approach to avoid**: patterns that consistently failed in twin cases
- **Implicit allowance standard**: pattern-match on the structural features of her *allowed* claims in this CPC subclass, not just what she rejects. Tells you where her bar actually sits.

**§7 — Confidence and Data Quality**
- Sample size
- Data recency (freshest OA in the dataset)
- Per-insight confidence tier (high/medium/low)
- **Red flags**: new examiner, thin sample, retirement window, AU change, recent behavioral shift
- **SPE shadow** — if the examiner is junior (no primary examiner signature, or shared signature with supervisor), flag that the rejection style may reflect SPE review pressure as much as the examiner herself
- **Current workload / queue depth** — inferred from recent action volume; affects response timing and interview availability

### V2 Insights (Adds PDF Mining)

- **§8 — Interview patterns** — concessions history, engagement topics, signaling language from interview summaries
- **§9 — Winning play library** — verbatim amendment language from successful responses, classified by rejection type
- **§10 — Losing play library** — amendment patterns that consistently failed

### Sample Output Shape (Hypothetical Data)

*Note: this sample predates the Action Kits design (see "Action Kits Layer" section below). In the current architecture, the "Your Case Specifically" content would render as a **Response Kit** (or **Interview Kit**, depending on invocation context). The Short Version stays as-is.*

```markdown
## Sarah Chen (Primary Examiner, AU 2144)
*Based on 67 cases 2020–2025 · 41 disposed · Data through March 2026*

### The Short Version

Chen is a below-average-allowance examiner in her art unit (38% first-action
allowance vs. 51% AU 2144 average). She specializes in §103 with a highly
consistent rejection template. She's reversible at PTAB (2 of 5 recent appeals
reversed) but tends to dig in after amendments rather than give ground.
**Interviews are high-value with her** — post-interview allowance rate 67%,
well above her paper-only rate. For ML/training-pipeline cases like yours,
expect §103 citing Wang 2019 (her most-reached-for reference in this CPC
subclass, appearing in 34% of her §103 rejections here).

**What works:** Adding a structural constraint on training-data representation
(17 of 23 allowed ML cases followed this pattern).
**What doesn't:** Challenging motivation-to-combine without a substantive
claim amendment (0 of 9 argument-only responses succeeded).

### Your Case Specifically

Your independent claim is structurally closest to these four of Chen's cases:

| App          | Outcome    | Winning Amendment                                  |
|--------------|------------|----------------------------------------------------|
| 16/444,123   | Allowed    | Added "wherein the training dataset comprises..."  |
| 17/222,456   | Allowed    | Moved training step into a system-claim structure  |
| 16/889,001   | Abandoned  | (argument-only response, final rejection)          |
| 17/556,332   | Allowed    | Added "substantially" qualifier to the output step |

**Predicted first-action:** §103 combining Wang 2019 + Zhang 2020, with a
possible secondary §112 on "substantially" in your independent claim.

**Recommended approach:** Draft a response adding a training-data structural
limitation matching the pattern in 16/444,123. Skip any motivation-to-combine
argument. Schedule an interview — Chen is high-ROI for interviews and two of
your twin cases were resolved in interview.

### [Drill-downs: Rejection Fingerprint, Citations, Tells, Disposition, Appeal, Confidence]
```

**Key bet:** the **Short Version** at the top is the money. Three paragraphs, Layer 4 prescriptive, key decisions bolded. Drill-downs available for attorneys who want them, but 80% of sessions should be able to act on the top section alone.

---

## Resolved Decisions (2026-04-09)

All six original open questions were resolved in conversation:

1. **Default `years` = 5.** Enough sample for statistical weight, recent enough that behavior is current. Callers can override via `profile_examiner(..., years=N)`.

2. **PTAB appeal posture included in V1.** `search_appeal_decisions` supports examiner filter directly — one extra API call per profile run, essentially free. Small-sample caveats rendered inline rather than suppressing the section.

3. **Prescriptive Short Version at top of output.** The skill leads with a three-paragraph fact-grounded summary and defers drill-downs. Raw-stats-first was rejected as building the thing that already exists.

4. **Insights added to the V1 taxonomy:**
   - **AFCP 2.0 / post-final behavior** → §4
   - **Continuation treatment** → §4
   - **Implicit allowance standard** (pattern-match on her allowed claims) → §6
   - **SPE shadow detection** (junior-examiner flag) → §7
   - **Current workload / queue depth** → §7

5. **Insights cut from the V1 taxonomy:**
   - Age distribution of cited refs (§2) — noise unless extreme
   - Foreign vs. US refs ratio (§2) — interesting, rarely actionable
   - General signature-phrase mining (§3) — parlor trick; §3 narrowed to *tells* only (phrases preceding allowance vs. final)

6. **Voice: prescriptive WITH descriptive receipts.** Every recommendation carries its supporting number adjacent, so the attorney can override the call if they disagree with the underlying data. Not "schedule an interview" alone. Not "post-interview allowance rate is 67%" alone. Both: "**Schedule an interview** — her post-interview allowance rate is 67% vs. 43% paper-only."

7. **Action Kits architectural layer confirmed.** Tactical Layer 4 content lives in distinct Action Kits that render between the Short Version and the §1–§7 drill-downs, tuned to the moment of invocation. SKILL.md routing decides which kit(s) to surface based on what the attorney said when invoking.

8. **All four Action Kits ship in V1.** Interview, Response, Strategic, and Expectations all render conditionally based on invocation context. The profile body is computed once and reused regardless of which kits surface.

---

## Action Kits Layer

Layer 4 (prescriptive) content lives in a distinct architectural layer called **Action Kits** — tactical playbooks tuned to the moment the attorney invoked the skill. The profile body (§1–§7) is descriptive. The Short Version is the three-paragraph synthesis. Action Kits sit between them and deliver the "here's what to do in the room" content.

### Output shape

The same logical structure renders in both output artifacts (chat Markdown headline and HTML dashboard), with different fidelity:

1. **Short Version** — prescriptive three-paragraph summary with key decisions bolded, grounded in the data surfaced in the drill-downs and dashboard panels below. Identical in chat and dashboard.
2. **Action Kit(s)** — rendered conditionally based on invocation context (one or more). In chat: a compact text rendering of the active kit's calls. In dashboard: rich Action Kit cards with Why buttons and full reasoning-trace surfacing (see Dashboard Design section, Row 3).
3. **Profile body drill-downs** — §1–§7, for attorneys who want to verify. In chat: not rendered (link to dashboard instead). In dashboard: interactive panels in Rows 2 and 4 with click-to-cross-filter behavior.

### Proposed kits

**Interview Kit** — rendered when an interview is on the table
- **Lead with:** the weakness in her rejection template (e.g., "her Wang+Zhang §103 has been reversed twice at PTAB on motivation-to-combine — open there")
- **Likely concessions:** what twin-case interviews actually yielded
- **Don't raise:** grounds she digs in on (e.g., "§112 interview discussions go to RCE 78% of the time — save §112 for the written response")
- **Specific asks to make:** concrete proposals phrased as questions for the examiner
- **Her interview style:** post-interview allowance delta, typical grant rate, whether interviews are theater or substance

**Response Kit** — rendered when drafting a response
- Opening amendment move, fallback amendments, arguments to deploy, arguments to skip

**Strategic Kit** — rendered when appeal/RCE/continuation is the question
- Ground-specific PTAB reversal rate, post-RCE behavior, whether a continuation gets a fresh look

**Expectations Kit** — rendered on first encounter (no OA yet)
- Likely first action, brace-for guidance, whether to pre-plan an interview

SKILL.md handles routing — it decides which kit(s) to render based on what the attorney said when invoking the skill. The profile body is computed once and reused regardless of which kits render.

### What V1 can do for the Interview Kit without PDF mining

The original V1/V2 split put interview content entirely in V2 because it assumed PDF mining was required. That's wrong. V1 can deliver most of the interview behavioral analysis via the file wrapper alone:

- **Detect interview events** from file wrapper document codes (interview summary entries are tagged)
- **Correlate pre/post-interview amendment state** by diffing claims across responses
- **Measure interview lift** (allowance rate of cases with vs. without interviews)
- **Find the amendment patterns** that appeared after an interview and before an allowance in twin cases

V2 still owns the *verbatim language* layer — what was actually said in the interview summary, exact phrasings of successful amendments. V1 tells you *what* worked; V2 tells you *the exact words*.

## Dashboard Design

The dashboard is the primary deliverable for serious drafting work. The Markdown chat headline is the fast-check summary; the dashboard is where the attorney spends 20 minutes when actually drafting a response or preparing for an interview. Both outputs come from the same Python data layer — the dashboard is not a separate code path, it's a different render of the same `profile_dict`.

### Key properties

- **Self-contained single HTML file.** All data (inlined as JSON), the charting library (ECharts, ~1MB minified), CSS, and templates are inlined into one file. No CDN, no server, no Internet required after generation. Opens in any browser, works offline forever, lives in the matter folder, can be emailed or archived.
- **Reasoning trace surfaced everywhere.** If the attorney can't see how the AI arrived at a recommendation, they won't trust it — and a recommendation an attorney won't trust is worse than no recommendation at all. So every prescription has a "Why" button. Every chart has a "What's in this" button. Every receipt is clickable through to the underlying cases. The dashboard *is* the receipts layer that makes the Vision's "decision-grade information based on verifiable data" framing real.
- **Modern analytics product aesthetic.** Think Linear / Stripe / Notion — contemporary, confident, visually impressive without being gaudy. Bold typography (clean sans-serif paired with a display face for hero metrics), generous white space, semantic color use (green/amber/red for outcome signals, a strong primary accent for key callouts), card-based layouts with subtle elevation, large hero numbers that dominate the top of each panel. Looks high-end when screen-shared to a client. Not a restrained consulting PDF; not a Bloomberg terminal. A product that feels alive. No theming engine, no color picker, no firm branding — one polished default look.
- **Radical compression.** One bottom-line answer per panel with one click to the supporting evidence. The discipline is choosing what NOT to show.

### Layout

**Header strip**
- Examiner name, AU, signature status, sample size, data freshness
- **Confidence indicator** — traffic light (green/yellow/red) on data quality, prominent so it's never missed
- **One-line top-level recommendation** in a callout: e.g., *"Schedule an interview, lead with the §103 weakness"*

**Row 1 — Your case (the part that matters)**
- **Twin Cases gallery** — 4–8 cards, each with the structurally-closest case, outcome chip (allowed/abandoned/RCE), the winning amendment, click-to-expand into the full prosecution history. This is the heart of the dashboard.
- **Predicted Path** — small Sankey of likely next moves (predicted §103 + reference, then what amendments worked in the twin cases). Layer 3 made visual.

**Row 2 — Examiner posture**
- **Rejection Fingerprint** — stacked bar with AU baseline overlay, trend sparkline beneath. Click a bar to cross-filter the rest of the dashboard to that rejection type.
- **Citation Beeswarm** — top 20 references as dots, sized by frequency, colored by **kryptonite / paper tiger / neutral**. Click a dot to see every rejection it appeared in.
- **Disposition Sankey** — filed → 1st OA → response → ... → allowed/abandoned/RCE/appeal, with counts on each branch. The single best visualization for "what actually happens in her cases."

**Row 3 — Tactical (the Action Kits)**
- **Action Kit panel** — the relevant kit (Interview/Response/Strategic/Expectations) rendered as cards. Each card has three things: the call, the receipt, a **"Why"** button that expands into the reasoning trace.
- **Tells panel** — phrases that preceded allowance vs. final, each clickable through to the OA where it appeared.

**Row 4 — Confidence and footnotes**
- Sample size, recency, per-insight confidence tiers
- **Red flags** made unmissable, not buried — new examiner, SPE shadow, thin sample, behavioral shift, retirement window

### Reasoning trace surfacing (cross-cutting)

- **Every prescription has a "Why" button** — expands into: the data points that fed it, the twin cases that supported it, the threshold logic that triggered it, **and what would change the recommendation**
- **Every chart has a "What's in this" button** — exposes the underlying app list, filters, API calls
- **Every receipt is clickable** — "67% post-interview allowance" → click → list of the post-interview cases that produced that number

### V1 features locked in
- The four rows above
- Reasoning trace surfacing throughout (Why buttons, What's in this buttons, clickable receipts)
- Modern analytics product aesthetic baked in: bold typography, semantic color, card-based layout with subtle elevation, large hero metrics (no picker, no theming engine)
- Print-to-PDF via browser print mode (free with HTML)

### V1 features deferred (possibly later)
- **Compare mode** — load a second examiner side-by-side
- **Time travel slider** — examiner behavior shift year by year
- **What-if for amendments** — paste a draft amendment, get a twin-case projection
- **Annotation layer** — persistent attorney notes
- **Export buttons** — copy panel as PNG, copy citations as Word table
- **Bookmark / share state** — URL fragment for shareable filtered views
- **Dark mode** — not in V1; the classic light palette is the deliverable

### What's not on the dashboard, on purpose
- **Theming engine, color picker, custom color schemes** — the dashboard ships with one polished, impressive-by-default look. No customization surface.
- **Drill-into-everything by default** — drill-downs are for the curious 20%, not the default reading order. **The exception is provenance**: "Why" buttons should be one click away from every assertion, because if the attorney can't see how the AI arrived at a recommendation, they won't trust it.
- **Firm logo / branding upload** — not in V1. Generic is fine; the deliverable carries authority through visual restraint and reasoning rigor, not branding.
- **Live data refresh** — by design, the dashboard is a snapshot from the cached profile, not a window onto live data.

## V1 / V2 Scope

### V1 — API-only examiner profile + Action Kits + Dashboard
- Context resolution (dual-path: app number auto-pull, manual fallback via Claude conversation)
- Rejection fingerprint
- Citation fingerprint (with kryptonite/paper tiger classification)
- Tells extraction — data layer returns raw OA text; Claude extracts the tells (phrases preceding allowance vs. final) in-conversation using SKILL.md prompt guidance. Not a Python step.
- Disposition stats (incl. AFCP/post-final behavior and continuation treatment)
- Appeal posture (via PTAB)
- Twin case matching + implicit allowance standard (when claims are in conversation context)
- **Interview behavioral analysis** via file wrapper document codes (no PDFs) — interview event detection, pre/post amendment diffing, interview lift
- **Reasoning trace** captured throughout the data layer — every metric and recommendation is wrapped in `{value, source_apps, source_calls, threshold, what_would_change_it}` so the dashboard's "Why" affordances have real provenance to surface
- **Action Kits** — all four (Interview, Response, Strategic, Expectations) rendered conditionally based on invocation context
- **Standalone interactive HTML dashboard** — self-contained single file with embedded charting library (ECharts), inlined data, modern analytics product aesthetic (Linear/Stripe/Notion energy), reasoning-trace "Why" buttons throughout. Opens in any browser, works offline, can be emailed.
- Markdown chat headline (Short Version + dashboard file path) + standalone HTML dashboard, both from the same data layer
- Per-examiner caching
- SKILL.md routing brain (selects which Action Kit(s) to render, generates the dashboard, prints the file path in the chat headline)

### V2 — Verbatim language layer
- Adds PDF extraction layer (`pypdf` or `pdfminer.six`)
- Downloads interview summaries via vendored `download_documents.py`, extracts verbatim phrasing
- Downloads applicant responses preceding allowances, extracts exact amendment language
- Classifies amendment language into a taxonomy (winning/losing play libraries)
- New output sections §8 (verbatim interview language), §9 (winning play library), §10 (losing play library)
- Enriches the Action Kits from V1 — same kits, now with exact phrasings attached ("say it like this")

---

## Context from the Broader Brainstorm

This skill emerged from a conversation exploring genuinely novel AI tools for patent practice. The original framing was **"The Dreaming Portfolio"** — a system where patent applications are live agents that run nightly dream cycles and report to the attorney each morning with strategic notes in their own voices.

That concept was progressively refined through several real objections:

1. **Nightly prior art surveillance creates Rule 56 / IDS compliance nightmares.** If the AI "sees" material art, the attorney has a duty to disclose.
2. **Clients won't pay for non-stop IDS filings.** Even if each filing is cheap to produce, the aggregate doesn't fit any fee structure.
3. **There's no good reason to search prior art in response to examiner assignment.** The examiner does their own search; pre-empting creates Rule 56 exposure with no client benefit.
4. **The valuable piece was always the examiner preparation, not the prior art surveillance.** On-demand beats nightly, and the examiner's own public record is enough for the insights that matter.

The Dreaming Portfolio concept isn't dead — Patent Examiner Intelligence is one discrete tool peeled off from it. The **Continuation strategy optimizer** is the other piece worth revisiting later as its own skill.

The other Dreaming Portfolio ideas (case law monitoring, amendment pathfinding, portfolio-internal dynamics, deadline watcher) were cut from this skill's orbit because they're not examiner-focused. **This tool's job is to give the attorney decision-grade information based on verifiable data about an examiner's examination history — nothing else.** Anything that doesn't draw from that specific data source belongs in a different skill.

---

## Paths to Related Resources

- **Vendored source:** `/Users/leonard/Projects/USPTO Claude Skill/uspto-patent-search/`
- **Google Patents skill** (confirmed not needed for this project — its own SKILL.md excludes "office action rejections or examiner citations" from scope): `/Users/leonard/Projects/Google Patents Claude Skill/`

---

## What's Next When You Pick This Up

1. **Review the Resolved Decisions section.** All design questions are answered and reflected in the §1–§7 taxonomy, Action Kits layer, and V1 scope above. Confirm nothing drifted or stale.

2. **Green-light V1 scaffold.** Initial implementation tasks once green-lit:
   - Create skill scaffold (directories, `.env.example`, `requirements.txt`, `get_started.py`, `.gitignore`)
   - Copy vendored files from `/Users/leonard/Projects/USPTO Claude Skill/uspto-patent-search/scripts/` into `scripts/uspto/` with header comments and a `VENDORED.md`
   - **Establish the reasoning trace pattern as the first plumbing task** — define the provenance dict shape (`{value, source_apps, source_calls, threshold, what_would_change_it}`) and require every component below to populate it during computation. This is the architectural decision that has to be in place before any analytical code is written.
   - Implement `context_resolver.py` (app number → examiner + art unit + metadata, with 404 handling)
   - Implement `examiner_profile.py` orchestrator (search_by_examiner with art unit + date filter → paginate → iterate per-app)
   - Implement `rejection_fingerprint.py` and `disposition_stats.py` (pure Python on API returns; `disposition_stats.py` also handles interview event detection via file wrapper document codes, AFCP/post-final behavior analysis, and continuation treatment)
   - Implement `citation_fingerprint.py` (with kryptonite/paper tiger classification)
   - Implement `appeal_posture.py` (single `ptab_search` call)
   - Implement `claim_comparator.py` (twin-case matching + implicit allowance standard when claims provided)
   - Implement `cache.py` (per-examiner JSON cache with normalized keys)
   - Implement `action_kits.py` (renders all four V1 Action Kits — Interview, Response, Strategic, Expectations — from profile dict + invocation context)
   - Implement `format_profile.py` (Markdown chat headline: Short Version + the active Action Kit's headline calls + the dashboard file path)
   - Bundle ECharts minified JS into `vendor/echarts.min.js` and create `templates/dashboard.html.j2` with the layout from the Dashboard Design section
   - Implement `dashboard_renderer.py` (loads the template, inlines the data + JS + CSS in the modern analytics product aesthetic, writes the standalone HTML to `output/`, returns the file path)
   - Write `SKILL.md` with routing patterns and decision matrix for Claude (chooses Action Kits, generates dashboard, prints file path in chat headline)
   - Test end-to-end against a known examiner with a known application number — verify the dashboard opens cleanly in a fresh browser with no Internet connection
