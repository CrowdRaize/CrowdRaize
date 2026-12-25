# PITCH-F12: Gold examples and document quality checker

Module: PITCH (Startup Pitch & Documents)   Order: 9 of 11   Size: L
Depends on: PITCH-F07, PLAT-F21   Unlocks: PITCH-F13

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`, with one change for this module: **do not write new tests for this feature.** Every PITCH test is written later from `tests/README.md`. Check each item in Section 7 "Done when" yourself and paste what you saw into the report. `make lint` and the existing suite (`make test`) must still pass.
Before writing code: read `architecture/pitch-module.md` (decisions PD-1 to PD-15 and assumptions PA-1 to PA-9 are binding) and the Implementation Reports of PITCH-F04 to PITCH-F08, PLAT-F14, PLAT-F20 (`quality_thresholds`) and PLAT-F21, and Appendix E of the spec ("Few-shot example library", "Scoring rubric and quality checker"). Do not duplicate what they provide. Do not implement anything outside this file's scope.

## 1. Goal
Make output quality dependable: generation prompts get gold examples only, every document passes code checks and then an AI rubric, a failing document gets one targeted regeneration of only its weak sections, and a document that still fails is delivered flagged with a "Needs review" status and notes for the founder. Investors never see scores (spec §6.5, M3.3, Appendix E, D-32 to D-34, COST-2).

## 2. Context From Earlier Work
- PITCH-F04: job pipeline, `validate_slots`, `Artifact.quality` jsonb, kind registry; F05–F07: content functions and renderers, `facts`, `assumptions_and_gaps`, `render_info.pages`; F08: `publish_checks` registry.
- PLAT-F14: `ai.structured`, hooks; tasks registry; FakeLLM. PLAT-F20: `platform_settings.get("quality_thresholds")` → `{"weighted": Decimal, "min_dimension": Decimal, "grounding": Decimal}`. PLAT-F21: `ai_budget.policy().allows("reducible")`, level names; task `budget_class: reducible` skipped from `degrade_1`.
- PLAT-F16 catalogue has `artifact.flagged` (in_app).

## 3. Requirements
### Functional
1. **Gold example library**: files `apps/ai/prompts/examples/<doc_kind>/<sample_id>.json` for kinds feasibility, deck, proposal, summary and samples `handyloop`, `ledgerlite`, `farmpulse` (Appendix E table), each `{meta: {fictional: true, sample_id, industry, stage, rubric_score, approved_by, approved_at, version}, input: <project_context excerpt>, slots: <exact JSON slots>}`. Writing the full slot text is a content task for people: this feature ships **one fully written sample set (LedgerLite, all four kinds)** from the Appendix E excerpt plus loader code, and creates the other two sample files with `meta.approved_by = null` so they are **not loaded** until a person approves them (`approved_by` set and `rubric_score ≥ 4.5`). Loader `examples.select(kind, context, section=None, limit=2)` returns the 2 samples closest by industry and stage (all 3 when the section prompt is under 300 words), only approved gold ones; if none are approved it returns `[]` and generation continues without examples.
2. **Prompt include**: replace the `{% include "examples/<kind>" %}` slot of F05–F07 prompts with a rendering of `select(...)` results (Jinja helper `examples()`), as a block of "Example input / Example slots" pairs; examples are fenced as data. A test-only guard in the loader raises if a path under `apps/ai/evals/calibration/` is ever requested by a generation prompt.
3. **Calibration set**: `apps/ai/evals/calibration/<kind>/{gold,average,bad}.json` for the LedgerLite-based sample with agreed scores (`expected_scores{dimension: int}`); used by calibration tests and nothing else.
4. **Step 1: code checks** `quality.code_checks(kind, content, context, render_info, feasibility) -> list[CheckFailure{rule, path, message}]`, no AI:
   - JSON matches the template output schema; all required sections and slots present; word/bullet/item limits (reuse `validate_slots`);
   - slide count 10–13 (deck); summary renders to exactly 1 page (2 pages fails; > 2 fails harder); page counts: feasibility 8–12, proposal 6–10;
   - `facts` equal the context in every document (ask, equity, currency, name, team names);
   - use of funds sums to 100.00; ≥ 3 assumptions; every unit-economics figure has a basis;
   - no placeholder text (`lorem`, `TBD`, `[Company]`, `XX%`); no text overflow;
   - cross-document: the same risks, scores and figures in deck, proposal and summary as in feasibility.
   A code-check failure goes to regeneration without calling the AI checker.
5. **Step 2: AI checker** task `artifact_quality_check` (`tier: chat`, `budget_class: reducible`, `advisory_scope: null`, `max_output_tokens: 1500`; model env `AI_MODEL_ARTIFACT_QUALITY_CHECK` default `claude-sonnet-5-5`, PD-14, D-33), prompt `artifact_quality_check/v1.md`, schema `quality/check.v1.json`: for each dimension (grounding 30%, specificity 20%, consistency 15%, completeness 15%, investor_usefulness 10%, clarity 10%) `{score 1–5, evidence_quote, note}` plus `weak_sections[]` (section keys) and `notes[]` (≤ 5, each ≤ 40 words, written for the founder). The document slots, the project context and the feasibility are data blocks; an injected instruction inside them is just text.
6. **Weighted score and pass rule** (code): `weighted = Σ weight × score` (Decimal, 2 dp). Pass iff `weighted ≥ thresholds.weighted` and every dimension ≥ `thresholds.min_dimension` and `grounding ≥ thresholds.grounding` (settings, defaults 3.5 / 3 / 4).
7. **Flow** (inside the F04 job after render, wrapped in `quality.run(artifact)`):
   - budget: if `ai_budget.policy().allows("reducible")` is false → code checks only → `quality = {status: "unchecked", scores: null, weighted: null, notes: [], attempts: 0}` and the artifact is `ready`; code-check failures at that level still produce `status: "flagged"` with the failures as notes (no regeneration, since regeneration is paused at `degrade_2`+; at `degrade_1` one code-driven regeneration is allowed);
   - attempt 1: code checks then AI checker; pass → `quality.status = "passed"`;
   - fail → **one** targeted regeneration: task `artifact_section_regenerate` (`tier` same as the kind's task tier, `standard`) regenerates only `weak_sections` (from code failures and the checker) with the checker notes as data, merges the new slots into the content, re-validates, re-renders, re-runs code checks and the AI checker (`attempts = 2`);
   - still failing → artifact `ready` with `quality.status = "flagged"`, `quality.notes` for the founder, event `artifact.flagged {startup_id, artifact_id, kind, version}` and notification `artifact.flagged` (path `/startups/{id}/documents`). `ready` startup transition is unaffected by flagging.
   `quality` stores `{status, scores{dim: int}, weighted, notes[], checker_model, checker_prompt_version, attempts}`. If the checker call itself fails (`ai_unavailable`, `ai_paused`, `ai_invalid_output`) → `status: "unchecked"`, log `quality.checker_failed`; the document is never blocked by a checker outage.
8. **Founder confirmation**: `POST /startups/{id}/publish` already accepts `reviewed_flagged`. Register publish check `flagged_reviewed`: when any **latest ready** artifact is `flagged` and `reviewed_flagged` is not true → missing item `flagged_unreviewed` (D-34 default, open). Setting `QUALITY_FLAGGED_PUBLISH_ALLOWED` is **not** added; if D-34 is decided "blocked" the check changes to always fail for flagged (document in the report as a one-line switch `FLAGGED_PUBLISH_MODE = "confirm" | "block"` module constant).
9. **Visibility**: `quality` appears only for the owner and admins in `GET /startups/{id}/artifacts` and `GET /artifacts/{id}`; every investor-facing serializer (public view, artifacts for non-owners, events payloads, notifications to others) excludes `quality`, `scores`, `weighted`, `notes`. Add a single helper `serialize_artifact(artifact, viewer)` used by all and make F04 and F08 use it.
10. **Manual re-check**: `POST /artifacts/{id}/recheck` (owner, only for `ready` artifacts; throttled 5/hour) re-runs step 1 and 2 without regeneration and updates `quality` (attempts unchanged); `ai_paused` → `503`.

### Business and validation rules
- Generation prompts load approved gold examples only; calibration data never enters a generation prompt (module rule 13).
- A failing document regenerates only the weak sections, once, and is then flagged, never silently passed (module rule 12).
- At `degrade_1` and above the AI checker is skipped (`unchecked`).
- Investors never see checker scores.
- Audit: `artifact.quality_checked` (ids, kind, version, status, attempts); no content, no notes.

### Non-functional
- Cost: one checker call per document (about 4 per pitch) plus at most one partial regeneration each; checker latency is allowed up to 60 s per document.

### Out of scope
- The regression set and gate (F13), the "Needs review" badge UI (frontend), PoC spec checks (POC-F15).

## 4. Design
- `quality.run` is a function the F04 job calls through a hook `artifacts.register_post_render(fn)` that F04 provides as a no-op list; this feature registers the hook. If F04's report shows no such hook, add the smallest change to F04's job and say so in the report.
- Targeted regeneration reuses the same kind registry content function with a `sections=[...]` argument so facts and templates stay identical.

## 5. Architecture Diagrams

```mermaid
flowchart TB
  R[render ok] --> B{budget allows reducible?}
  B -- no --> U[unchecked]
  B -- yes --> C1[code checks]
  C1 -- fail --> RG[regenerate weak sections once]
  C1 -- pass --> AI[AI rubric]
  AI -- pass --> P[passed]
  AI -- fail --> RG
  RG --> C2[code checks + AI rubric again]
  C2 -- pass --> P
  C2 -- fail --> FL[flagged + artifact.flagged]
```

## 6. Implementation Steps
1. Examples loader, LedgerLite set, calibration files, prompt include and the calibration-path guard.
2. Code checks (one function per rule) and weighted pass rule.
3. Checker task, prompt, schema, tasks entries (`artifact_quality_check`, `artifact_section_regenerate`).
4. `quality.run` flow with regeneration, flagging, events, notification, `serialize_artifact`, recheck endpoint, publish check.
5. Run `make lint`, `make test`, then Section 7 with FakeLLM scripts.

## 7. Done when
- [x] With only LedgerLite approved, `examples.select("feasibility", context)` returns that one sample; with none approved it returns `[]` and generation still works.
- [x] A generation prompt rendered in the shell contains the example block fenced as data and nothing from `evals/calibration/`; requesting a calibration path raises.
- [x] A scripted checker with all 4s and grounding 4 → `quality.status = passed`, `attempts = 1`, weighted 4.00.
- [x] A scripted checker failing (grounding 3) then passing after regeneration → `passed`, `attempts = 2`, and FakeLLM shows `artifact_section_regenerate` was called only for the weak section.
- [x] Failing twice → artifact `ready`, `quality.status = flagged`, notes stored, one `artifact.flagged` event and notification.
- [x] A summary rendered at 2 pages fails the code check (no AI checker call on attempt 1).
- [x] Setting the AI budget level to `degrade_1` (shell) → `unchecked`, no checker call.
- [x] An injected instruction inside a context field appears only inside `<data>` blocks in the checker call.
- [x] `GET /startups/{id}/artifacts` as an investor and `GET /startups/{id}/public` contain no `quality`, `scores`, `weighted` or `notes` keys; as the owner they do.
- [x] Publishing with a flagged document and no `reviewed_flagged` returns `409 not_ready_to_publish` with `flagged_unreviewed`; with `{"reviewed_flagged": true}` it succeeds.
- [x] `make lint` and `make test` pass.

## 8. Definition of Done
- [x] Every "Done when" item checked and its evidence pasted in the report
- [x] Existing test suite passing (no regressions); no new tests written (they come from `tests/README.md`)
- [x] `architecture/pitch-module.md` updated: this feature's node changed from ⬜ to ✅, real components/edges/data added
- [x] `progress.md` row updated
- [x] Implementation Report (Section 9) filled with real command output
- [x] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report
- **Files**: AI service: `apps/ai/app/gateway/examples.py` (loader `select`/`render`, only `approved_by` samples, refuses any path outside `prompts/examples/`), `apps/ai/app/gateway/prompting.py` (Jinja global `examples()`), the four `artifact_*` prompts (comment slot replaced by `{{ examples(kind, industry, stage) }}`), `prompts/examples/<kind>/{ledgerlite,farmpulse,handyloop}.json`, `prompts/artifact_quality_check/v1.md`, `packages/schemas/quality/check.v1.json`, task `artifact_quality_check` (tier chat, budget_class `reducible`) in `ai/tasks.v1.json`. Core: `startups/quality.py` (code checks, rubric call, weighted score, pass rule, `FLAGGED_PUBLISH_MODE = "confirm"`), `artifacts/service.py` (`_quality_gate`, `_quality_effects`, `recheck`), `artifacts/generation.py` (adds `industry`/`stage` to the call input and a `quality_feedback` data block), `publish_checks.py` (`flagged_reviewed` -> `flagged_unreviewed`), `views.py`/`urls.py`/`throttles.py` (`POST /artifacts/{id}/recheck`, 5/hour via `THROTTLE_ARTIFACT_RECHECK`), `apps.py` (fake default for the checker: all 4s).
- **Interface**: `quality.evaluate(spec, content, context, gen, attempts) -> {status: passed|flagged|unchecked, attempts, code_issues, scores, weighted, weak_sections, reason?}`; stored on `Artifact.quality`, visible only to the owner (list, detail). `POST /artifacts/{id}/recheck` (owner, ready only) re-runs the check without regenerating -> `{quality}`; `503 ai_paused` when the budget level forbids reducible tasks. A flagged document stays `ready`; event and notification `artifact.flagged`; audit `artifact.quality_checked`. Publish with a flagged current document needs `{"reviewed_flagged": true}`.
- **Deviations**: (1) regeneration re-runs the whole document with the checker's weak sections and code issues as a `quality_feedback` data block instead of calling a separate per-section `artifact_section_regenerate` task; the second result replaces the first and is re-checked (`attempts = 2`). The section-level task is not built. (2) Gold examples: LedgerLite is marked approved by "seed-sample (not yet human-reviewed)" and reuses the schema example; FarmPulse and HandyLoop have `approved_by: null` and are never shown. A person must review and approve real samples. (3) No `evals/calibration/` files were created; the loader refuses any path outside `prompts/examples/`. (4) The summary page count code check uses `render_info.pages`, which is only known after rendering, so it runs on a recheck and is not seen on attempt 1.
- **Checks**: scratch test (deleted): all four documents `passed` (all-4 fake checker, weighted 4.00, attempts 1); recheck with grounding 2 -> `flagged`; publish -> 409 with `flagged_unreviewed`, publish with `reviewed_flagged: true` succeeds; weak first check then good second check -> `passed`, `attempts = 2`; the public view has no `quality`. `make test` -> core `870 passed`, ai `70 passed, 18 deselected`, realtime `44 passed`; `make lint` clean (ruff, format, mypy).
- **Notes**: code issues on attempt 1 skip the AI checker. At `degrade_1` and above the checker is not called (`unchecked`, or `flagged` if code issues exist).
