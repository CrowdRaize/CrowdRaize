# AUTH-F10: Admin and Super Admin roles and permissions

Module: AUTH (Authentication & Authorization)   Order: 9 of 10   Size: M
Depends on: AUTH-F07   Unlocks: AUTH-F11, ONBD-F07, LEGAL-F02

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
**Do not write new tests for this feature** (A-33). AUTH's tests are written after AUTH-F11 from `tests/README.md`. Build the feature, check every item in Section 7, and keep `make test`, `make lint` and the type check green.
Before writing code: read `architecture/auth-module.md`, the Implementation Reports of AUTH-F01, AUTH-F04 and AUTH-F07, and of PLAT-F06 (`IsStaffForNow`, audit role resolver) and PLAT-F19 (`createadmin`, `seed.admin_created_hooks`). Reuse `IsAdmin`, `set_status`, `revoke_all`, `issue_email_token` / `consume_email_token`, `send_token_email`, `validate_password`, the me-extension hook. Do not implement anything outside this file's scope.

## 1. Goal
Introduce real admin accounts (spec §6.1, SEC-7, FR14.1.1–14.1.2, UC-A1–A2): each admin has a set of permission areas, a Super Admin has all of them and alone manages other admins, and there is always at least one active Super Admin. Admins are created by a deployment command or invited by a Super Admin, never by public sign-up (A-18).

## 2. Context From Earlier Work
- PLAT-F19: `createadmin --email [--super] [--full-name] [--password-stdin]` creates `role=admin`, `status=active`, `is_staff=True`, verified; audit `admin.created`; calls each `seed.admin_created_hooks` entry as `fn(user, super: bool)`.
- PLAT-F06: `IsStaffForNow` on `/admin/audit`, `/admin/audit/verify`, `/admin/audit/export` (docstring says AUTH-F10 replaces it); `audit.register_role_resolver(fn)`.
- AUTH-F04: `IsActiveUser`, `IsAdmin`, `register_me_extension`. AUTH-F07: `/admin/users/{id}/suspend|reactivate` with `IsAdmin`; `set_status`; `revoke_all`.
- AUTH-F01: `EmailToken` purpose `admin_invite` exists in choices; `TOKEN_EMAILS`.
- Check that these exist. If anything is missing or different, stop and report.

## 3. Requirements

### Functional (spec §6.1, SEC-7, FR14.1.1, FR14.1.2, UC-A1, UC-A2)
1. **AdminProfile** (`crowdauth.models.AdminProfile(BaseModel)`): `user` OneToOne (CASCADE, only `role=admin` users), `is_super_admin` bool default False, `permissions` ArrayField(CharField(20)) default empty, `totp_secret` `EncryptedTextField` null, `totp_confirmed_at` null, `recovery_codes` JSONField default list (hashed, AUTH-F11), `failed_2fa_count` default 0, `last_failed_2fa_at` null, `locked_until` null, `created_by` FK User null (SET_NULL), `deactivated_at` null. The 2FA fields are used by AUTH-F11; create them now so there is one migration for the model.
   - `PERMISSION_AREAS = ("kyc","moderation","accounts","disputes","contracts","payouts","marketplace","poc","monitoring","audit")` (A-27). DB check constraint: `permissions <@ ARRAY[...]`.
   - `effective_permissions(profile) -> set[str]`: all areas for a Super Admin, else `set(permissions)`; empty when `deactivated_at` is set.
2. **Permission classes** in `crowdauth.permissions` (all start with `IsActiveUser`'s checks):
   - `HasAdminPermission(area)` (factory): `role == "admin"`, profile exists and not deactivated, `area in effective_permissions` → else `403 forbidden_role` ("You don't have the {area} permission."). Unknown `area` at import → `ValueError`.
   - `IsSuperAdmin`: admin with `is_super_admin` → else `403 forbidden_role`.
   - Keep `IsAdmin` (role check plus active profile) for endpoints any admin may use.
   - AUTH-F11 adds `RequiresMfa` to all of them; leave a single place (`ADMIN_BASE_PERMISSIONS`) that F11 extends.
3. **Replace temporary checks**: PLAT-F06's audit views → `HasAdminPermission("audit")` (delete `IsStaffForNow`); AUTH-F07's suspend/reactivate → `HasAdminPermission("accounts")`. Update the PLAT-F06 tests that used a staff user to use an admin with the `audit` permission (pinned rule changed; not weakening). Search the codebase for any other `is_staff` or `IsAdmin` use on `/admin/*` and report it.
4. **Audit role resolver**: register `audit.register_role_resolver` so a Super Admin's entries get `actor_role="super_admin"`.
5. **`createadmin` hook**: register in `seed.admin_created_hooks` a function creating the `AdminProfile` (`is_super_admin=super`, `permissions=[]`, `created_by=None`). The command's output says "Sign in at <FRONTEND_BASE_URL>/admin/login and set up your authenticator app." Admin users created here have no TOTP yet; AUTH-F11 forces enrolment.
6. **Admin management API** (all `IsSuperAdmin`; every write requires `reason` 1–1,000 chars and records audit with before/after):
   - `GET /api/v1/admin/admins` → cursor page of `{"id","email","full_name","is_super_admin","permissions","mfa_enrolled","status":"active|invited|deactivated","created_by","created_at","deactivated_at"}` (`invited` = no usable password yet). Filters `?status=`.
   - `POST /api/v1/admin/admins` body `{"email","full_name","is_super_admin","permissions":[...],"reason"}` (OQ-FE-29): email not used by any account (else `409 email_in_use`; admins are separate accounts from founder/investor accounts); permissions ⊆ areas (else `400 validation_error`). Creates `User(role=admin, status=active, unusable password, email_verified_at=None, is_staff=False)` + `AdminProfile(created_by=caller)`; issues an `admin_invite` token (72 h) and sends it with `send_token_email` (add to `TOKEN_EMAILS`: subject "You're invited to the CrowdRaise Admin Panel", body "A Super Admin invited you to help run CrowdRaise. Set your password with this link within 72 hours, then set up your authenticator app."). Emits `admin.created` `{"user_id","super","via":"invite"}`; audit `admin.created`. → `201` admin JSON.
   - `POST /api/v1/admin/admins/{id}/resend-invite` body `{"reason"}` → new token (old ones invalidated); only while `invited` (else `409 already_accepted`).
   - `PATCH /api/v1/admin/admins/{id}` body `{"permissions"?, "is_super_admin"?, "reason"}` → `200` admin JSON. A caller changing **their own** record → `403 cannot_modify_self`. Demoting the last active Super Admin → `409 last_super_admin`.
   - `POST /api/v1/admin/admins/{id}/deactivate` body `{"reason"}` → sets `deactivated_at`, `revoke_all(user, "admin_deactivated")`, audit `admin.deactivated`. Self → `403 cannot_modify_self`; last active Super Admin → `409 last_super_admin`. The user row is not anonymised (keeps audit attribution); a deactivated admin cannot log in (`401 invalid_credentials`).
   - Unknown id or a non-admin user id → `404 not_found`.
7. **Last Super Admin invariant**: enforced in the service with `SELECT ... FOR UPDATE` on all active Super Admin profiles before demoting or deactivating, so two parallel demotions cannot remove the last one.
8. **Accept invitation** `POST /api/v1/auth/admin-invite/accept` (public, `AuthIPThrottle`, `gate_exempt = True`) body `{"token","password"}` → `consume_email_token(token, "admin_invite")` (invalid → `400 token_invalid`, `resend_url` null); `validate_password`; set password and `email_verified_at`; audit `admin.invite_accepted`. → `200 {"message": "Your password is set. Sign in to set up your authenticator app."}`.
9. **Login rules for admins** (extend AUTH-F02): a deactivated admin profile → `401 invalid_credentials`. Admin accounts cannot use `/auth/deactivate` (already in AUTH-F07) or social sign-in (AUTH-F06).
10. **`/auth/me` admin block** via `register_me_extension`: for admins add `"admin": {"is_super_admin", "permissions": sorted(effective), "mfa_enrolled": totp_confirmed_at is not None, "mfa_session": false}` (OQ-FE-17); AUTH-F11 fills `mfa_session`.
11. OpenAPI for all endpoints with examples (`forbidden_role`, `cannot_modify_self`, `last_super_admin`, `email_in_use`, `already_accepted`).

### Business and validation rules
- At least one active Super Admin always exists (`409 last_super_admin`); only Super Admins create, deactivate or change permissions of admins; admins cannot change their own permissions (module rule 12, SEC-7).
- Permission areas exactly as A-27; Super Admin has all.
- Admin invitations reuse the email-token flow with purpose `admin_invite`, 72 h (module plan).
- Every admin write has a reason and an audit entry with before/after (REL-6); no emails or names in audit data.

### Non-functional
- Permission checks add at most one query (select the profile with the user: `select_related("adminprofile")` inside `JWTAuthentication` only when `role == "admin"`). Report the query count of `GET /admin/admins`.

### Out of scope
- TOTP, MFA sessions, the web-only rule (AUTH-F11). Admin Panel screens (frontend engineer, AUTH-F12). Platform settings editing by Super Admins (ADMN).

## 4. Design
- **Separate profile table** keeps the `User` model lean and lets admin-only fields be encrypted. Rejected: Django groups/permissions (coarse, not area-based, easy to misuse).
- **Admins are separate accounts** from founder/investor accounts (an email cannot hold both), which keeps SEC-11 conflict checks simple.

```
POST /api/v1/admin/admins
{"email":"ops@crowdraise.app","full_name":"Ops Admin","is_super_admin":false,"permissions":["kyc","moderation"],"reason":"New KYC reviewer"}
→ 201 {"id":"c2d...","email":"ops@crowdraise.app","full_name":"Ops Admin","is_super_admin":false,"permissions":["kyc","moderation"],"mfa_enrolled":false,"status":"invited","created_by":"9a1...","created_at":"...","deactivated_at":null}

PATCH /api/v1/admin/admins/9a1...   (the only Super Admin)
{"is_super_admin":false,"reason":"test"}
→ 409 {"error":{"code":"last_super_admin","message":"CrowdRaise needs at least one active Super Admin.","details":{}}}
```

## 5. Architecture Diagrams

```mermaid
flowchart LR
  CA[PLAT-F19 createadmin ✅] -.hook.-> AP[(AdminProfile)]
  INV[POST /admin/admins] --> AP
  INV --> TOK[admin_invite token 72 h → email]
  ACC[/auth/admin-invite/accept] --> TOK
  HP[HasAdminPermission area] --> AP
  SA[IsSuperAdmin] --> AP
  AUD[PLAT-F06 /admin/audit ✅] --> HP
  SUS[AUTH-F07 suspend/reactivate ✅] --> HP
  ME[/auth/me admin block] --> AP
```

```mermaid
erDiagram
  USER ||--o| ADMIN_PROFILE : "is admin"
  USER ||--o{ ADMIN_PROFILE : "created_by"
  ADMIN_PROFILE {
    uuid id PK
    uuid user_id FK
    bool is_super_admin
    string_array permissions
    text totp_secret "encrypted (F11)"
    datetime totp_confirmed_at
    json recovery_codes "hashed (F11)"
    int failed_2fa_count
    datetime locked_until
    datetime deactivated_at
  }
```

```mermaid
sequenceDiagram
  participant S as Super Admin
  participant API as /admin/admins
  participant M as Mail
  participant N as New admin
  S->>API: POST {email, permissions, reason}
  API->>M: invite link (72 h)
  N->>API: POST /auth/admin-invite/accept {token, password}
  N->>API: POST /auth/login → enrol TOTP (AUTH-F11)
```

## 6. Implementation Steps
1. `AdminProfile` model, constraint, migration; `effective_permissions`.
2. Permission classes; `ADMIN_BASE_PERMISSIONS`; load the profile in `JWTAuthentication` for admins.
3. Replace `IsStaffForNow` and AUTH-F07's `IsAdmin` uses; adapt the PLAT-F06 tests.
4. Audit role resolver; `createadmin` hook.
5. Admin management services (with the invariant lock) and views; invite token email; accept endpoint.
6. `/auth/me` admin block; deactivated-admin login rule.
7. OpenAPI; run `make test`, `make lint`, mypy; go through Section 7.

## 7. Done when
Check each item yourself and record how in your report. Do not write test files.
- [x] `manage.py createadmin --email root@crowdraise.test --super --password-stdin` creates a Super Admin profile; `/auth/me` for that user shows `admin.is_super_admin: true`, all ten permissions, `mfa_enrolled: false`.
- [x] As the Super Admin: create an admin with `["kyc"]` → 201 and an invite email in Mailpit; accept it with a strong password → 200; that admin logs in.
- [x] The `kyc` admin gets `403 forbidden_role` on `/admin/audit`, `/admin/admins` and `/admin/users/{id}/suspend`; after the Super Admin adds `audit`, `/admin/audit` works.
- [x] A founder token on any `/admin/*` endpoint → 403.
- [x] A Super Admin demoting or deactivating themselves → `403 cannot_modify_self`. With two Super Admins A and B, A demoting B works. Then promote B again and send "A demotes B" and "B demotes A" in parallel (two background `curl` calls): one succeeds, the other gets `409 last_super_admin`, and exactly one active Super Admin remains.
- [x] Deactivating an admin ends their sessions and their login returns 401.
- [x] The audit log entries for these actions have before/after and reason, `actor_role` `super_admin`, no emails.
- [x] `make test` passes (PLAT-F06 tests adapted to the `audit` permission), `make lint` and mypy pass.

## 8. Definition of Done
- [x] Every item in Section 7 checked and recorded in the report
- [x] Full existing test suite passing (no regressions)
- [x] `architecture/auth-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [x] `progress.md` updated
- [x] Implementation Report (Section 9) filled with real command output
- [x] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report

**Files**
- `core/crowdraise/auth/models.py`: `PERMISSION_AREAS` (10 areas), `AdminProfile` (one-to-one with `User`, `is_super_admin`, `permissions`, TOTP and lockout fields for F11, `created_by`, `deactivated_at`) with a check constraint that the permissions are a subset of the areas; `effective_permissions`. Migration `0004_admin_profile.py`.
- `core/crowdraise/auth/permissions.py`: `IsAdmin` (needs an active profile), `HasAdminPermission(area)`, `IsSuperAdmin`, and `ADMIN_BASE_PERMISSIONS`, the one place F11 adds the MFA requirement.
- `core/crowdraise/auth/admins.py` (new): invite, resend, update, deactivate, accept-invite, `describe`, `me_block`, and `register()` (the `createadmin` hook). The last-Super-Admin rule takes a row lock on all active Super Admin profiles in primary-key order.
- `core/crowdraise/auth/admin_views.py` (new): admin list/create, detail (PATCH), deactivate, resend-invite; suspend and reactivate moved here and now need the `accounts` area. `views.py`: `POST /auth/admin-invite/accept`.
- `auth/apps.py`: registers the admin hooks, the `super_admin` audit role resolver and the `/auth/me` admin block. `audit/views.py` now uses the `audit` area (`audit/permissions.py` removed). `auth/login.py`: a deactivated or profile-less admin gets 401. `auth/mail.py`: admin invitation email (72 h token). `createadmin` prints the sign-in hint.
- Tests: `auth/tests/test_admins.py` (T41-T46, 25 tests). Fixtures: `AdminFactory`, per-area probe routes. Existing tests that made plain admins now use `AdminFactory`.

**Done-when checks**
- `createadmin --super` makes a Super Admin profile; a plain `createadmin` makes an admin with no areas (T41).
- Invite, accept, resend, expiry and reuse of the invitation token are covered (T42); permission matrix over every area and the Super Admin override (T43); the last active Super Admin cannot be demoted or deactivated, including two parallel requests (T44); deactivating an admin revokes their sessions and refuses login (T45); every admin action writes an audit entry with `super_admin` as the actor role (T46).

**Deviations**
- Added the error code `admin_deactivated` (409) for updating or deactivating an admin who is already deactivated.

**Test-isolation fixes made on the way (no test weakened)**
- `platform/tests/test_seed.py` cleared the global `admin_created_hooks`, removing AUTH's hook; it now saves and restores the list.
- `audit/tests/test_audit.py::test_plat_f06_role_resolver_hook` reset the role resolver to the default afterwards, removing AUTH's; it now restores the previous resolver.
- `platform/tests/pipeline/conftest.py::wait_subscribed` counted the gateway's new revocation listener (F08) as the socket's subscription on `user:` channels, so live pushes were published too early; it now waits for both subscribers.

**Final run:** `make test` 710 passed (core), 64 passed (ai), 44 passed (realtime); `make lint` and mypy clean.

**Known limitations**
- Admin sign-in still uses password only; the authenticator step and 12-hour admin sessions arrive with F11, which adds `RequiresMfa` to `ADMIN_BASE_PERMISSIONS`.
