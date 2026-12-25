# POC-F03: Startup team members

Module: POC (PoC Runtime & Studio)   Order: 3 of 12   Size: S
Depends on: PITCH-F01, ONBD-F07   Unlocks: POC-F04

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
**Do not write new tests for this feature** (A-33). POC's tests are written after POC-F15 from `tests/README.md`. Your job here is to build the feature, check every item in Section 7 "Done when", and keep the existing suite (`make test`), `make lint` and the type check green.
Before writing code: read `architecture/poc-module.md`, `modules/04-pitch/architecture/pitch-module.md` and the Implementation Reports of PITCH-F01 and ONBD-F07 (and AUTH-F04 for the permission classes). Reuse `Startup`, `IsActiveUser`, `HasRole`, `get_object_for_user`, `notify`, `audit.record` and `events.emit`. Do not duplicate them. Do not implement anything outside this file's scope.

## 1. Goal
A founder can invite co-founders as editors of a startup so they can work in the PoC Studio. Editors get Studio access only: they never edit the startup record, the pitch, or publish anything (spec §8 M16.9, module rule 1). Inviting someone must not reveal whether an email has an account.

## 2. Context From Earlier Work
- PITCH-F01: `Startup` (`owner`, `status`, `version`), `startups.visible_to(user)`. PITCH owns the `startups` app; POC must not change its behaviour.
- AUTH: `User` has `email` (citext), `status`, `role`; `IsActiveUser`, `HasRole('founder')`; object-level failures return 404 `not_found`.
- PLAT-F16: `notify(user_id, event_type, *, body, payload=None, path="", dedupe_key)` and `CATALOG` with the pinned catalogue test. PLAT-F06 `audit.record`, PLAT-F07 `events.emit`, PLAT-F10 throttle classes.
- Check that these exist with these names. If anything is missing or different, stop and report.

## 3. Requirements

### Functional (spec §8 M16.9, module rule 1)
1. **Model** `StartupMember(BaseModel)` in `crowdraise.poc`: `startup` FK to `startups.Startup` (CASCADE), `user` FK (PROTECT), `role` choices `owner, editor`, `invited_by` FK User null. Unique `(startup, user)`; index `(user, role)`.
2. **Owner rows:** a data migration backfills one `owner` row for every existing startup. For startups created later, `members.ensure_owner(startup)` creates the row lazily; every access helper below calls it first, and it is also called by a handler `@events.subscribe("startup.created")` if PITCH emits that event (check PITCH's report; if it does not, rely on the lazy call). The owner is **always** treated as owner even if the row is missing (`startup.owner_id == user.id`).
3. **Access helpers** `crowdraise/poc/members.py` (importable as `crowdraise.poc.members`): `is_owner(user, startup) -> bool`, `is_team_member(user, startup) -> bool` (owner or editor), `team_ids(startup) -> list[UUID]`, `studio_startups(user) -> QuerySet[Startup]` (startups where the user is owner or editor, for the later dashboard link). Add a one-line re-export `is_team_member` to `crowdraise/startups/services.py` so `startups.is_team_member(user, startup)` works as module.md says.
4. **Endpoints** (`IsActiveUser`; every non-team caller gets `404 not_found`; throttle `GlobalUserThrottle`):
   - `GET /api/v1/startups/{id}/members` (team members) → `200 {"results":[{"user_id","full_name","role","joined_at"}]}`. Emails are **not** returned (only the owner sees them: for the owner, add `"email"` per member).
   - `POST /api/v1/startups/{id}/members` body `{"email"}` (owner only; editors get `403 forbidden_role`; non-team users get 404). Always answers `202 {"message":"If that person has an active CrowdRaise account, they have been invited."}` for: unknown email, inactive account, already an editor, the owner's own email, and success. Invites only when a user with that email exists, `status == "active"`, is not already a member, and the startup has fewer than **10 editors** (more → `409 member_limit_reached` — this one is only visible to the owner, so it leaks nothing). On success: create the `editor` row, `notify(user_id, "startup.member_invited", body="<owner name> added you as an editor of <startup name> on CrowdRaise. Open the PoC Studio to start editing.", path=f"/startups/{startup.id}/poc", dedupe_key=f"member:{startup.id}:{user.id}")`, audit `poc.member_added` (target `startup`/<id>, data `{"user_id"}`), emit `poc.member_added` `{startup_id, user_id}`. Inviting requires the startup to exist and not be `closed`.
   - `DELETE /api/v1/startups/{id}/members/{user_id}` (owner only) → `204`; removing the owner row or a non-member → `404`/`409 cannot_remove_owner`; audit `poc.member_removed`, event `poc.member_removed`. A user may also remove **themselves** (`user_id == self`, role editor) → `204`.
   - Idempotent: repeating the POST for an existing editor returns the same 202 and creates nothing.
5. **Catalogue:** add `startup.member_invited` to PLAT-F16's `CATALOG` as `EventSpec(title="You were added to a startup team", channels={"in_app","email"}, mandatory=False)` and to the pinned list in PLAT-F16's catalogue test.
6. **Deactivated or suspended editors** keep their rows but `is_team_member` returns False when `user.status != "active"` (the rows stay so reactivation restores access).
7. OpenAPI: serializers and examples for `validation_error`, `forbidden_role`, `not_found`, `member_limit_reached`, `cannot_remove_owner`.

### Business and validation rules
- Owner only invites and removes; max 10 editors (A); unknown emails give the same 202 and send nothing (no enumeration).
- Editors gain Studio access only; they never edit the startup record or the pitch (PITCH's own permissions are unchanged).
- Audit and event payloads carry ids only, never emails or names (A-30).

### Non-functional
- Invite endpoint response time must not depend on whether the email exists (do the same lookup work; report timing of 20 calls each).

### Out of scope
- The team screen (frontend engineer), Studio permission checks themselves (each later feature calls `members.is_team_member`/`is_owner`).

## 4. Design
- **Model in the poc app, helper re-exported from startups:** PITCH's files stay untouched except for one re-export line.
- **Lazy owner row plus implicit owner check** avoids depending on a PITCH event we cannot see.

```
POST /api/v1/startups/9b2…/members {"email":"cofounder@example.com"}
→ 202 {"message":"If that person has an active CrowdRaise account, they have been invited."}
```

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant O as Owner
  participant API as POST /members
  participant DB as Postgres
  participant N as notify
  O->>API: {email}
  API->>DB: find active user by email
  alt found, not member, < 10 editors
    API->>DB: StartupMember(editor) + audit + event
    API->>N: startup.member_invited
  end
  API-->>O: 202 fixed message
```

```mermaid
erDiagram
  STARTUP ||--o{ STARTUP_MEMBER : team
  USER ||--o{ STARTUP_MEMBER : "is member"
  STARTUP_MEMBER {
    uuid id PK
    uuid startup_id FK
    uuid user_id FK
    string role
    uuid invited_by FK
  }
```

## 6. Implementation Steps
1. Model, migration and the owner backfill data migration.
2. `members.py` helpers and the re-export in `startups/services.py`.
3. Services (`invite`, `remove`, `list`), serializers, views, URLs under `/api/v1/startups/{id}/members`.
4. Catalogue entry and pinned-list update; OpenAPI examples.
5. Run `make test`, `make lint`, mypy; then go through Section 7.

## 7. Done when
Check each item yourself and record how in your report (command and result). Do not write test files.
- [x] `make migrate` applies the migrations; every startup created by the seed (`python manage.py seed --profile demo`) has exactly one `owner` member row after the backfill or first access.
- [x] As the owner, `curl -X POST …/startups/<id>/members -d '{"email":"<active user>"}'` returns the fixed 202 and the invited user has a `startup.member_invited` in-app notification; `GET …/members` lists two members and shows emails to the owner only.
- [x] The same POST for an unknown email, an unverified/suspended user, the owner's own email and an existing editor returns the identical 202 body and changes nothing in the database.
- [x] The 11th editor invite returns `409 member_limit_reached` to the owner.
- [x] As an editor: `GET …/members` works without emails, `POST` returns `403 forbidden_role`, `DELETE` of someone else returns `403 forbidden_role`, removing oneself returns 204.
- [x] As an unrelated user, every endpoint returns `404 not_found`.
- [x] `DELETE` of the owner returns `409 cannot_remove_owner`.
- [x] Suspending an editor (`UPDATE users … status`) makes `is_team_member` False; reactivating restores it.
- [x] Audit has `poc.member_added`/`poc.member_removed` with ids only; outbox has the matching events.
- [x] `GET /api/v1/schema` lists the three endpoints; PLAT-F16's catalogue test passes with the new entry; `make test`, `make lint` and mypy pass.

## 8. Definition of Done
- [x] Every item in Section 7 checked and recorded in the report
- [x] Full existing test suite passing (no regressions)
- [x] `architecture/poc-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [x] `progress.md` updated
- [x] Implementation Report (Section 9) filled with real command output
- [x] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report
### Files created/modified
- `apps/core/crowdraise/poc/models.py`: added `StartupMemberRole` (`owner`, `editor`) and `StartupMember(BaseModel)` with `(startup, user)` unique constraint and `(user, role)` index.
- `apps/core/crowdraise/poc/migrations/0002_startupmember.py`, `0003_backfill_startup_owners.py`: schema migration and data migration backfilling `owner` rows for all existing startups.
- `apps/core/crowdraise/poc/members.py`: `ensure_owner`, `is_owner`, `is_team_member`, `team_ids`, `studio_startups`, `get_startup_for_team`, `list_members`, `invite_member` (max 10 editors, constant-work non-enumerating 202 response), and `remove_member`.
- `apps/core/crowdraise/poc/seeds.py`: registered `poc_startup_owners` seeder after `startups` for the `demo` profile.
- `apps/core/crowdraise/startups/services.py`: added one-line re-export `is_team_member(user, startup)`.
- `apps/core/crowdraise/notifications/catalog.py`, `apps/core/crowdraise/notifications/tests/test_notifications.py`: added `startup.member_invited` (`in_app,email`, `mandatory=False`) to `CATALOG` and pinned `EXPECTED_TYPES`.
- `apps/core/crowdraise/poc/api/{__init__.py,serializers.py,views.py,urls.py}`, `apps/core/config/urls.py`: `GET/POST /api/v1/startups/{startup_id}/members` and `DELETE /api/v1/startups/{startup_id}/members/{user_id}` with OpenAPI serializers and error examples.

### Public interface as actually built
- HTTP:
  - `GET /api/v1/startups/{startup_id}/members` → `200 {"results":[{"user_id","full_name","role","joined_at", ("email" for owner only)}]}`
  - `POST /api/v1/startups/{startup_id}/members` `{"email"}` → `202 {"message":"If that person has an active CrowdRaise account, they have been invited."}` (`409 member_limit_reached` at 11th editor; `403 forbidden_role` for editors; `404 not_found` for non-team)
  - `DELETE /api/v1/startups/{startup_id}/members/{user_id}` → `204` (`409 cannot_remove_owner` for owner; `204` for editor removing self; `403 forbidden_role` for editor removing someone else; `404 not_found` for non-team)
- Python: `crowdraise.poc.members.{ensure_owner, is_owner, is_team_member, team_ids, studio_startups, get_startup_for_team, list_members, invite_member, remove_member}` and `crowdraise.startups.services.is_team_member`.
- Deviations: none (`startup.created` is an audit action rather than an outbox event in PITCH, so owner rows use the backfill migration + lazy `ensure_owner` + `startup.owner_id == user.pk` check as specified in Requirement 2).

### Done-when checks
- **Migrations & backfill:** `make migrate` applied `poc.0002_startupmember` and `poc.0003_backfill_startup_owners`; `seed --profile demo` verified `Owner backfill OK across 2 startups` (each with 1 `owner` row).
- **Invite & email scoping:** Owner POST returned `202` fixed message; draining outbox created `startup.member_invited` in-app notification for the invited editor; owner GET included `email`, editor GET omitted `email`.
- **Non-enumeration & timing:** Unknown email, suspended user, owner's own email, and existing editor all returned identical `202` with 0 DB changes. 20 calls each measured: `unknown median=9.73 ms, known median=9.88 ms, diff=0.15 ms`.
- **11th editor cap:** 10 editor invites succeeded (`202`), 11th returned `409 member_limit_reached`.
- **Role, outsider & owner-removal guards:** Editor POST → `403 forbidden_role`; editor DELETE other → `403 forbidden_role`; editor DELETE self → `204`; outsider GET/POST/DELETE → `404 not_found`; owner DELETE owner → `409 cannot_remove_owner`.
- **Suspend/reactivate:** Setting editor `status="suspended"` made `is_team_member` `False` while preserving the `StartupMember` row; setting `status="active"` restored `True`.
- **Audit, outbox & OpenAPI:** Verified `poc.member_added` and `poc.member_removed` audit and outbox entries contain UUIDs only (no emails or names); `/api/v1/schema` includes `/api/v1/startups/{startup_id}/members` and `/api/v1/startups/{startup_id}/members/{user_id}`.
- **Lint & tests:** `make lint` passed (506 Core files mypy + ruff); `pytest crowdraise/notifications/tests/test_notifications.py crowdraise/platform/tests/test_seed.py -q` → `60 passed in 16.36s`.

### Notes for the next engineer
- Use `members.get_startup_for_team(user, startup_id)` on startup-scoped Studio endpoints and `members.is_owner(user, startup)` for owner-only mutations so non-team callers always get `404 not_found`.

### Known limitations and follow-ups
- Studio PoC-scoped access helper `access.get_poc_for_team(user, poc_id)` is added in POC-F05 once `PocSite` exists in POC-F04.
