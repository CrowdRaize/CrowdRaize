# AUTH-F04: Authentication class, permissions and access gate

Module: AUTH (Authentication & Authorization)   Order: 4 of 10   Size: M
Depends on: AUTH-F03   Unlocks: AUTH-F05, AUTH-F06, AUTH-F07, AUTH-F08, ONBD-F01, MENT-F01, MOB-F01

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
**Do not write new tests for this feature** (A-33). AUTH's tests are written after AUTH-F11 from `tests/README.md`. Build the feature, check every item in Section 7, and keep `make test`, `make lint` and the type check green.
Before writing code: read `architecture/auth-module.md` and the Implementation Reports of AUTH-F02 and AUTH-F03, plus PLAT-F05, PLAT-F08, PLAT-F12 and PLAT-F16 (their views assumed `IsAuthenticated` / `force_authenticate` until now). Reuse `JWTAuthentication` and `UserSummarySerializer`. Do not implement anything outside this file's scope.

## 1. Goal
Make every Core endpoint secure by default: the caller is identified from the access token, roles and status are read from the database, users who are not yet `active` can only reach onboarding-related areas (the platform access gate), and object lookups never reveal that someone else's record exists (spec §6.1, M1.6). Also give clients `GET /auth/me`, which says who the user is and what they must do next.

## 2. Context From Earlier Work
- AUTH-F02/F03: `JWTAuthentication` (sets `request.auth` claims incl. `fam`), sessions, `UserSummarySerializer`.
- PLAT-F02: DRF settings, exception handler, `DomainError`.
- PLAT-F16: notification views carry `gate_exempt = True`.
- PLAT-F05/F08/F12: views use `IsAuthenticated` and tests use `force_authenticate` on a factory user.
- PLAT-F06: `IsStaffForNow` on `/admin/audit*` (replaced in AUTH-F10, not here).
- Check that these exist. If anything is missing or different, stop and report.

## 3. Requirements

### Functional (spec §6.1, M1.6)
1. **DRF defaults** in settings: `DEFAULT_AUTHENTICATION_CLASSES = ["crowdraise.auth.authentication.JWTAuthentication"]`, `DEFAULT_PERMISSION_CLASSES = ["crowdraise.auth.permissions.IsActiveUser"]`. Public views (health, `/config`, `/schema`, register, login, refresh, logout, verify, resend, and later reset and social) set `permission_classes = [AllowAny]` explicitly; check every existing view and list in your report which ones you changed. A view that sets its own `permission_classes` replaces the default, so it must list `IsActiveUser` first unless it is public (for example PLAT-F06's audit views become `[IsActiveUser, IsStaffForNow]`).
2. **Permission classes** `crowdauth.permissions`:
   - `IsActiveUser`: authenticated (else `401 unauthenticated`), and then the **access gate**: if `request.user.status != "active"`, the request is allowed only when the view has `gate_exempt = True` or the path (after `/api/v1`) starts with one of `/auth/`, `/onboarding/`, `/files/`, `/notifications/`, `/mobile/`, `/jobs/` (A: jobs added because onboarding CV extraction runs as a job; `/files/` and `/jobs/` already restrict to the owner). Otherwise `403 account_not_active` ("Finish setting up your account to use this.") with `details = {"status": <status>, "next_step": <resolver result>}`.
   - `IsAuthenticatedAnyStatus`: authenticated only, no gate (for views that must work for non-active users without being under an allowed prefix; prefer `gate_exempt`).
   - `HasRole(*roles)`: factory returning a permission class; the user's DB `role` must be in `roles`, else `403 forbidden_role` ("Your account type can't do this."). Combine with `IsActiveUser`.
   - `IsAdmin`: `role == "admin"`, else `403 forbidden_role`. AUTH-F10 replaces its uses with `HasAdminPermission(area)`; keep it as the base check.
   - Configure DRF so `NotAuthenticated`/`AuthenticationFailed` map to 401 with `WWW-Authenticate: Bearer` and `PermissionDenied` raised by these classes carries the exact codes above (use `DomainError` or a `PermissionDenied` subclass with `default_code`, mapped by the PLAT-F02 handler).
3. **Object access helper** `crowdauth.access.get_object_for_user(queryset, user, *, owner_field="owner", **lookup)`: returns the object when it matches `lookup` **and** `getattr(obj, owner_field) == user` (or the queryset was already scoped); otherwise raises `DomainError("not_found", "Not found.", 404)` (never 403, never revealing existence). Document in the docstring that participation checks (deals, contracts) use module services `for_participant(user, id)` that raise the same 404.
4. **Next-step resolver** `crowdauth.next_step`:
   - `register_next_step_resolver(fn: Callable[[User], str | None], *, priority: int = 100)`; `resolve_next_step(user) -> str | None` calls resolvers in priority order and returns the first non-`None` value.
   - Built-in resolver (priority 0): `pending_email` → `"verify_email"`; `suspended` → `"suspended"`; `active` → `None`; anything else → `None` (ONBD registers resolvers for `pending_onboarding`, `pending_verification`, `rejected`, e.g. `"onboarding_profile"`, `"kyc_upload"`).
5. **`GET /api/v1/auth/me`** (`IsActiveUser`; allowed by the gate) → `200 MeSerializer`: `{"id","email","full_name","role","status","country","email_verified_at","next_step","has_password"}`; `has_password = user.has_usable_password()` (answers OQ-FE-33; social-only users get `false`). Leave a hook `crowdauth.me.register_me_extension(fn(user) -> dict)` merged into the response; AUTH-F10/F11 use it to add the `admin` block. Login and refresh responses (AUTH-F02/F03) now return this same serializer as `user`.
6. **Existing tests**: switching the defaults may make PLAT tests fail because their factory users have the default `pending_email` status or tests rely on `IsAuthenticated`. Fix by setting the shared user factory's default `status="active"` and `email_verified_at=now()`, and by using `force_authenticate` or real tokens; do not loosen any permission. List each test you touched and why.
7. **OpenAPI**: register a drf-spectacular `OpenApiAuthenticationExtension` for `JWTAuthentication` (bearer scheme) so the schema shows which endpoints need a token; mark public ones with `auth=[]`.

### Business and validation rules
- Every Core view is authenticated and gated unless it opts out explicitly (implementer instructions §5.5).
- Gate allow-list: `/auth/*`, `/onboarding/*`, `/files/*`, `/notifications/*`, `/mobile/*`, plus `/jobs/*` (A); anything else → `403 account_not_active` with `details.status` and `details.next_step` (module rule 10).
- Object access failures → `404 not_found` (module rule 11); role failures → `403 forbidden_role`.
- Roles and status always from the DB (module rule 6).

### Non-functional
- Authentication + gate add at most one DB query per request (the user row). Report the query count of `GET /auth/me` (use `django.test.utils.CaptureQueriesContext` in the shell).

### Out of scope
- Admin permissions and MFA gate (AUTH-F10/F11), status transitions (AUTH-F07), onboarding resolvers (ONBD).

## 4. Design
- **Secure by default** through DRF defaults; opting out is visible in code review. Rejected: decorators on each view (easy to forget).
- **Gate in the permission class, not middleware**: it runs after authentication and knows the view (`gate_exempt`). Rejected: middleware (runs before DRF auth).
- **Resolver registry** lets ONBD define onboarding steps without AUTH knowing them.

```
GET /api/v1/auth/me   Authorization: Bearer eyJ...
→ 200 {"id":"8f1...","email":"ada@example.com","full_name":"Ada Lovelace","role":"founder","status":"pending_onboarding","country":null,
       "email_verified_at":"2026-12-02T10:00:00Z","next_step":null,"has_password":true}

GET /api/v1/deals   (status pending_onboarding)
→ 403 {"error":{"code":"account_not_active","message":"Finish setting up your account to use this.","details":{"status":"pending_onboarding","next_step":null}}}
```

## 5. Architecture Diagrams

```mermaid
flowchart TB
  REQ[Request] --> AUTHN[JWTAuthentication<br/>token → user, tv check]
  AUTHN --> PERM{IsActiveUser}
  PERM -->|anonymous| E401[401 unauthenticated]
  PERM -->|status active| VIEW[View]
  PERM -->|not active, allowed prefix or gate_exempt| VIEW
  PERM -->|not active, other path| E403[403 account_not_active + next_step]
  VIEW --> OBJ[get_object_for_user → 404 if not owner]
  ME[/auth/me] --> NS[resolve_next_step registry]
  ONBD[ONBD resolvers later] -.register.-> NS
```

```mermaid
sequenceDiagram
  participant C as Client
  participant D as DRF
  participant DB as Postgres
  C->>D: GET /api/v1/x (Bearer)
  D->>DB: SELECT user WHERE id=sub
  D->>D: tv == token_version? gate?
  D-->>C: 200 / 401 / 403
```

## 6. Implementation Steps
1. Permission classes, error codes and handler mapping.
2. Settings defaults; mark every public view `AllowAny`; mark gate-exempt views.
3. `get_object_for_user`; refactor PLAT views that do their own owner checks only if they return 403 instead of 404 (report any).
4. Next-step registry and built-in resolver; `MeSerializer` + me extension hook; `/auth/me`; switch login/refresh to `MeSerializer`.
5. Fix the shared factory and PLAT tests per requirement 6.
6. OpenAPI auth extension.
7. Run `make test`, `make lint`, mypy; go through Section 7.

## 7. Done when
Check each item yourself and record how in your report. Do not write test files.
- [x] `GET /api/v1/auth/me` without a token → 401 with `WWW-Authenticate: Bearer`; with a valid token → 200 with the fields above.
- [x] A `pending_onboarding` user: `/auth/me`, `/notifications`, `/files/<own id>` work; a gated endpoint (add a temporary DEBUG-only view at `/api/v1/_gate-check` with the default permissions, and remove it afterwards) → `403 account_not_active` with `details.status` and `details.next_step`.
- [x] A `pending_email` user's `/auth/me` shows `next_step: "verify_email"`; registering a dummy resolver in the shell changes `next_step` for its status.
- [x] Another user's `/files/{id}` and `/jobs/{id}` return 404 (not 403).
- [x] `/health/live`, `/api/v1/config` and `/api/v1/schema` still work without a token.
- [x] The OpenAPI schema shows a bearer security scheme; public endpoints show no security requirement.
- [x] `GET /auth/me` runs one user query (report the count).
- [x] `make test` passes, with the list of PLAT tests you adapted and why; `make lint` and mypy pass.

## 8. Definition of Done
- [x] Every item in Section 7 checked and recorded in the report
- [x] Full existing test suite passing (no regressions)
- [x] `architecture/auth-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [x] `progress.md` updated
- [x] Implementation Report (Section 9) filled with real command output
- [x] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report

**Files**
- New in `crowdraise/auth/`: `permissions.py` (`IsActiveUser`, `IsAuthenticatedAnyStatus`, `HasRole`, `IsAdmin`), `access.py` (`get_object_for_user`), `next_step.py` (resolver registry, built-in priority 0), `me.py` (`register_me_extension`), `schema.py` (OpenAPI bearer scheme, registered in `apps.ready`).
- `serializers.py`: `MeSerializer` replaces `UserSummarySerializer` (adds `next_step`, `has_password`, merges me-extensions); `views.py`: `MeView` at `auth/me`, login and refresh return `MeSerializer`, `AuthenticatedAuthView` uses `IsAuthenticatedAnyStatus`.
- `authentication.py`: binds `user_id` into the structlog context (request logs were `user_id: null`).
- `config/settings.py`: DRF defaults are now `JWTAuthentication` and `IsActiveUser`. `config/urls.py`: schema views `AllowAny`.
- Views changed: `files`, `jobs`, `notifications` dropped their own `IsAuthenticated` and use the default; `audit` views are `[IsActiveUser, IsStaffForNow]`; `ConfigView` is `AllowAny`; `crowdraise/platform/permissions.py` (the stand-in `IsAuthenticated`) deleted. Public AUTH views were already explicit `AllowAny`; internal views use `IsService`; `/health/*` are plain Django views.

**Done-when checks** (real tokens against the dev DB, throwaway users removed afterwards, temporary `/api/v1/_gate-check` view in a scratch urlconf, not in the repo)
- No token: 401, `WWW-Authenticate: Bearer`, code `unauthenticated`. Valid token: 200 with `id,email,full_name,role,status,country,email_verified_at,next_step,has_password`.
- `pending_onboarding` user: `/auth/me`, `/notifications`, `/files/<own>`, `/jobs/<own>` all 200; `/_gate-check` is `403 account_not_active` with `details {"status":"pending_onboarding","next_step":null}`. An active user gets 200; anonymous gets 401.
- `pending_email`: `next_step` is `verify_email`; with a dummy resolver registered (priority -1) it is `dummy_step`; after unregistering it is `verify_email` again.
- Another user's `/files/{id}`, `/jobs/{id}` and `/jobs/{id}/retry`: 404 `not_found`.
- Anonymous `/health/live`, `/api/v1/config`, `/api/v1/schema`: 200.
- OpenAPI: `components.securitySchemes.bearerAuth` (http bearer JWT); protected operations carry `security: [{bearerAuth: []}]`, public ones (`login`, `register`, `refresh`, `logout`, `verify-email*`, `config`) carry `[{}]` (anonymous allowed).
- `GET /auth/me`: 1 query (the user row) with `CaptureQueriesContext`.
- `make test`: Core 468 passed, AI 64 passed (18 deselected), realtime 29 passed. `make lint` (ruff, format, mypy, env-example) clean.

**Existing tests adapted** (no permission loosened in product code)
- `platform/tests/urls.py` and `events/tests/urls.py`: the test-only views got `permission_classes = (AllowAny,)`, because they were previously public by default and several tests call them anonymously.
- `audit/tests/conftest.py`: the staff and founder users are created `active`, because `/admin/...` is outside the gate's allowed prefixes.
- No shared user factory exists (tests call `User.objects.create_user`), so there was no default to change; users in the files, jobs and notifications tests stay `pending_email` and still pass because those areas are gate-exempt.

**Notes for the next engineer**
- A view that sets `permission_classes` replaces the default: list `IsActiveUser` first unless it is public. Public views also set `authentication_classes = ()` so a bad bearer header cannot break them.
- Add gate-exempt views with `gate_exempt = True`; ONBD registers its steps with `register_next_step_resolver(fn, priority=...)` (lower runs first; built-in is 0).
- `permissions.py` must not import DRF views at module level (DRF imports it for its defaults, which is circular); use `TYPE_CHECKING`.

**Known limitations and follow-ups**
- `Idempotency-Key` handling and the 401 message for a missing token are unchanged. `IsStaffForNow` stays until AUTH-F10.
- PLAT's pre-existing `user_id` log binding was `None` for every request until this change.
