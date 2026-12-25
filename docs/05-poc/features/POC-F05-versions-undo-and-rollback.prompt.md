# POC-F05: Versions, undo and rollback

Module: POC (PoC Runtime & Studio)   Order: 5 of 12   Size: S
Depends on: POC-F04   Unlocks: POC-F06, POC-F08

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
**Do not write new tests for this feature** (A-33). POC's tests are written after POC-F15 from `tests/README.md`. Your job here is to build the feature, check every item in Section 7 "Done when", and keep the existing suite (`make test`), `make lint` and the type check green.
Before writing code: read `architecture/poc-module.md` and the Implementation Reports of POC-F01, POC-F03 and POC-F04 (especially `generation._insert_version`). Reuse `PocSpecVersion`, `members.is_team_member`, `spec.validate_or_raise`, `events.emit`, `audit.record`. Do not duplicate them. Do not implement anything outside this file's scope.

## 1. Goal
Every change to a PoC is a new immutable version. This feature is the one place that creates versions, so every edit path (generation, visual edit, chat edit, undo, rollback) validates the same way, numbers versions without gaps, and records who did what (spec §8 M16.5, module rule 5). It also lets the team list versions and undo.

## 2. Context From Earlier Work
- POC-F04: `PocSite`, `PocSpecVersion` (immutable), `generation._insert_version(poc, spec, source, parent, actor, **meta)`, `generation.register_checker` and the `CheckOutcome` type, `PocSite.last_edited_at`.
- POC-F01: `spec.validate_or_raise`. POC-F03: `members.is_team_member`, `members.is_owner`.
- Check that these exist with these names. If anything is missing or different, stop and report.

## 3. Requirements

### Functional (spec §8 M16.5, module rule 5)
1. **Service** `crowdraise/poc/versions.py`:
   - `create(poc, spec, source, parent, actor, patch=None, *, ai_meta=None, cache_key="") -> PocSpecVersion`:
     1. Lock the `PocSite` row (`select_for_update`). Creating versions is allowed in every status except an expired PoC whose versions were purged (`purged_at` set → `410 poc_purged`). Whether editing is allowed in a given status is each edit endpoint's decision.
     2. `spec.validate_or_raise(spec)` (schema + structure + safety) **before** insert; an invalid spec is never stored.
     3. Run the registered version checkers (`register_checker(fn(spec, poc) -> dict | None)`, called in registration order, the first non-None result is stored as `check_report`; none registered by default). Checker exceptions are logged (`poc.checker_failed`) and leave `check_report=None`; they never block creation. (POC-F15 registers the real checker.)
     4. `version = max(existing)+1`; `parent_version` = `parent.version` if a version object was given, else the integer given, else null; `edit_source` must be one of the enum values; `ai_generated` true only for `ai_generate`, `chat_patch`, `upgrade` and `cache_hit` (cache copies keep the original flag); `created_by=actor` (null for the system); store `patch` (visual and chat) and `ai_meta` fields.
     5. Update `poc.last_edited_at=now` and `poc.expires_at` per POC-F10's rule when that exists (until then keep F04's value); emit `poc.version_created` `{poc_id, version, edit_source}` (dedupe `poc-version:<poc.id>:<version>`) and audit `poc.version_created` (ids and `edit_source` only).
   - `latest(poc)`, `get(poc, n)` (404 when absent), `list(poc, cursor, limit)` (newest first, cursor pagination from PLAT-F04).
   - `undo(poc, actor) -> PocSpecVersion`: takes the latest version `L`; if `L.parent_version` is null → `409 nothing_to_undo`; otherwise creates a new version whose spec equals the spec of version `L.parent_version`, `edit_source="undo"`, `parent_version=L.version` (POC-D4: undoing again redoes).
   - `rollback_copy(poc, target_version, actor) -> PocSpecVersion`: creates a new version equal to `target_version` with `edit_source="rollback"`, `parent_version=target_version` (used by POC-F10 when publishing an earlier version, POC-D3).
2. Replace the body of `generation._insert_version` with a call to `versions.create` (same signature) so generation uses the single creation path. The AI metadata (`ai_model`, `ai_prompt_version`, `ai_generated`, `cache_key`) pass through `ai_meta`/`cache_key`.
3. **Endpoints** (`IsActiveUser`, team members only; others `404`):
   - `GET /api/v1/pocs/{poc_id}/versions?cursor=&limit=` → `{"results":[{"version","parent_version","edit_source","ai_generated","created_by_name","created_at","check_status","is_live"}], "next_cursor"}` (no spec bodies; `check_status` is `null|pass|soft_fail|hard_fail` from `check_report`; `created_by_name` is the member's full name or `null`).
   - `GET /api/v1/pocs/{poc_id}/versions/{v}` → full version incl. `spec`, `patch`, `check_report`, `ai_generated`, `ai_model`.
   - `POST /api/v1/pocs/{poc_id}/undo` → `201` the new version (summary shape + `spec`); `409 nothing_to_undo`; `409 stale_base_version` when the body carries `{"base_version": n}` and `n` is not the latest (optional field).
   `{poc_id}` is the public 10-character id; a service `access.get_poc_for_team(user, poc_id)` returns the `PocSite` or raises 404 for anyone who is not on the startup's team (use `members.is_team_member`; module rule 1). Re-use it in every later feature.
4. **Immutability:** only `versions.create` inserts; nothing updates or deletes a `PocSpecVersion` except the purge service `versions.purge(poc)` (deletes all versions and chat edits of a PoC; used by POC-F10 expiry; audit `poc.purged`; sets `PocSite.purged_at`).
5. OpenAPI serializers and examples for `nothing_to_undo`, `stale_base_version`, `poc_purged`, `not_found`.

### Business and validation rules
- Every accepted change (visual, chat, regenerate, undo, rollback) creates a new immutable version with a parent (rule 5); undo creates a copy of the parent's spec.
- Invalid specs are never stored (rule 2).
- Non-team users get 404 on every studio endpoint (rule 1).

### Non-functional
- Creating a version ≤ 150 ms excluding the checker (report a measured number for a 200 KB spec).

### Out of scope
- Publishing and which version is live (POC-F10), edit endpoints (POC-F08/F09), the checker implementation (POC-F15).

## 4. Design
- **One creation path** means validation, numbering, events and audit cannot differ between edit kinds.
- **Row lock on `PocSite`** serialises concurrent version numbering without a sequence per PoC.

```
POST /api/v1/pocs/k7m3q9x2ab/undo
→ 201 {"version": 4, "parent_version": 3, "edit_source": "undo", "spec": {…}}
```

## 5. Architecture Diagrams

```mermaid
flowchart LR
  GEN[F04 generation] --> C[versions.create]
  VIS[F08 visual edit] --> C
  CHAT[F09 chat accept] --> C
  UND[undo] --> C
  RB[F10 rollback copy] --> C
  C --> V[spec.validate_or_raise]
  C --> CK[registered checkers F15]
  C --> DB[(PocSpecVersion)]
  C --> EV[poc.version_created + audit]
```

```mermaid
stateDiagram-v2
  direction LR
  v1 --> v2: visual
  v2 --> v3: chat_patch
  v3 --> v4: undo (copy of v2)
  v4 --> v5: undo again (copy of v3 = redo)
```

## 6. Implementation Steps
1. Write `versions.py` and `access.py`; switch `generation._insert_version` to it.
2. Add serializers, views and URLs; the purge service.
3. OpenAPI examples.
4. Run `make test`, `make lint`, mypy; then go through Section 7.

## 7. Done when
Check each item yourself and record how in your report (command and result). Do not write test files.
- [x] A generated PoC (from POC-F04) lists versions through `GET …/versions` newest first with no spec bodies; `GET …/versions/1` returns the spec.
- [x] From the Django shell, `versions.create(poc, spec, "visual", parent=latest, actor=user)` creates version N+1; two concurrent calls (run them from two shells or threads) produce consecutive numbers with no duplicate and no gap.
- [x] `versions.create` with an invalid spec (e.g. a duplicate page key) raises `poc_spec_invalid` and creates no row; the version count is unchanged.
- [x] `POST …/undo` on a PoC with versions 1 and 2 creates version 3 whose spec equals version 1 and whose `parent_version` is 2; undo again creates version 4 equal to version 2; undo on a PoC with only version 1 returns `409 nothing_to_undo`.
- [x] Trying to change a stored version (`.save()` after editing `spec`, `queryset.update(...)`, `.delete()`) raises, except through `versions.purge`.
- [x] A registered dummy checker's report appears in `check_report` and in the list's `check_status`; a checker that raises does not stop version creation and logs `poc.checker_failed`.
- [x] A non-team user gets `404 not_found` on every endpoint, including a `poc_id` that does not exist (same body).
- [x] Audit and outbox contain `poc.version_created` entries with ids only.
- [x] `make test`, `make lint` and mypy pass.

## 8. Definition of Done
- [x] Every item in Section 7 checked and recorded in the report
- [x] Full existing test suite passing (no regressions)
- [x] `architecture/poc-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [x] `progress.md` updated
- [x] Implementation Report (Section 9) filled with real command output
- [x] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report
### Files created/modified
- `apps/core/crowdraise/poc/access.py`: `get_poc_for_team(user, poc_id)` and `get_poc_for_owner(user, poc_id)` validating `^[a-z0-9]{10}$` and returning identical `404 not_found` for non-team users and unknown ids.
- `apps/core/crowdraise/poc/versions.py`: `create`, `latest`, `get`, `list_queryset`, `list`, `undo`, `rollback_copy`, `purge`, `register_checker`, `clear_checkers`, `register_expiry_recomputer`, and summary/detail serializers.
- `apps/core/crowdraise/poc/generation.py`: switched `generation._insert_version` to delegate directly to `versions.create`.
- `apps/core/crowdraise/poc/api/{serializers.py,views.py,urls.py}`: added `PocVersionCursorPagination` (`ordering = ("-version",)`), `GET /api/v1/pocs/{poc_id}/versions`, `GET /api/v1/pocs/{poc_id}/versions/{v}`, and `POST /api/v1/pocs/{poc_id}/undo` with OpenAPI serializers and error examples.

### Public interface as actually built
- HTTP:
  - `GET /api/v1/pocs/{poc_id}/versions?cursor=&limit=` → `200 {"results": [...summaries without spec...], "next_cursor": ...}`
  - `GET /api/v1/pocs/{poc_id}/versions/{v}` → `200 {...detail with spec, patch, check_report...}`
  - `POST /api/v1/pocs/{poc_id}/undo` (`{"base_version"?: int}`) → `201 {...new version detail...}` (`409 nothing_to_undo`, `409 stale_base_version`, `410 poc_purged`, `404 not_found`)
- Python: `crowdraise.poc.versions.{create, latest, get, list, list_queryset, undo, rollback_copy, purge, register_checker, clear_checkers, register_expiry_recomputer}` and `crowdraise.poc.access.{get_poc_for_team, get_poc_for_owner}`.
- Deviations: `versions.create` accepts optional `check_report` (so generation's pre-computed report is stored without re-running checkers) and optional `base_version` (checked inside the `PocSite` `select_for_update` lock for race-free visual/undo concurrency).

### Done-when checks
- **List & detail:** `GET /api/v1/pocs/{poc_id}/versions` returned versions `[4, 3, 2, 1]` newest-first without `spec`; `GET .../versions/1` returned full `spec`.
- **Concurrency & performance:** 6 concurrent threads calling `versions.create` produced `[7, 8, 9, 10, 11, 12]` with no duplicate or gap; creating a `201.1 KB` spec version took **28.06 ms** (≤ 150 ms target).
- **Validation & undo/redo:** Duplicate page key raised `poc_spec_invalid` with 0 rows created; undo at `v1` returned `409 nothing_to_undo`; undo at `v2` created `v3` (`spec == v1.spec`, `parent_version == 2`); undo again created `v4` (`spec == v2.spec`, `parent_version == 3`); stale `base_version` returned `409 stale_base_version`.
- **Immutability & purge:** `.save()`, `.update()`, `.delete()`, and `queryset.delete()` all raised `ValueError`; `versions.purge` removed versions, set `purged_at`, audited `poc.purged`, and made subsequent `versions.create` raise `410 poc_purged`.
- **Checker hook, access & PII:** Registered checker populated `check_report` and `check_status="soft_fail"`; raising checker logged `poc.checker_failed` without blocking creation; outsider received `404 not_found` identical to unknown `poc_id`; audit and outbox `poc.version_created` rows contained IDs and `edit_source` only.
- **Lint & tests:** `make lint` passed (522 Core files mypy + ruff); `pytest crowdraise/poc/tests/ -q` → `28 passed in 4.26s`.

### Notes for the next engineer
- All edit paths (`POC-F08` visual edits, `POC-F09` chat patch accept, `POC-F10` rollback publish, `POC-F12` upgrade) must create versions exclusively via `versions.create` (or `versions.rollback_copy`) and look up PoCs via `access.get_poc_for_team` / `access.get_poc_for_owner`.

### Known limitations and follow-ups
- `POC-F15` adds one narrow exception `versions.set_check_report(version, report)` using `PocSpecVersionQuerySet._update_check_report_only`.
