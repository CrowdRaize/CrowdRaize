# PITCH-F07: Proposal and executive summary (PDF)

Module: PITCH (Startup Pitch & Documents)   Order: 7 of 11   Size: M
Depends on: PITCH-F04, PITCH-F05   Unlocks: PITCH-F08, PITCH-F12

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`, with one change for this module: **do not write new tests for this feature.** Every PITCH test is written later from `tests/README.md`. Check each item in Section 7 "Done when" yourself and paste what you saw into the report. `make lint` and the existing suite (`make test`) must still pass.
Before writing code: read `architecture/pitch-module.md` (decisions PD-1 to PD-15 and assumptions PA-1 to PA-9 are binding) and the Implementation Reports of PITCH-F04, PITCH-F05 and PITCH-F06 and Appendix E ("Detailed proposal", "Executive summary"). Do not duplicate what they provide. Do not implement anything outside this file's scope.

## 1. Goal
Generate the two remaining documents: a 6–10 page detailed proposal whose implementation plan lists 4–8 milestones that can later become capital-release milestones in a contract, and an executive summary that fits exactly one page (hard limit two). Both reuse the feasibility numbers and the code-copied facts (spec M3.3, FR3.1.2, Appendix E, module rules 10–11).

## 2. Context From Earlier Work
- PITCH-F04: `artifacts.register(kind, content_fn, render_fn, format, task, prompt_id, prompt_version, schema_id)`, template loader (`packages/schemas/doc_templates/<kind>.v1.json`, output schema `packages/schemas/artifact/<kind>.v1.json`), `validate_slots`, the `pitch.artifact` job, `ctx` object (`ctx.feasibility` for dependent kinds, `ctx.user`, `ctx.artifact`), slot types `text|list|table|score|number_with_basis|assumption|data_gap`.
- PITCH-F03: `ProjectContext.content` (`project_context.v1`) with `data_gaps[]`.
- PLAT-F14: `ai.structured(...)`, `AIResult`, `FakeLLM.script`; PLAT-F21 budget classes (generation tasks are `standard`, PD-14).
- PITCH-F05: `ctx.feasibility`. PITCH-F06: the shared ReportLab helpers you can reuse if F05 factored them (fonts, header/footer, AI label); if not, factor them into `startups/artifacts/pdf_common.py` now without changing F05 behaviour.

## 3. Requirements
### Functional
1. **Proposal template** `doc_template.proposal.v1` (US Letter PDF, 6–10 pages): 0 cover and contents (renderer), 1 purpose of this raise (100–150 words), 2 problem and opportunity (200–300), 3 solution and product (200–300, PoC link by code when `live_demo_url`), 4 market and customers (150–250 + market table copied from feasibility), 5 business model and go-to-market (200–300), 6 implementation plan (table of 4–8 milestones `{month, deliverable, share_of_funds_pct}`; shares sum to 100.00 and each milestone is written as a verifiable outcome so it can become a release milestone), 7 team and governance (team table by code + 80–150 words), 8 financial plan and the offer (ask, equity, use of funds and projection copied from feasibility + 100–200 words), 9 risks and mitigations (top 5 risks from feasibility, reworded for investors: the model rewrites `risk` and `mitigation` text per risk id, likelihood and impact stay as in feasibility), 10 next steps (3–5 bullets).
2. **Summary template** `doc_template.summary.v1` (US Letter PDF, exactly 1 page, ≤ 450 words total, two-column grid, 9 blocks): header (name, tagline, industry, stage, state from `profile.state` or data gap; renderer), problem (≤ 50 words), solution (≤ 50), market (3 figures copied from feasibility + text ≤ 30), business model (≤ 40), traction (3 bullets or data gap), team (≤ 3 people, one line of ≤ 15 words each), the ask (renderer: amount, equity, top 3 uses of funds), score (renderer: feasibility score and verdict badge).
3. **Output schemas** `artifact/proposal.v1.json`, `artifact/summary.v1.json` (slots only). Tasks `artifact_proposal` (`tier: long`, `standard`, `max_output_tokens: 6000`) and `artifact_summary` (`tier: chat`, `standard`, `max_output_tokens: 1500`); prompts `artifact_proposal/v1.md`, `artifact_summary/v1.md` with the F05 rules and `{% include "examples/<kind>" %}` slots.
4. **Content functions**: each makes one structured call with the project context and the feasibility content as data blocks, validates slots, then code assembles `facts`, copies shared numbers and risks from feasibility, and computes `assumptions_and_gaps`. Proposal risks: the model must return exactly the five ids it was given; extra or missing ids fail validation.
5. **Summary fit rule**: the renderer measures every text box before drawing. Any overflow raises `ArtifactRenderError("text_overflow")`; after drawing, the page count is read back; 2 pages → `ArtifactRenderError("summary_too_long")` is **not** raised (hard limit is 2) but `content.render_info.pages = 2` is stored and F12's code check will count it as a failure; > 2 pages → render error. A normal run must be exactly 1 page.
6. **Renderers** `render_proposal_pdf`, `render_summary_pdf` with ReportLab, same header "AI-generated by CrowdRaise · <name>" on every page, page numbers, tables for lists; proposal has title page and contents.
7. **Registration** of kinds `proposal` and `summary` (both `format="pdf"`), `schema_id` as above.

**Fake default:** each output schema carries `examples[0]`, a complete valid output for the LedgerLite-style demo pitch (passing every limit of the template), so FakeLLM's default response generates a valid document in demo and smoke runs.

### Business and validation rules
- Facts (name, ask, equity, currency, team names, founder numbers) are copied by code; shared numbers and risks equal feasibility.
- Implementation plan milestones: 4–8, shares sum to 100.00, months strictly increasing.
- AI label on every page; no placeholder text.

### Non-functional
- Each render < 3 s.

### Out of scope
- Quality scoring and one-page enforcement by regeneration (F12), publishing (F08).

## 4. Design
- One feature for both because they share inputs, helpers and the "reuse feasibility" rule.
- The summary's measured-box approach makes "exactly one page" a property of the slots, not of luck.

## 5. Architecture Diagrams

```mermaid
flowchart LR
  F[ctx.feasibility] --> A[proposal content + code assembly]
  F --> B[summary content + code assembly]
  C[ProjectContext] --> A
  C --> B
  A --> PA[ReportLab proposal PDF 6-10 pages]
  B --> PB[ReportLab summary PDF 1 page]
```

## 6. Implementation Steps
1. Templates, schemas, task entries, prompts.
2. Factor shared ReportLab helpers if needed (no behaviour change for F05).
3. Implement both content functions and the code assembly.
4. Implement both renderers with box measuring and page-count readback.
5. Register both kinds; run `make lint`, `make test`, then Section 7.

## 7. Done when
- [x] Generating `proposal` and `summary` with scripted FakeLLM outputs ends both `ready`; both PDFs open in pypdf.
- [x] The proposal PDF has 6–10 pages, 4–8 milestones whose shares sum to 100.00, and its risk table has the same five risks (ids, likelihood, impact) as the feasibility content.
- [x] The summary PDF has exactly 1 page (check `len(reader.pages) == 1`) and fewer than 450 words of text.
- [x] Funding ask, equity and startup name in both PDFs equal the context exactly.
- [x] A scripted summary slot of 70 words in the problem block is rejected by `validate_slots`; a slot that fits the word limit but overflows its box makes the render fail with `text_overflow`.
- [x] A proposal output that omits one of the five risk ids is rejected.
- [x] Both documents' headers contain "AI-generated" on every page.
- [x] `make lint` and `make test` pass.

## 8. Definition of Done
- [x] Every "Done when" item checked and its evidence pasted in the report
- [x] Existing test suite passing (no regressions); no new tests written (they come from `tests/README.md`)
- [x] `architecture/pitch-module.md` updated: this feature's node changed from ⬜ to ✅, real components/edges/data added
- [x] `progress.md` row updated
- [x] Implementation Report (Section 9) filled with real command output
- [x] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report
- **Files**: `startups/artifacts/{proposal,summary}.py`, `packages/schemas/doc_templates/{proposal,summary}.v1.json`, `packages/schemas/artifact/{proposal,summary}.v1.json` (with `examples[0]`), `packages/schemas/ai/tasks.v1.json` (`artifact_proposal`, `artifact_summary`), `apps/ai/prompts/artifact_{proposal,summary}/v1.md`, `artifacts/feasibility.py` (`top_risks`), `artifacts/generation.py` (`extra_validate` hook), `artifacts/templates.py` (`increasing_field`), `apps.py` (registration, fake defaults; examples are now deep-copied).
- **Interface**: kinds `proposal` and `summary` (PDF). Proposal content = model slots + `risks` merged with feasibility likelihood/impact + `shared` (market table, team, ask, equity, use of funds, projection, PoC link) + `facts` + `assumptions_and_gaps`. Summary content adds `shared` (3 market figures, top-3 uses, team, score) and `render_info.pages`. Risk ids are `r<position>` of the feasibility risks; the model gets the top five by likelihood x impact and must return exactly those ids (checked through `extra_validate`, with the single retry).
- **Deviations**: (1) the founder's state is not available (ONBD skipped), so the summary header says "State: not provided (data gap)" and lists it in the gaps; (2) the summary page count is read back from the PDF bytes (regex on `/Type /Page`); 2 pages is stored, more than 2 raises `summary_too_long`; (3) proposal sections 3, 5, 7 and 9 start a new page so the example renders 7 pages; (4) the example texts are assembled from a shared pool of neutral sentences to meet each word range.
- **Checks**: scratch test (deleted): `generate` produced four ready artifacts and moved the startup to `ready`; proposal 7 pages, summary exactly 1 page with 168 words, "AI-generated" on every page, ask/equity/name in both; proposal risk ids, likelihood and impact equal feasibility; plan 4-8 milestones summing to 100.00; a 70-word problem slot rejected; a 50-word problem of 30-character words fails the render with `text_overflow`; a proposal missing a risk id fails after the retry. `make test` -> core `755 passed`, ai `64 passed, 18 deselected`, realtime `44 passed`; `ruff check` clean; `mypy .` no issues in 265 files.
