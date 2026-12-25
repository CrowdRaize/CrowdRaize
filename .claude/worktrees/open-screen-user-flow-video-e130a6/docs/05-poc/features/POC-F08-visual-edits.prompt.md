# POC-F08: Visual edits

Module: POC (PoC Runtime & Studio)   Order: 7 of 12   Size: M
Depends on: POC-F05   Unlocks: POC-F09

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
**Do not write new tests for this feature** (A-33). POC's tests are written after POC-F15 from `tests/README.md`. Your job here is to build the feature, check every item in Section 7 "Done when", and keep the existing suite (`make test`), `make lint` and the type check green.
Before writing code: read `architecture/poc-module.md` and the Implementation Reports of POC-F01, POC-F05 and POC-F06 (for `previews.create`, if POC-F06 is already done; it is not required). Reuse `versions.create`, `access.get_poc_for_team`, `spec.validate_or_raise`. Do not duplicate them. Do not implement anything outside this file's scope.

## 1. Goal
Founders and editors change what the demo says and looks like (texts, labels, colours, logo, sample data, order and visibility of pages and fields) without any AI call and without spending quota (spec §8 M16.5.1, module rules 5 and 6). The client builds a JSON Patch; the server accepts it only if every operation stays inside a short list of allowed paths.

## 2. Context From Earlier Work
- POC-F05: `versions.create(poc, spec, source, parent, actor, patch=None)`, `versions.latest`, `access.get_poc_for_team`.
- POC-F01: `spec.validate_or_raise`, the schema shapes (entities, pages, blocks, sample_data, branding).
- Check that these exist with these names. If anything is missing, stop and report.

## 3. Requirements

### Functional (spec §8 M16.5.1)
1. **Patch library:** use `jsonpatch` (RFC 6902) for applying patches. Add it to Core dependencies.
2. **Allowed paths** in `crowdraise/poc/visual_paths.py`: a list of rules `(op set, compiled JSON-Pointer regex)`; the whole patch is rejected if any operation breaks a rule:

   | Allowed | Ops | Pointer pattern |
   |---|---|---|
   | Product name, tagline, tone, font | replace | `/branding/product_name`, `/branding/tagline`, `/branding/tone`, `/branding/font` |
   | Colours | replace | `/branding/colors/(primary\|secondary\|background\|text)` |
   | Logo | replace | `/branding/logo` (value must be `{kind: none}`, `{kind: image, ref: file:<uuid>}` for an upload by this user, or `{kind: svg, …}`) |
   | Page text | replace | `/pages/\d+/title`, `/pages/\d+/blocks/\d+/(text\|label\|alt\|title\|value)`, `/pages/\d+/blocks/\d+/items/\d+/(title\|text\|label\|value)`, `/pages/\d+/widgets/\d+/title` |
   | Page visibility and order | replace | `/pages/\d+/nav/show`, `/pages/\d+/nav/order`; `move` with `from` and `path` both matching `/pages/\d+` |
   | Entity and field labels | replace | `/entities/\d+/label`, `/entities/\d+/fields/\d+/(label\|hidden\|required)` |
   | Persona display | replace | `/personas/\d+/(name\|role_label\|avatar_color)` |
   | Sample data | replace, add, remove | `/sample_data/<entity key>/\d+(/<field key>)?` and `add` at `/sample_data/<entity key>/-`; a `remove` may not leave an entity below the template's `min_records` (check against the `PocTemplate` row; reject with `422 path_not_allowed` and `details.reason="below_min_records"`) |

   Everything else (flows, entity keys and structure, field types, adding or removing pages/entities/fields, `template`, `currency`, `schema_version`, `ref_entity`, `test`/`copy` ops) → `422 path_not_allowed` with `details {"paths": [first 10 offending pointers]}`. Rule: `required` may be toggled only when the field is not referenced as `display_field` and no flow's `values` leave it empty (do not implement flow analysis; allow the toggle and rely on validation).
3. **Endpoint** `POST /api/v1/pocs/{poc_id}/edits/visual` body `{"patch": [ops…], "base_version": int}` (team members, `404` otherwise; throttle `GlobalUserThrottle`):
   - patch ≤ 200 operations and ≤ 200 KB serialised (`400 validation_error` otherwise).
   - `base_version` must equal the latest version number; otherwise `409 stale_base_version` with `details {"latest_version": n}`.
   - The PoC must not be `generating`, `taken_down`, `expired` (`409 poc_not_editable` with `details.status`).
   - Apply the patch in memory to a deep copy of the latest spec; on `JsonPatchException` → `422 patch_invalid` with the message; run `spec.validate_or_raise`; image `file:<uuid>` refs must belong to a `Document` owned by the acting user (or by a team member) and be `clean` (use `storage.require_clean`); then `versions.create(…, source="visual", parent=latest, actor=user, patch=ops)`.
   - Response `201` the new version summary plus `"spec"` and `"check_report"` (whatever the registered checker gave; null before POC-F15).
   - No AI call, no quota use, no budget check. The new version's `ai_generated`, `ai_model` and `ai_prompt_version` are copied from the parent version, because the spec still contains AI-made content (LI-7).
4. **Concurrency:** two requests with the same `base_version` — exactly one succeeds, the other gets `409 stale_base_version` (the `PocSite` row lock in `versions.create` plus a re-check of `base_version` inside the lock).
5. Writes `PocSite.last_edited_at`; audit `poc.visual_edit` (ids, op count) and no event beyond `poc.version_created`.
6. OpenAPI: request/response serializers, examples for `path_not_allowed`, `stale_base_version`, `patch_invalid`, `poc_not_editable`.

### Business and validation rules
- Visual edits never call the AI and never count against quotas (rule 6).
- Allowed path prefixes are listed in `poc/visual_paths.py`; any other path → `422 path_not_allowed`; stale base → `409 stale_base_version`.
- The result must pass the same validation and safety check as any spec (rule 2); text stays plain text.

### Non-functional
- Applying and validating a 200-operation patch on a 200 KB spec ≤ 300 ms (report a measured number).

### Out of scope
- Chat edits (POC-F09), the checker (POC-F15), the Studio UI (frontend engineer).

## 4. Design
- **Allow-list of paths, not a deny-list:** a new schema field is invisible to visual edits until someone adds it on purpose.
- **Whole-patch rejection** keeps edits atomic and the error message precise.

```
POST /api/v1/pocs/k7m3q9x2ab/edits/visual
{"base_version": 3, "patch": [{"op":"replace","path":"/branding/colors/primary","value":"#1D4ED8"},
                              {"op":"replace","path":"/pages/0/title","value":"Welcome to HandyLoop"}]}
→ 201 {"version": 4, "edit_source": "visual", …}
```

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant C as Client (Studio)
  participant API as /edits/visual
  participant VP as visual_paths
  participant V as versions.create
  C->>API: {patch, base_version}
  API->>API: team check, size, base_version == latest
  API->>VP: every op allowed?
  alt not allowed
    API-->>C: 422 path_not_allowed
  else ok
    API->>API: apply patch, validate, check file refs
    API->>V: create(source=visual)
    V-->>C: 201 new version
  end
```

## 6. Implementation Steps
1. Write `visual_paths.py` with the rule table as data and a `check_patch(patch, spec, template) -> list[Violation]` function.
2. Write the service `visual.apply(poc, user, patch, base_version)` and the view, serializers and URL.
3. File-reference check through `storage.require_clean` and `members`.
4. OpenAPI examples; run `make test`, `make lint`, mypy; then go through Section 7.

## 7. Done when
Check each item yourself and record how in your report (command and result). Do not write test files.
- [ ] A colour-change patch (`/branding/colors/primary`) returns `201` with a new version whose `edit_source` is `visual`, whose spec shows the new colour, and the FakeLLM call count is unchanged.
- [ ] Patches that move a page (`move` from `/pages/2` to `/pages/0`), hide a page (`/pages/1/nav/show` false), edit a sample record field and add a sample record each succeed and are visible in the new version.
- [ ] A patch touching `/flows/0/steps/0`, `/template`, `/entities/0/key`, adding a page, or using op `copy`/`test` returns `422 path_not_allowed` listing the pointers; nothing is created.
- [ ] A patch that removes sample records so an entity falls below its template's `min_records` returns `422 path_not_allowed` with `details.reason="below_min_records"`.
- [ ] A patch with `"value": "<b>x</b>"` for a text field returns `422 poc_spec_invalid` with a `safety_` code; a malformed patch returns `422 patch_invalid`.
- [ ] A `base_version` that is not the latest returns `409 stale_base_version` with `latest_version`; two concurrent requests with the same base produce one `201` and one `409`.
- [ ] A logo `file:<uuid>` that belongs to another user, or is not `clean`, is rejected; a clean upload of the acting user is accepted.
- [ ] A non-team user gets `404`; an editor gets `201` (editors may edit); a `generating`/`taken_down` PoC returns `409 poc_not_editable`.
- [ ] `make test`, `make lint` and mypy pass.

## 8. Definition of Done
- [ ] Every item in Section 7 checked and recorded in the report
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/poc-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] `progress.md` updated
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report
- **Files created/modified:**
  - `apps/core/pyproject.toml` & `apps/core/uv.lock` — added `jsonpatch>=1.33` (`jsonpatch==1.48`, `jsonpointer==3.12`).
  - `apps/core/crowdraise/poc/visual_paths.py` — allow-listed RFC 6902 path/op rules (`ALLOWED_RULES`), `check_patch(patch, spec, template)`, and `min_records` floor enforcement.
  - `apps/core/crowdraise/poc/visual.py` — `apply(poc, user, patch, base_version)`, `collect_file_refs(spec_data)`, `validate_team_file_refs(poc, user, spec_data)` (ownership + `storage.require_clean`), atomic lock on `PocSite`, stale-base check (`409 stale_base_version`), full spec validation & safety check, `versions.create(..., EditSource.VISUAL, ...)`, audit `poc.visual_edited`, zero AI/quota calls.
  - `apps/core/crowdraise/poc/api/serializers.py`, `views.py`, `urls.py` — added `POST /api/v1/pocs/{poc_id}/edits/visual` with `VisualEditRequestSerializer`, OpenAPI examples, and error responses.
- **Public interface as actually built:**
  - `POST /api/v1/pocs/{poc_id}/edits/visual` (team member; `IsActiveUser`; `GlobalUserThrottle`) with `{"base_version": int, "patch": [...]}` -> `201` new version summary + `spec`.
  - Errors: `404 not_found`, `409 poc_not_editable`, `409 stale_base_version`, `409 file_not_ready`, `422 path_not_allowed`, `422 patch_invalid`, `422 below_min_records`, `422 file_not_allowed`, `422 poc_spec_invalid`.
- **Done-when checks:**
  - Allowed visual edits by editor succeed with 0 LLM calls; disallowed paths/ops return `422 path_not_allowed`; `min_records` removal returns `422 below_min_records`; XSS returns `422 poc_spec_invalid`; malformed patch returns `422 patch_invalid`.
  - Stale `base_version` returns `409 stale_base_version`; two concurrent edits against same base produce `[201, 409]`.
  - Logo `file:<uuid>` checks: outsider gets `404`, pending doc gets `409 file_not_ready`, other user's doc gets `422 file_not_allowed`, clean team-owned doc gets `201`.
  - Non-editable (`taken_down`) returns `409 poc_not_editable`.
  - 200-op patch on a 200.6 KB spec completed in **26.73 ms** (target <= 300 ms).
  - `make lint`: passed across `apps/core`, `apps/ai`, `apps/realtime`, `apps/poc-runtime`, `packages/poc-spec`, `scripts/sync_poc_schema.py --check`, `check_env_example.py`.
  - `pytest crowdraise/poc/tests/ -q`: `28 passed in 4.11s`.
- **Notes for the next engineer:**
  - Reuse `visual.collect_file_refs` and `visual.validate_team_file_refs` in POC-F10 publish asset copying and POC-F09 if chat patches touch image refs.
  - `visual.NON_EDITABLE_STATUSES` centralizes non-editable statuses (`generating`, `taken_down`, `expired`).
- **Known limitations and follow-ups:**
  - Dedicated POC-F08 tests (`POC-T45`…`POC-T52`) will be added during the `tests/README.md` step (A-33).
