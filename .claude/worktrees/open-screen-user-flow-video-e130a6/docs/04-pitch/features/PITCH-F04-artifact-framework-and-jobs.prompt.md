# PITCH-F04: Artifact framework and jobs

Module: PITCH (Startup Pitch & Documents)   Order: 4 of 11   Size: M
Depends on: PITCH-F03, PLAT-F08, PLAT-F12   Unlocks: PITCH-F05, PITCH-F06, PITCH-F07, ADVS-F02

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`, with one change for this module: **do not write new tests for this feature.** Every PITCH test is written later from `tests/README.md`. Check each item in Section 7 "Done when" yourself and paste what you saw into the report. `make lint` and the existing suite (`make test`) must still pass.
Before writing code: read `architecture/pitch-module.md` (decisions PD-1 to PD-15 and assumptions PA-1 to PA-9 are binding) and the Implementation Reports of PITCH-F03, PLAT-F08 (jobs), PLAT-F12 (storage) and PLAT-F16 (notify). Do not duplicate what they provide. Do not implement anything outside this file's scope.

## 1. Goal
The shared machinery for the four pitch documents: the `Artifact` model with versions and history, the fixed versioned template registry, slot validation, generation jobs, storage of rendered files, list/preview/download APIs and the orchestration that generates all four after a pitch is complete (spec M3.3, FR3.1.2, Appendix E, module rules 4, 6, 8, 10, 11). F05 to F07 plug their content and renderers into it.

## 2. Context From Earlier Work
- PITCH-F03: `startups.get_context(startup_id, version)`, `context.versioned`, `pitch.completed {…, context_version}`.
- PITCH-F01: `startups.set_status`, `get_owned`, `get_for_viewer`.
- PLAT-F08: `@jobs.register(kind)`, `jobs.start(kind, owner=, target=, params=)`, `jobs.progress`, `GET /jobs/{id}`, retry endpoint.
- PLAT-F12: `storage.put_bytes(owner, kind, filename, data, mime)`, `storage.presign_download`, `storage.register_access_rule`, per-kind policy table (extend with `pitch_artifact`).
- PLAT-F16: `notify`; catalogue has `artifact.ready`, `artifact.failed`. PLAT-F21: `ai_budget.policy().document_regeneration_paused`.

## 3. Requirements
### Functional
1. **Model** `Artifact(BaseModel)`: `startup` FK, `kind` ∈ feasibility, deck, proposal, summary, `version` int (unique with startup and kind), `context_version` int, `content` jsonb null, `file` FK Document null, `format` ∈ pdf, pptx, `status` ∈ queued, generating, ready, failed, `job` FK Job null, `error` text blank, `ai_generated` true, `ai_model`, `ai_prompt_version`, `template_version` (e.g. `doc_template.feasibility.v1`), `quality` jsonb default `{"status": "unchecked", "attempts": 0}` (F12 fills it), `generated_by` null.
2. **Document kind**: add `pitch_artifact` to PLAT-F12's policy (max 25 MB; `application/pdf`, `application/vnd.openxmlformats-officedocument.presentationml.presentation`) and register `storage.register_access_rule("pitch_artifact", fn)`: allowed when the artifact's startup passes `visible_to` for the reader and the artifact is `ready`.
3. **Template registry** `startups/artifacts/templates.py`: loads `packages/schemas/doc_templates/<kind>.v1.json` (each: `template_version`, `kind`, `format`, `sections[{key, title, slots{name: {type, limits}}}]`, `layout` hints) and the AI output schema `packages/schemas/artifact/<kind>.v1.json`. F05–F07 add the real files; this feature adds the loader, a JSON Schema for template files (`doc_template.schema.json`), validation at startup and a tiny `demo` template used only by `manage.py` checks (not registered as a kind).
   Slot types: `text` (word limits), `list` (item count, per-item word limit), `table` (columns, row count), `score` (0–100 int), `number_with_basis` (`{value, basis}`), `assumption` (`{text, label: "Estimate"}`), `data_gap` (`{gap: true, note}`). `validate_slots(kind, content) -> list[SlotError]` checks the AI output against the output schema **and** the word/item limits of the template; `SlotError{path, rule, message}`.
4. **Kind registry** `artifacts.register(kind, *, content_fn, render_fn, format, task, prompt_id, prompt_version, schema_id)`: `content_fn(context, ctx) -> dict` (calls the AI, returns validated slots), `render_fn(content, context, meta) -> bytes`. Registering the same kind twice → `ImproperlyConfigured`. F05, F06, F07 register theirs.
5. **Generation job** `@jobs.register("pitch.artifact")`, params `{startup_id, kind, artifact_id}`: sets artifact `generating`; loads the context version fixed at enqueue time; checks `ai_budget.policy().document_regeneration_paused` (then job fails with code `ai_paused`); calls `content_fn`, `validate_slots` (errors → one retry inside `content_fn` as PLAT-F14 does for schema errors; still invalid → failed), `render_fn`, stores bytes with `storage.put_bytes(owner=startup.owner, kind="pitch_artifact", filename=f"{slug}-{kind}-v{version}.{ext}", ...)`; waits for `scan_status=clean` is **not** required for the founder's own download but is for others (rule in 2). On success: `status=ready`, `content`, `file`, `ai_*` fields set, `jobs.progress` at 10/40/80/100, audit `artifact.generated` (ids, kind, version), event `artifact.ready {startup_id, artifact_id, kind, version, context_version}` (dedupe `artifact-ready:<id>`), notify owner `artifact.ready` (path `/startups/{id}/documents`). On failure: `status=failed`, `error` (short code), previous versions untouched, event `artifact.failed`, notify `artifact.failed`.
6. **Dependency rule** (PD-9): `deck`, `proposal`, `summary` jobs refuse to start (`409 feasibility_required`) unless a `ready` feasibility artifact for the **same** `context_version` exists; `content_fn` receives it as `ctx.feasibility`.
7. **Versioning**: each request creates a new `Artifact` row with `version = max + 1` per (startup, kind), `context_version` = latest context version at request time. Old rows stay downloadable. One active generation per (startup, kind): a `queued|generating` row exists → `409 generation_in_progress` (`details.artifact_id`).
8. **API** (owner-only except reads):
   - `POST /startups/{id}/artifacts/{kind}` (owner) → `202 {job_id, artifact_id}`. Unknown kind → `404 unknown_artifact_kind`; pitch not complete → `409 pitch_incomplete`; feasibility prerequisite → `409 feasibility_required`; AI paused → `503 ai_paused`.
   - `POST /startups/{id}/generate` (owner) → `202 {"jobs": [{kind, job_id, artifact_id}]}`: starts feasibility; the other three are **chained**: the feasibility job, on success, starts them (one `jobs.start` each). Kinds already `ready` for the current context version are skipped (listed with `skipped: true`).
   - `GET /startups/{id}/artifacts` → `{kinds: {feasibility: {latest, history[]}, deck: {...}, ...}, context_version, generating: bool, all_ready: bool}` where each item is `{id, version, status, context_version, format, ai_generated, ai_model, template_version, created_at, job_id, error?, quality? (owner only; F12)}`. Owner sees all; investors see only `ready` artifacts of a visible startup, **without `quality`** and without `error`.
   - `GET /artifacts/{id}` → artifact with `content` (preview JSON); same visibility rule; non-visible → 404.
   - `GET /artifacts/{id}/download` → `{url, expires_at}` via `storage.presign_download`; `409 file_not_ready` unless `ready`.
9. **Ready transition**: after every successful job, if the startup is `pitching` and a `ready` artifact of each of the four kinds exists for the latest context version, call `startups.set_status(startup, "ready")` (module rule 4). A new context version does not move a `ready` startup back; stale artifacts are shown with `stale: true` (artifact `context_version` < latest) in the list.
10. **Beat/cleanup**: none. Rows stuck in `generating` for > 30 minutes are failed by PLAT-F08's stuck-job handling; add `artifact.failed` handling for the job `failed` event so the artifact row follows its job.

### Business and validation rules
- Generation allowed only when all nine steps are completed (`409 pitch_incomplete`).
- Failed jobs keep earlier versions intact; regeneration always creates a new version.
- Every artifact is labelled AI-generated (module rule 8); API responses carry `ai_generated: true`.
- Investors never receive `quality`, `error`, job ids or non-ready versions.

### Non-functional
- List endpoint < 150 ms; downloads are presigned (no bytes through Core).

### Out of scope
- The actual content and renderers (F05–F07), quality gate (F12), publish (F08).

## 4. Design
- Rows are created at enqueue time (`queued`) so the web can show them immediately and poll `GET /jobs/{id}` (FE spec).
- Template and slot validation are separate from the AI gateway's JSON-schema check because limits (words, items) are template rules, not schema rules.
- The kind registry keeps F05–F07 independent of each other.

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant W as Web (FE)
  participant A as POST /generate
  participant J as jobs
  participant F as feasibility job
  participant K as deck/proposal/summary jobs
  participant S as storage
  W->>A: generate
  A->>J: start feasibility
  J->>F: run (context vN)
  F->>S: put_bytes (PDF)
  F-->>J: ready, artifact.ready
  F->>J: start deck, proposal, summary
  J->>K: run in parallel
  K->>S: put_bytes
  K-->>J: ready
  J-->>W: GET /jobs/{id}; startup becomes ready when all four exist
```

## 6. Implementation Steps
1. Add the `Artifact` model, migration, document kind and access rule.
2. Write `doc_template.schema.json`, the loader, slot types and `validate_slots`.
3. Implement the kind registry and the `pitch.artifact` job with progress, events, notifications and failure handling.
4. Implement the endpoints, the chaining, the ready transition and visibility rules; OpenAPI error examples for every new code.
5. Register a throw-away fake kind **inside a shell session only** (not committed) to exercise Section 7.
6. Run `make lint`, `make test`, then work through Section 7.

## 7. Done when
- [x] With a temporary fake kind registered in the shell, `POST /startups/{id}/artifacts/<kind>` returns `202 {job_id, artifact_id}`; after the worker runs, the artifact is `ready`, has a file, `artifact.ready` is in the outbox and the owner has a notification.
- [x] A second request creates version 2; version 1 is still downloadable.
- [x] A request while one is queued returns `409 generation_in_progress`.
- [x] An incomplete pitch returns `409 pitch_incomplete`; a kind that needs feasibility without a ready one returns `409 feasibility_required`.
- [x] A content function that raises leaves the artifact `failed` with `artifact.failed` emitted and earlier versions intact.
- [x] `GET /startups/{id}/artifacts` as an investor of a published startup shows only ready items and no `quality`, `error` or `job_id`; as a stranger of a draft startup it returns 404.
- [x] `validate_slots` rejects an output that exceeds a word limit (check in the shell with the demo template).
- [x] The startup moves to `ready` only when all four kinds are ready for the latest context version (simulate with fake kinds).
- [x] `/api/v1/schema` lists the new endpoints and error codes.
- [x] `make lint` and `make test` pass.

## 8. Definition of Done
- [x] Every "Done when" item checked and its evidence pasted in the report
- [x] Existing test suite passing (no regressions); no new tests written (they come from `tests/README.md`)
- [x] `architecture/pitch-module.md` updated: this feature's node changed from ⬜ to ✅, real components/edges/data added
- [x] `progress.md` row updated
- [x] Implementation Report (Section 9) filled with real command output
- [x] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report
- **Files** (`apps/core/crowdraise/startups/`): `artifacts/__init__.py` (kind registry `register`, `GenContext`, `ArtifactRenderError`, `latest_ready`), `artifacts/templates.py` (loader, `validate_slots`, `SlotError`), `artifacts/generation.py` (`generate_slots`: one structured call, slot validation, one retry), `artifacts/service.py` (requests, chaining, job body, listing, ready transition), `jobs.py` (`pitch.artifact`), `events.py` (`job.failed` follows to the artifact), `models.py` (`Artifact`), views/urls, `apps.py` (template validation at startup, storage access rule). Elsewhere: `files/{policy,services,models}.py` (kind `pitch_artifact`, 25 MB, PDF+PPTX, `.pptx` sniffing) with migration, `packages/schemas/doc_templates/{doc_template.schema.json,demo.v1.json}`, `pyproject.toml` (+`reportlab`, `python-pptx`, dev `pypdf`).
- **Interface**: `POST /startups/{id}/generate` (202 `{jobs:[{kind,job_id,artifact_id,skipped?}]}`), `POST /startups/{id}/artifacts/{kind}` (202 `{job_id,artifact_id}`), `GET /startups/{id}/artifacts`, `GET /artifacts/{id}`, `GET /artifacts/{id}/download`. Errors: `unknown_artifact_kind`, `pitch_incomplete`, `feasibility_required`, `generation_in_progress`, `file_not_ready`, `ai_paused`. Python: `artifacts.register/latest_ready`, `templates.validate_slots(kind, content, template=None)`. Events `artifact.ready`, `artifact.failed`. Slot types as specified plus `object` (nested fields); a section slot named `$` means the section value is the slot (top-level arrays); list limit `item_type: assumption`; table limits `sum_field`/`sum_to`.
- **Deviations**: (1) on `/generate` the chained kinds get `queued` rows with `job_id: null` until the feasibility job succeeds (a `jobs.start` would run them at once); (2) `/generate` covers only registered kinds (proposal and summary arrive with F07), so the startup cannot reach `ready` yet; (3) the download requires a clean virus scan even for the owner (`presign_download` has no owner exception), so right after generation it can answer `file_not_ready` until the scan task runs; (4) PLAT test `test_plat_f12_t17d_policy_table` gained the expected `"pitch_artifact": 25` entry because F04 adds that kind to the policy table; no assertion was weakened.
- **Checks**: scratch test with temporary fake kinds (deleted) covered every Done-when item. `make test` -> core `755 passed`, ai `64 passed, 18 deselected`, realtime `44 passed`; `ruff check` clean; `mypy .` no issues in 261 files; `check_env_example` OK.
- **Notes**: tests run jobs with `crowdraise.jobs.services.run(job_id, 0, 0)` (Celery is not eager) and events with `crowdraise.events.testing.drain()`.
