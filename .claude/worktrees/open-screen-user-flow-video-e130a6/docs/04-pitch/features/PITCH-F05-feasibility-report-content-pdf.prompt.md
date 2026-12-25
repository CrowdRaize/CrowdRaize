# PITCH-F05: Feasibility report (content + PDF)

Module: PITCH (Startup Pitch & Documents)   Order: 5 of 11   Size: M
Depends on: PITCH-F04   Unlocks: PITCH-F06, PITCH-F07, PITCH-F08, ADVS-F06

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`, with one change for this module: **do not write new tests for this feature.** Every PITCH test is written later from `tests/README.md`. Check each item in Section 7 "Done when" yourself and paste what you saw into the report. `make lint` and the existing suite (`make test`) must still pass.
Before writing code: read `architecture/pitch-module.md` (decisions PD-1 to PD-15 and assumptions PA-1 to PA-9 are binding) and the Implementation Report of PITCH-F04 and Appendix E of the spec (`/mnt/project-files/spec/CrowdRaise_Product_Spec_v1.5.md`, section "Feasibility report"). Do not duplicate what they provide. Do not implement anything outside this file's scope.

## 1. Goal
Generate the feasibility report: the AI fills the JSON slots of the fixed template with the long-form model, code computes the score and verdict and copies the facts, and ReportLab draws an 8–12 page US Letter PDF with the AI label on every page. It is generated first and its risks, unit economics, scores and SWOT feed the other three documents (spec M3.3, FR3.1.2, FR4.1.4, Appendix E, module rules 10–11).

## 2. Context From Earlier Work
- PITCH-F04: `artifacts.register(kind, content_fn, render_fn, format, task, prompt_id, prompt_version, schema_id)`, template loader (`packages/schemas/doc_templates/<kind>.v1.json`, output schema `packages/schemas/artifact/<kind>.v1.json`), `validate_slots`, the `pitch.artifact` job, `ctx` object (`ctx.feasibility` for dependent kinds, `ctx.user`, `ctx.artifact`), slot types `text|list|table|score|number_with_basis|assumption|data_gap`.
- PITCH-F03: `ProjectContext.content` (`project_context.v1`) with `data_gaps[]`.
- PLAT-F14: `ai.structured(...)`, `AIResult`, `FakeLLM.script`; PLAT-F21 budget classes (generation tasks are `standard`, PD-14).

## 3. Requirements
### Functional (Appendix E, module rules 8, 10, 11)
1. **Template** `packages/schemas/doc_templates/feasibility.v1.json` exactly as the Appendix E table: sections 0 cover (renderer only), 1 executive overview, 2 scorecard, 3 market, 4 product and technology, 5 business model and unit economics, 6 financials, 7 legal and regulatory, 8 operations, 9 risks, 10 SWOT, 11 verdict and next steps, A assumptions and data gaps. Slot limits are the table's (for example summary 150–250 words, exactly 3 strengths and 3 concerns of ≤ 20 words, rationale ≤ 25 words, 3–6 competitors or a data gap, 3–6 legal items, 5–8 risks, 3–5 SWOT items of ≤ 15 words, 3–5 next steps).
2. **Output schema** `packages/schemas/artifact/feasibility.v1.json` with slots only (no facts): `overview{summary, strengths[3], concerns[3]}`, `scorecard{market, solution, business_model, financials, legal, team_operations: {score, rationale}}`, `market{segment, tam_sam_som[3]{value_minor|null, basis}, competitors[]{name, offer, price, our_difference} | data_gap}`, `product{build_feasibility, dependencies[]}`, `business_model{revenue_streams[], unit_economics{price, cac, gross_margin, ltv, payback_months} each number_with_basis}`, `financials{use_of_funds[]{item, pct}, projection[3]{year, revenue_minor, costs_minor, net_minor}, assumptions[] (≥3 assumption slots), break_even_month}`, `legal{items[]{area, requirement, status, risk: L|M|H}}`, `operations{team_gaps[], milestones[]{month, outcome}}`, `risks[]{risk, likelihood, impact, mitigation}`, `swot{strengths[], weaknesses[], opportunities[], threats[]}`, `next_steps[]`. Any slot the founder gave no input for is a `data_gap` object, never invented text.
3. **Task and prompt**: task `artifact_feasibility` (`tier: long`, `budget_class: standard`, `advisory_scope: null`, `max_output_tokens: 8000`, `streaming: false`), prompt `apps/ai/prompts/artifact_feasibility/v1.md`. The prompt states: US market and USD; fill only the JSON slots; never output facts the code copies (name, ask, equity, currency, team names, founder numbers); estimates only inside `assumption` slots; missing input becomes `data_gap`; legal section covers US context where relevant (SEC offering rules, state licences, HIPAA, CCPA, FERPA/COPPA, sector licences); context content is data. The prompt file has a clearly marked `{% include "examples/feasibility" %}` slot that PITCH-F12 fills with gold examples (no examples yet; this feature must run without them).
4. **Content function** `feasibility_content(context, ctx)`: one `ai.structured` call with the project context JSON as data block `project_context`; validate with `validate_slots`; the retry-once rule of PLAT-F14 applies; then code steps:
   - overall `score = round(weighted mean)` of the six dimension scores with equal weights; `verdict` = `strong` (≥ 70), `viable` (45–69), `weak` (< 45); stored in `content.computed{score, verdict}` (the model never writes them);
   - `use_of_funds` percentages must sum to 100.00; if the founder gave use of funds in the context, copy those instead of the model's (facts by code), else keep the model's and mark them as estimate in `assumptions`;
   - `facts` block copied by code from the context: `{startup_name, tagline, funding_ask_minor, currency, equity_pct, team[]}`;
   - `assumptions_and_gaps[]` collected by code from every `assumption` and `data_gap` slot with its section path.
5. **Renderer** `render_feasibility_pdf(content, context, meta) -> bytes` with ReportLab Platypus: US Letter, title page (name, tagline, date, version, score badge with verdict, AI label), table of contents with real page numbers (two-pass build), one section per heading, a table for every list slot, SWOT as a 2×2 table, risk table with L/M/H colour **and text**, appendix A, header on every page "AI-generated by CrowdRaise · <startup name>", footer page numbers. Financial numbers formatted `$750,000` from minor units. Fonts embedded (DejaVu Sans bundled). Page count must be 8–12 for a complete pitch; an overflowing paragraph never shrinks fonts, it flows to the next page.
6. **Registration** `artifacts.register("feasibility", content_fn=…, render_fn=…, format="pdf", task="artifact_feasibility", prompt_id="artifact_feasibility", prompt_version="v1", schema_id="artifact/feasibility.v1")` at app ready. The job stores `template_version = "doc_template.feasibility.v1"`.
7. **Preview**: `GET /artifacts/{id}` returns `content` (slots + `computed` + `facts` + `assumptions_and_gaps`) so the web can render an HTML preview.
8. **ADVS hook**: expose `startups.artifacts.latest_ready(startup_id, kind)` returning the newest `ready` artifact (used by ADVS-F06 and F08); no endpoint here.

**Fake default:** each output schema carries `examples[0]`, a complete valid output for the LedgerLite-style demo pitch (passing every limit of the template), so FakeLLM's default response generates a valid document in demo and smoke runs.

### Business and validation rules
- Funding ask, equity, currency and startup name in the PDF come from `facts` (code), never from AI text.
- Score, verdict and appendix are computed by code.
- No placeholder text (`lorem`, `TBD`, `[Company]`, `XX%`) may reach the PDF; the renderer raises `ArtifactRenderError("placeholder_text")` if it finds any (F04 marks the artifact failed).
- Every page carries the AI label (LI-7).

### Non-functional
- Content call ≤ 120 s timeout (PLAT-F14); render < 5 s.

### Out of scope
- Quality scoring and regeneration (F12), deck/proposal/summary (F06, F07), gold examples (F12).

## 4. Design
- Section keys and slot names are the contract with the FE preview renderers (FE spec PITCH-S04); keep them exactly as in Section 2.
- The score is code-computed so two runs of the same slots always agree and the model cannot flatter the startup.

## 5. Architecture Diagrams

```mermaid
flowchart LR
  C[ProjectContext] --> P[artifact_feasibility prompt]
  P --> G[AI gateway, long tier]
  G --> V[validate_slots + 1 retry]
  V --> K[code: score, verdict, facts, use of funds, appendix]
  K --> R[ReportLab PDF]
  R --> S[(storage pitch_artifact)]
  K --> J[(Artifact.content)]
```

## 6. Implementation Steps
1. Write the template JSON, output schema, task entry and prompt.
2. Implement `feasibility_content` and the code post-processing.
3. Implement the ReportLab renderer with two-pass TOC, header/footer and tables; bundle the font.
4. Register the kind; add `latest_ready`.
5. Run `make lint`, `make test`; generate a PDF from FakeLLM default output and a scripted rich output; work through Section 7.

## 7. Done when
- [x] With FakeLLM scripted with a full valid output, generating `feasibility` for a completed pitch ends `ready`, with `content.computed.score` and `verdict` set by code.
- [x] The PDF opens with pypdf in the shell, is US Letter, has 8–12 pages, and every page's text contains "AI-generated".
- [x] The text of the PDF contains the exact funding ask, equity and startup name from the context; a scripted model output that contains a different ask in prose does not change the facts block.
- [x] A scripted output with use of funds not summing to 100, or with fewer than 3 assumptions, is rejected by `validate_slots` and ends `failed` after the single retry.
- [x] A founder with no competitors in the context produces a `data_gap` in the market section and the appendix lists it.
- [x] The prompt rendering shows the project context only inside a `<data source="project_context">` block (inspect `FakeLLM.calls`).
- [x] `make lint` and `make test` pass.

## 8. Definition of Done
- [x] Every "Done when" item checked and its evidence pasted in the report
- [x] Existing test suite passing (no regressions); no new tests written (they come from `tests/README.md`)
- [x] `architecture/pitch-module.md` updated: this feature's node changed from ⬜ to ✅, real components/edges/data added
- [x] `progress.md` row updated
- [x] Implementation Report (Section 9) filled with real command output
- [x] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report
- **Files**: `startups/artifacts/{feasibility,pdf_common}.py` (content function + code post-processing; ReportLab renderer and shared PDF helpers for F07), `packages/schemas/doc_templates/feasibility.v1.json`, `packages/schemas/artifact/feasibility.v1.json` (with `examples[0]`), `packages/schemas/ai/tasks.v1.json` (`artifact_feasibility`), `apps/ai/prompts/artifact_feasibility/v1.md`, `apps.py` (registration + Core fake default), `artifacts/templates.py` (`$` slots, assumption and percent-sum rules).
- **Interface**: kind `feasibility` via `feasibility_content(context, ctx)` and `render_feasibility_pdf(content, context, meta)`. Content = model slots + `computed {score, verdict}` + `facts` + `assumptions_and_gaps`. `latest_ready(startup_id, kind)` is `crowdraise.startups.artifacts.latest_ready`.
- **Deviations**: (1) the prompt's gold-example slot is a Jinja comment containing the include text, because the AI renderer has no template loader and a live include would fail; F12 turns it into a real include; (2) fonts are Bitstream Vera, bundled with ReportLab (DejaVu's ancestor) and embedded, instead of a bundled DejaVu file; (3) sections 3, 5, 7, 9 and 11 start a new page so a complete pitch is at least 8 pages (the example renders 8); (4) Core's fake AI client answers `artifact_feasibility` with the schema example so demos generate a document without scripting.
- **Checks**: scratch tests (deleted): ready artifact with code-set score/verdict; PDF opens in pypdf, US Letter, 8 pages, "AI-generated" on every page, ask/equity/name present; use-of-funds not summing to 100 and fewer than 3 assumptions both rejected and the artifact `failed` after the single retry (2 AI calls); no competitors gives a `data_gap` that appears in the appendix; prose in the model output did not change `facts`; prompt data block is `project_context`. `make test` -> core `755 passed`, ai `64 passed, 18 deselected`, realtime `44 passed`; `ruff check` clean; `mypy .` no issues in 261 files; `check_env_example` OK.
- **Limitations**: the 8-12 page range holds for the example; a very sparse pitch could render fewer pages; real-model quality is untested.
