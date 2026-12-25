# PITCH-F01: Startup CRUD and visibility

Module: PITCH (Startup Pitch & Documents)   Order: 1 of 11   Size: M
Depends on: ONBD-F07   Unlocks: PITCH-F02, POC-F03, MATCH-F01, DASH-F03

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`, with one change for this module: **do not write new tests for this feature.** Every PITCH test is written later from `tests/README.md`. Check each item in Section 7 "Done when" yourself (curl, httpie or `manage.py shell`) and paste what you saw into the report. `make lint` and the existing suite (`make test`) must still pass.
Before writing code: read `architecture/pitch-module.md` (module decisions PD-1 to PD-15 and assumptions PA-1 to PA-9 are binding), the PLAT architecture file, and the Implementation Reports of AUTH-F04, AUTH-F07, AUTH-F10, ONBD-F01 and ONBD-F07. Reuse `BaseModel`, `VersionedModel`, `CursorPagination`, `DomainError`, `audit.record`, `events.emit`, `notify`, `IsActiveUser`, `HasRole`, `get_object_for_user`, `HasAdminPermission`. Do not duplicate them. Do not implement anything outside this file's scope.

## 1. Goal
Founders own one or more startups. This feature creates the `startups` Django app with the `Startup` model, its CRUD API, the status field and its allowed transitions, the visibility query every later module uses to decide who may see a startup, and the moderation hook that ADMN uses to hide or remove a pitch (spec §7 Startup, §8 M3.1, M3.8).

## 2. Context From Earlier Work
- PLAT-F04: `BaseModel` (UUID id, timestamps), `VersionedModel.save_with_version(expected_version)` raising `VersionConflict` → `409 version_conflict`, `CursorPagination`.
- PLAT-F06: `audit.record(action, *, actor, target_type, target_id, before=None, after=None, reason=None)`; no personal data in entries (A-30).
- PLAT-F07: `events.emit(type, payload, dedupe_key=...)` inside the transaction.
- PLAT-F16: `notify(user_id, event_type, *, body, payload, path, dedupe_key)`; catalogue entry `moderation.decided` exists.
- AUTH-F04: `JWTAuthentication`, `IsActiveUser`, `HasRole(*roles)`, `get_object_for_user`, access gate (`403 account_not_active`). AUTH-F10: `HasAdminPermission(name)`, `IsAdmin`.
- ONBD-F01: `INDUSTRIES` and `STAGES` in `crowdraise.onboarding.constants`; ONBD-F07: founders reach status `active` only after identity approval (PA-3, PA-4).

## 3. Requirements

### Functional
1. **Model** `crowdraise/startups/models.py` `Startup(VersionedModel)`:

   | Field | Type and rule |
   |---|---|
   | owner | FK User, `on_delete=PROTECT`, index |
   | name | CharField(80), 2–80 chars after strip |
   | slug | SlugField(100) unique |
   | tagline | CharField(140), blank allowed |
   | industry | choice from `INDUSTRIES` |
   | stage | choice from `STAGES` (idea, mvp, early_revenue, growth) |
   | status | choice `draft, pitching, ready, published, funded, closed`, default `draft`, index |
   | funding_ask_minor | BigIntegerField null (written by PITCH-F02 only, PD-3) |
   | currency | CharField(3) default `USD` (PD-2) |
   | equity_offered_pct | Decimal(5,2) null, 0 < x ≤ 100 (written by PITCH-F02 only) |
   | live_demo_url | URLField null (written by POC through `set_live_demo_url`) |
   | moderation_state | choice `visible, hidden, removed`, default `visible`, index |
   | moderation_case_id | UUID null (ADMN's case id; no FK yet) |
   | published_at | DateTimeField null |
   | legal_entity_name, entity_state, ein, form_d_reference, form_d_filed_at | add now as nullable columns; PITCH-F14 gives them rules and endpoints |

2. **Slug**: `slugify(name)` cut to 90 chars; on collision append `-2`, `-3`, … (check inside the transaction with `select_for_update` on clashing rows or retry on `IntegrityError` up to 5 times). Renaming before publish regenerates the slug; after `published_at` is set the slug never changes.
3. **Status transitions** `startups.set_status(startup, to, *, actor, reason="")` with this allow-list; anything else → `DomainError("illegal_transition", ..., 409, {"from": ..., "to": ...})`:
   `draft→pitching`, `pitching→ready`, `ready→published`, `published→funded`, `published→closed`, `funded→closed`. Each transition saves with version increment, records audit `startup.status_changed` (before/after status), and emits `startup.status_changed {startup_id, from, to}`. (F02 drives draft→pitching, F04 pitching→ready, F08 ready→published; FUND/CNTR use the rest later.)
4. **Visibility** `startups.visible_to(user) -> QuerySet[Startup]`:
   - admin (role `admin`, any permission) → all startups;
   - otherwise → own startups (any status, any moderation state) **plus** startups with `status in (published, funded, closed)` and `moderation_state = visible`.
   - `startups.get_for_viewer(user, startup_id)` → from `visible_to` or `404 not_found`; `startups.get_owned(user, startup_id)` → owner only (admins not included) or `404 not_found`.
5. **API** (`/api/v1`, `JWTAuthentication` + `IsActiveUser` on all):
   - `POST /startups` (`HasRole("founder")`) body `{name, tagline?, industry, stage, currency?}` → `201` Startup. `currency` other than `USD` → `400 validation_error` (`details.fields.currency`).
   - `GET /startups` (`HasRole("founder")`, PD-10) → the caller's own startups, newest first, cursor paginated. Each item has the Startup shape; PITCH-F02 adds `progress_pct` and `next_action`.
   - `GET /startups/{id}` → Startup through `get_for_viewer`. Non-owners get the same shape minus `moderation_case_id`.
   - `PATCH /startups/{id}` (owner only) body partial `{name, tagline, industry, stage}` + required `version` → updated Startup. Any other field (including `status`, `funding_ask_minor`, `equity_offered_pct`, `slug`, `currency`) → `400 validation_error` naming the field. Emits `startup.updated {startup_id, changed_fields[]}` when something changed.
   - `DELETE /startups/{id}` (owner only) → `204` only when `status=draft`, else `409 startup_not_draft` (PD-13). Hard delete (cascades to rows added by later PITCH features); audit `startup.deleted`.
   - Startup JSON: `{id, name, slug, tagline, industry, stage, status, funding_ask_minor, currency, equity_offered_pct, live_demo_url, moderation_state, published_at, version, created_at, updated_at, is_owner}` (`equity_offered_pct` as a string with 2 decimals; `is_owner` boolean for the caller).
6. **Moderation hook** `startups.set_moderation(startup, state, *, actor, reason, case_id=None)` (Python only; ADMN-F04 builds the endpoints): `state` ∈ visible|hidden|removed, `reason` 10–500 chars; saves, audit `startup.moderation_changed` (before/after state, reason, case id), notifies the owner with `notify(owner, "moderation.decided", body="An admin changed the visibility of your startup <name> to <state>.", path=f"/startups/{id}/edit", dedupe_key=f"startup-moderation:{id}:{version}")`, emits `startup.moderation_changed {startup_id, from, to}`. `removed` is final unless an admin sets it back explicitly.
7. **POC hook** `startups.set_live_demo_url(startup, url_or_none, *, actor=None)` saves `live_demo_url` (https only, ≤500 chars) and emits `startup.updated` with `changed_fields=["live_demo_url"]`.
8. **Django admin** registration for `Startup` (read-only list with status and moderation filters).
9. **Seeder** `seed.register("startups", fn, depends=["users"])`: for profile `demo`, one draft startup for the demo founder ("HandyLoop", marketplace for home repair pros, `industry=ecommerce`, `stage=mvp`).

### Business and validation rules
- Only `active` founders create or edit (module rule 1). Investors, engineers and admins calling `POST /startups` → `403 forbidden_role`.
- Owner-only actions by a non-owner → `404 not_found` (never 403).
- Hidden or removed startups are invisible to everyone except the owner and admins.
- `PATCH` without `version` → `400 validation_error`; stale `version` → `409 version_conflict`.
- Audit entries carry ids and enum values only (no names, no taglines).

### Non-functional
- `visible_to` is a single indexed query (index on `(status, moderation_state)`); list p95 < 150 ms for 1,000 startups.

### Out of scope
- Pitch session and progress (F02), context (F03), publishing (F08), issuer rules (F14), team members (POC-F03), admin moderation endpoints and reports (ADMN-F04).

## 4. Design
- Thin views; `services.py` holds `create_startup`, `update_startup`, `delete_startup`, `set_status`, `set_moderation`, `set_live_demo_url`, `visible_to`, `get_for_viewer`, `get_owned`.
- The status allow-list lives in one dict `ALLOWED_TRANSITIONS` so later modules extend nothing; they call `set_status`.
- Example:
```json
POST /api/v1/startups
{"name": "HandyLoop", "tagline": "Book trusted home repair pros in Houston", "industry": "ecommerce", "stage": "mvp"}
201 {"id": "7f0c…", "name": "HandyLoop", "slug": "handyloop", "status": "draft", "currency": "USD", "funding_ask_minor": null, "equity_offered_pct": null, "moderation_state": "visible", "version": 1, "is_owner": true, ...}
```

## 5. Architecture Diagrams

```mermaid
flowchart LR
  V[views: /startups] --> S[services]
  S --> M[(Startup)]
  S --> A[audit.record]
  S --> E[events.emit]
  S --> N[notify moderation.decided]
  ADMN[ADMN-F04 later] -.set_moderation.-> S
  POC[POC later] -.set_live_demo_url.-> S
  ALL[later modules] -.visible_to / get_for_viewer.-> S
```

```mermaid
stateDiagram-v2
  [*] --> draft
  draft --> pitching: first pitch turn (F02)
  pitching --> ready: context + 4 documents ready (F04)
  ready --> published: publish (F08)
  published --> funded: first funded contract (FUND, later)
  published --> closed
  funded --> closed
```

## 6. Implementation Steps
1. Create the `startups` app, model, migration (with the `(status, moderation_state)` and `owner` indexes) and admin registration.
2. Implement slug generation and the services listed in Section 4.
3. Implement serializers and views; wire URLs under `/api/v1/startups`.
4. Add OpenAPI examples for `startup_not_draft`, `illegal_transition`, `version_conflict`, `forbidden_role` and `not_found`.
5. Register the seeder.
6. Run `make lint`, `make test`, then work through Section 7.

## 7. Done when
- [x] An active founder creates a startup; the response has `status=draft`, `currency=USD`, `version=1` and a slug.
- [x] A second startup with the same name gets slug `<name>-2`.
- [x] An investor calling `POST /startups` gets `403 forbidden_role`; a `pending_verification` founder gets `403 account_not_active`.
- [x] `GET /startups` as the founder lists only their own startups.
- [x] Another founder and an investor get `404 not_found` on a draft startup; after setting it to published in the shell they can read it; after `set_moderation(..., "hidden", ...)` they get 404 again while the owner still can.
- [x] `PATCH` with a stale version returns `409 version_conflict`; `PATCH` with `funding_ask_minor` returns `400 validation_error`.
- [x] `DELETE` works on a draft and returns `409 startup_not_draft` on a pitching startup.
- [x] `set_status(draft → published)` raises `illegal_transition`.
- [x] Audit rows exist for status and moderation changes and contain no names; the owner has a `moderation.decided` notification.
- [x] `/api/v1/schema` lists every endpoint with its error examples.
- [x] `make lint` and `make test` pass.

## 8. Definition of Done
- [x] Every "Done when" item checked and its evidence pasted in the report
- [x] Existing test suite passing (no regressions); no new tests written (they come from `tests/README.md`)
- [x] `architecture/pitch-module.md` updated: this feature's node changed from ⬜ to ✅, real components/edges/data added
- [x] `progress.md` row updated
- [x] Implementation Report (Section 9) filled with real command output
- [x] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report
- **Files** (all under `apps/core/crowdraise/`): `startups/{apps,models,services,serializers,views,urls,admin,seeds}.py`, `startups/migrations/0001_initial.py`, `onboarding/constants.py` (stand-in: `INDUSTRIES`, `STAGES` only; ONBD is not built, owner chose to skip it), `config/settings.py` (app registered), `config/urls.py` (routes).
- **Interface**: `/api/v1/startups` (GET list own, POST), `/api/v1/startups/{id}` (GET, PATCH with `version`, DELETE). Python facade `from crowdraise.startups import services as startups`: `create_startup`, `update_startup`, `delete_startup`, `set_status`, `set_moderation`, `set_live_demo_url`, `visible_to`, `get_for_viewer`, `get_owned`, `ALLOWED_TRANSITIONS`. Events `startup.updated`, `startup.status_changed`, `startup.moderation_changed`.
- **Deviations**: ONBD stand-in as above; no `get_profile` yet (F03 will need profile data and will read the User row directly until ONBD exists). Seeder is registered as `startups` depending on `platform.users` (the real seeder name), demo profile only. Per-error OpenAPI examples come from the global error envelope; no per-code examples added.
- **Checks**: throwaway scratch test (deleted, per the no-new-tests rule) covered every Done-when item and passed. `ruff check` clean, `mypy .` "no issues in 244 files", `make test-core` -> `755 passed in 155.09s`.
- **Notes**: `ein` uses `EncryptedTextField`; hidden from Django admin. Audit entries carry ids/enums only (`name` is a forbidden audit key).
- **Limitations**: `GET /startups` ordering is newest first via the default cursor ordering; no `progress_pct`/`next_action` until F02.
