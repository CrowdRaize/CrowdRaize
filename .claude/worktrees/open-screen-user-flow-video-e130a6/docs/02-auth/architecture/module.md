# Module 02 AUTH: Authentication & Authorization

Build order: **02** of 19  ·  Code: `AUTH`  ·  Features: 12  ·  Spec source: M1 (FE-1–FE-4; FR1.1.1–1.1.3; §6.1–6.2; SEC-1, SEC-5); SEC-7, SEC-8, UI-8 [ADM]

Status: feature prompt files generated (Phase 2 and 3). 2 feature(s) marked (FE) are built by the frontend engineer from the frontend spec and get no Implementer prompt file; the backend features provide every API they need.

## 1. Purpose

Let people create accounts, prove their email, sign in with a password or Google/LinkedIn, keep secure rotating sessions on web and mobile, recover passwords, and enforce role-based plus object-level access and the platform access gate on every request.

## 2. Scope

- Local registration with role {founder, investor, engineer}, email verification (24 h token) (FR1.1.1).
- Login with Argon2id, lockout after 5 failures for 15 min, JWT access (15 min) (§6.2).
- Refresh token rotation with family reuse detection, logout, logout-all, session list (FR1.1.2).
- OAuth/OIDC sign-in with Google and LinkedIn, PKCE, linking by verified email, role pick (FR1.1.3).
- Password reset (1 h single-use token) and change (revokes other sessions).
- Account status machine, admin suspend/reactivate (reason required; ADMN adds warn), self-deactivation with anonymisation (§6.1, SEC-5).
- DRF authentication and permission classes, the platform access gate, `GET /auth/me` (§6.1).
- Real JWT validation in the RT gateway.
- Web auth screens and route guards.
- Admin and Super Admin roles with per-area permissions (SEC-7, FR14.1.1–14.1.2).
- Admin TOTP 2FA with recovery codes and shorter admin sessions (SEC-8).
- Web Admin Panel shell, admin login step and 2FA enrolment (UI-8).

### Not in scope

- Onboarding steps and verification (ONBD). AUTH exposes a `next_step` resolver hook that ONBD fills.
- Mobile UI (MOB).
- Admin creation (PLAT-F19 `createadmin`).

## 3. Dependencies

| Module | What this module uses from it |
|---|---|
| 01 PLAT (Platform Foundation) | User model, errors, audit, outbox, rate limits, notifications, RT gateway, web shell |

Used by: ONBD, PITCH, POC, MATCH, ADVS, MENT, NEGO, CNTR, LEGAL, FUND, MILE, DIST, DASH, ASST, MKT, ADMN, MOB

## 4. User stories

- As a visitor, I register as a founder, investor or automation engineer and verify my email, so I can start onboarding.
- As a user, I log in on web or mobile and stay signed in safely for up to 14 days.
- As a user, I sign in with Google or LinkedIn and pick my role the first time.
- As a user, I reset a forgotten password and change my password, which signs out my other sessions.
- As a user, I can log out of this device or all devices, and see my sessions.
- As an admin, I suspend or reactivate an account.
- As a user, I deactivate my account; my personal data is anonymised but contracts and financial records are kept.

## 5. Features

Ordered so each feature depends only on earlier features (in this module or in earlier modules).

| # | ID | Feature | Size | Depends on | Spec |
|---|---|---|---|---|---|
| 1 | AUTH-F01 | Local registration and email verification | M | PLAT-F04, PLAT-F06, PLAT-F10, PLAT-F16, PLAT-F07, PLAT-F11 | FR1.1.1, §6.2 |
| 2 | AUTH-F02 | Password login, lockout and access tokens | M | AUTH-F01, PLAT-F07, PLAT-F10 | §6.2, §8 M1.2 |
| 3 | AUTH-F03 | Refresh rotation, reuse detection and sessions | M | AUTH-F02, PLAT-F16, PLAT-F15 | FR1.1.2, §6.2 |
| 4 | AUTH-F04 | Authentication class, permissions and access gate | M | AUTH-F03 | §6.1 |
| 5 | AUTH-F05 | Password reset and change | S | AUTH-F04, PLAT-F16 | §8 M1.5 |
| 6 | AUTH-F06 | Social sign-in (Google, LinkedIn) | M | AUTH-F04, PLAT-F09 | FR1.1.3 |
| 7 | AUTH-F07 | Account status machine, suspension and deactivation | M | AUTH-F04, PLAT-F16 | §6.1, SEC-5 |
| 8 | AUTH-F08 | Real-time gateway JWT validation | S | AUTH-F04, PLAT-F15 | §5.3 |
| 9 | AUTH-F09 | Web auth screens and route guards (FE) | M | AUTH-F06, AUTH-F07, PLAT-F17 | §12 Auth |
| 10 | AUTH-F10 | Admin and Super Admin roles and permissions | M | AUTH-F07 | SEC-7, FR14.1.1, FR14.1.2, UC-A1, UC-A2 |
| 11 | AUTH-F11 | Admin TOTP 2FA and admin sessions | M | AUTH-F10, PLAT-F11, PLAT-F16 | SEC-8 |
| 12 | AUTH-F12 | Web Admin Panel shell, admin login and 2FA enrolment (FE) | M | AUTH-F11, AUTH-F09 | UI-8, §12 Admin Panel |

### AUTH-F01: Local registration and email verification  (M)

- **Description:** Register with email, password, full name and role; send a 24 h verification link; verify and resend.
- **Inputs:** `{email, password, full_name, role}`; `{token}`; `{email}` for resend.
- **Outputs:** `202 {"message": "Check your email"}`; verify → `200 {user}` with status `pending_onboarding`.
- **Key rules:**
  - Role ∈ founder, investor, engineer (admin rejected → `400 validation_error`).
  - Email normalised to lower-case; full_name 2–120 chars.
  - Expired/used token → `400 token_invalid` with `details.resend_url`.
  - Resend limited to 3/hour/email; always returns 202.
  - Audit `auth.registered`, `auth.email_verified`.
  - Verification, reset and invite links are sent by `auth.mail.send_token_email` straight to the email provider after commit (raw token encrypted in the task arguments), never through `notify()` or the outbox (A).
- **Depends on:** PLAT-F04, PLAT-F06, PLAT-F10, PLAT-F16, PLAT-F07, PLAT-F11  ·  **Unlocks:** AUTH-F02
- **Spec:** FR1.1.1, §6.2
- **Prompt file (Phase 2):** `features/AUTH-F01-local-registration-and-email-verification.prompt.md`

### AUTH-F02: Password login, lockout and access tokens  (M)

- **Description:** Authenticate with email and password, enforce lockout, issue a 15-minute access JWT and a refresh token (cookie or body), and provide the DRF `JWTAuthentication` class that verifies access tokens (moved here from F04 so F03 can use it).
- **Inputs:** `{email, password}`, header `X-Client: web|mobile`.
- **Outputs:** `200 {access_token, expires_in, user}` (+ `refresh_token` for mobile, cookie for web).
- **Key rules:**
  - Error codes per module rules (`invalid_credentials`, `email_unverified`, `account_locked`, `account_suspended`).
  - Constant-time comparison; dummy hash for unknown emails.
  - Audit `auth.login_succeeded` and `auth.login_failed` (no password data).
  - Access JWT claims `sub, jti, tv, fam (refresh family id), typ="access", iat, exp`; `JWTAuthentication` rejects a stale `tv` with `401 token_revoked` (A).
- **Depends on:** AUTH-F01, PLAT-F07, PLAT-F10  ·  **Unlocks:** AUTH-F03
- **Spec:** §6.2, §8 M1.2
- **Prompt file (Phase 2):** `features/AUTH-F02-password-login-lockout-and-access-tokens.prompt.md`

### AUTH-F03: Refresh rotation, reuse detection and sessions  (M)

- **Description:** Rotate refresh tokens, detect reuse and revoke families, logout, logout-all, list and revoke sessions.
- **Inputs:** Refresh cookie or `{refresh_token}`.
- **Outputs:** New access + refresh; `GET /auth/sessions` → list of `{id, user_agent, ip, created_at, last_used_at, current}`.
- **Key rules:**
  - Rotation in one transaction with `SELECT ... FOR UPDATE` on the token row; two concurrent refreshes with the same token → one succeeds, the other is treated as reuse.
  - Logout revokes the current family; logout-all bumps `token_version` and revokes all families.
  - Reuse → `401 refresh_reuse_detected` + event.
- **Depends on:** AUTH-F02, PLAT-F16, PLAT-F15  ·  **Unlocks:** AUTH-F04
- **Spec:** FR1.1.2, §6.2
- **Prompt file (Phase 2):** `features/AUTH-F03-refresh-rotation-reuse-detection-and-sessions.prompt.md`

### AUTH-F04: Authentication class, permissions and access gate  (M)

- **Description:** Permission classes for roles and active status, the platform access gate (default permission), the object-access helper, `GET /auth/me` with the `next_step` resolver, and the switch of the DRF defaults to `JWTAuthentication` + `IsActiveUser`.
- **Inputs:** `Authorization: Bearer <jwt>`.
- **Outputs:** `GET /auth/me` → `{id, email, full_name, role, status, country, next_step}`.
- **Key rules:**
  - Gate allow-list per module rules, applied as default permission in DRF settings.
  - `next_step` from registered resolver; default `null` for active users, `verify_email` for pending_email.
  - Replace PLAT-F06's temporary staff check with `IsAdmin`.
  - `/auth/me` also returns `has_password` (OQ-FE-33) and, for admins, `admin {is_super_admin, permissions[], mfa_enrolled, mfa_session}` (added by F10/F11, OQ-FE-17).
- **Depends on:** AUTH-F03  ·  **Unlocks:** AUTH-F05, AUTH-F06, AUTH-F07, AUTH-F08, ONBD-F01, MENT-F01, MOB-F01
- **Spec:** §6.1
- **Prompt file (Phase 2):** `features/AUTH-F04-authentication-class-permissions-and-access-gate.prompt.md`

### AUTH-F05: Password reset and change  (S)

- **Description:** Forgot-password email with a 1-hour single-use token, reset confirmation, and authenticated password change that revokes other sessions.
- **Inputs:** `{email}`; `{token, new_password}`; `{current_password, new_password}`.
- **Outputs:** `202` for reset request; `200` for confirm/change.
- **Key rules:**
  - Reset request always 202 (no enumeration).
  - Confirm revokes all refresh families and bumps `token_version`.
  - Change keeps the current session, revokes all others.
  - Mandatory email `security.password_changed`.
- **Depends on:** AUTH-F04, PLAT-F16  ·  **Unlocks:** —
- **Spec:** §8 M1.5
- **Prompt file (Phase 2):** `features/AUTH-F05-password-reset-and-change.prompt.md`

### AUTH-F06: Social sign-in (Google, LinkedIn)  (M)

- **Description:** Exchange an OAuth authorization code (PKCE) for verified identity via an `OAuthProvider` interface, link or create accounts, and collect the role for new social users.
- **Inputs:** `POST /auth/social/{provider} {code, code_verifier, redirect_uri}`.
- **Outputs:** Tokens like login; new users get `{needs_role: true, signup_token}` then `POST /auth/social/complete-role {signup_token, role}`.
- **Key rules:**
  - Provider email must be verified, else `400 social_email_unverified`.
  - Existing account with same email → link `SocialAccount`; social users have `email_verified_at` set → status `pending_onboarding`.
  - ID token signature and `aud`/`iss`/`nonce` verified; fakes in tests.
  - Unknown provider → 404.
  - Request body also accepts `nonce` (OQ-FE-32); admin accounts cannot use social sign-in (`403 admin_password_only`) (A).
- **Depends on:** AUTH-F04, PLAT-F09  ·  **Unlocks:** AUTH-F09
- **Spec:** FR1.1.3
- **Prompt file (Phase 2):** `features/AUTH-F06-social-sign-in-google-linkedin.prompt.md`

### AUTH-F07: Account status machine, suspension and deactivation  (M)

- **Description:** Central `set_status` service with allowed transitions, admin suspend/reactivate endpoints, and self-deactivation that anonymises PII and revokes sessions.
- **Inputs:** Admin `{reason}`; user `POST /auth/deactivate {password}`.
- **Outputs:** Updated user; event `user.status_changed`.
- **Key rules:**
  - Deactivation: email → `deleted+<uuid>@invalid`, full_name → `Deleted user`, country kept, `deleted_at` set; financial/contract/audit rows untouched.
  - Deactivated and suspended users cannot log in.
  - Every change audited with actor and reason.
- **Depends on:** AUTH-F04, PLAT-F16  ·  **Unlocks:** AUTH-F09, AUTH-F10, CNTR-F09, ADMN-F05
- **Spec:** §6.1, SEC-5
- **Prompt file (Phase 2):** `features/AUTH-F07-account-status-machine-suspension-and-deactivation.prompt.md`

### AUTH-F08: Real-time gateway JWT validation  (S)

- **Description:** Make the RT gateway validate real access tokens (signature, expiry, `token_version` via Core) and close sockets when a token expires or the user is revoked.
- **Inputs:** Access JWT in subprotocol.
- **Outputs:** Authenticated connections; close code 4401 on expiry/revocation.
- **Key rules:**
  - Gateway checks `tv` against Core via `/internal/rt/authorize` (include `tv`).
  - Clients re-connect with a fresh token after 4401.
- **Depends on:** AUTH-F04, PLAT-F15  ·  **Unlocks:** NEGO-F03, CNTR-F03
- **Spec:** §5.3
- **Prompt file (Phase 2):** `features/AUTH-F08-real-time-gateway-jwt-validation.prompt.md`

### AUTH-F09: Web auth screens and route guards (FE)  (M)

- **Description:** Login, register (with role picker), verify-email landing, resend, forgot/reset, social callback with role pick, session list, deactivate; silent refresh and route guards based on `/auth/me`.
- **Inputs:** Auth APIs.
- **Outputs:** Routes `/login`, `/register`, `/verify-email`, `/forgot-password`, `/reset-password`, `/auth/callback/:provider`, `/settings/security`.
- **Key rules:**
  - Access token kept in memory only; refresh via cookie on 401 once, then redirect to `/login`.
  - Guards send non-active users to the route for `next_step`.
  - All forms show field-level errors from `details.fields`.
- **Depends on:** AUTH-F06, AUTH-F07, PLAT-F17  ·  **Unlocks:** AUTH-F12, ONBD-F09, MATCH-F08
- **Spec:** §12 Auth
- **Owner:** frontend engineer (frontend spec). No Implementer prompt file.

### AUTH-F10: Admin and Super Admin roles and permissions  (M)

- **Description:** `AdminProfile`, the permission classes, Super Admin admin-management endpoints, the last-Super-Admin invariant, and `createadmin` creating a Super Admin who must enrol 2FA on first login.
- **Inputs:** Admin management endpoints; `manage.py createadmin --super`.
- **Outputs:** Admin accounts with permissions; events `admin.created`.
- **Key rules:**
  - Rules per module rules; replace every earlier `IsAdmin` check with `HasAdminPermission(<area>)` (KYC endpoints use `kyc`).
  - Admin invitations reuse the email-token flow with purpose `admin_invite` (72 h).
  - Invitation accept endpoint `POST /auth/admin-invite/accept {token, password}`; `POST /admin/admins` body `{email, full_name, is_super_admin, permissions[], reason}` (OQ-FE-29).
- **Depends on:** AUTH-F07  ·  **Unlocks:** AUTH-F11, ONBD-F07, LEGAL-F02
- **Spec:** SEC-7, FR14.1.1, FR14.1.2, UC-A1, UC-A2
- **Prompt file (Phase 2):** `features/AUTH-F10-admin-and-super-admin-roles-and-permissions.prompt.md`

### AUTH-F11: Admin TOTP 2FA and admin sessions  (M)

- **Description:** TOTP enrolment with QR provisioning URI, recovery codes, the second login step, lockout, admin token lifetimes, the `RequiresMfa` gate on `/admin/*`, and the web-only rule.
- **Inputs:** Login, MFA and enrolment endpoints.
- **Outputs:** `{mfa_required: true, mfa_token}` after password for admins; tokens after the second step.
- **Key rules:**
  - Rules per module rules; `mfa_token` is single-use, 5-minute expiry.
  - Recovery codes are shown once and stored hashed; using one invalidates it.
  - An admin without confirmed TOTP gets normal tokens on a non-MFA session and `me.admin.mfa_enrolled=false`; only enrolment, `/auth/me` and logout work until enrolment (OQ-FE-34). Wrong code → `400 mfa_invalid_code` with `details.attempts_left`; recovery codes `xxxx-xxxx` (OQ-FE-35).
- **Depends on:** AUTH-F10, PLAT-F11, PLAT-F16  ·  **Unlocks:** AUTH-F12, ADMN-F01
- **Spec:** SEC-8
- **Prompt file (Phase 2):** `features/AUTH-F11-admin-totp-2fa-and-admin-sessions.prompt.md`

### AUTH-F12: Web Admin Panel shell, admin login and 2FA enrolment (FE)  (M)

- **Description:** Separate `/admin` route tree with its own layout and navigation (Overview, KYC, Moderation, Accounts, Disputes, Contracts, Payouts, Marketplace, Monitoring, Audit log, Admins & Settings), the 2FA login step, enrolment screen, recovery codes screen and Super Admin admin-management screens.
- **Inputs:** Auth and admin-management APIs.
- **Outputs:** Routes `/admin/login`, `/admin/enroll`, `/admin/admins`; nav items appear as later modules add their pages.
- **Key rules:**
  - Nav entries come from a registry so later modules add pages without editing the shell; items hidden without permission.
  - Founder/investor UI never links to the Admin Panel.
- **Depends on:** AUTH-F11, AUTH-F09  ·  **Unlocks:** ONBD-F11
- **Spec:** UI-8, §12 Admin Panel
- **Owner:** frontend engineer (frontend spec). No Implementer prompt file.

## 6. Data entities

| Entity | Fields | Notes |
|---|---|---|
| User (extends PLAT) | adds failed_login_count, last_failed_login_at, locked_until; `password` (Django field) hashed with Argon2id; behaviour: status transitions | Owned fields from PLAT-F04; AUTH adds the three lockout fields (A). |
| SocialAccount | id, user, provider {google, linkedin}, subject, email, created_at | Unique (provider, subject). |
| RefreshToken | id, user, family_id, jti (unique), token_hash (SHA-256, unique), user_agent, ip, mfa (bool), family_started_at, expires_at, last_used_at, revoked_at, revoked_reason, replaced_by, created_at | Raw token never stored. `mfa` marks an admin session that passed the second factor (A). |
| EmailToken | id, user, purpose {verify_email, reset_password, admin_invite}, token_hash, expires_at, used_at | Single use. |
| AdminProfile | user (1:1, role admin), is_super_admin, permissions[] ⊆ {kyc, moderation, accounts, disputes, contracts, payouts, marketplace, poc, monitoring, audit}, totp_secret (encrypted), totp_confirmed_at, recovery_codes (hashed ×10), failed_2fa_count, locked_until, created_by, deactivated_at | §7 AdminProfile. |

### Relationships

```mermaid
erDiagram
  USER ||--o{ SOCIAL_ACCOUNT : "links"
  USER ||--o{ REFRESH_TOKEN : "holds"
  USER ||--o{ EMAIL_TOKEN : "receives"
  REFRESH_TOKEN ||--o| REFRESH_TOKEN : "replaced_by"
```

## 7. Business rules

1. Passwords: Argon2id, 12–128 chars, not equal to email, rejected if in a bundled top-10k common-password list → `400 weak_password`.
2. Registration with an existing email returns the same `202` body as success and sends a "you already have an account" email instead (no enumeration).
3. Account statuses: `pending_email → pending_onboarding → pending_verification → active`; side states `rejected` (can resubmit → pending_verification), `suspended`, `deactivated`. Other transitions raise `409 invalid_status_transition`.
4. Login failures: 5 within 15 min lock the account until `locked_until` → `423 account_locked` with `details.retry_after_s`. Successful login resets the counter.
5. Unverified email at login → `403 email_unverified` with `details.resend_url`. Suspended → `403 account_suspended`. Deactivated → generic `401 invalid_credentials`.
6. Access JWT: 15 min, claims `sub, jti, tv (token_version), iat, exp`, HS256 with `JWT_SIGNING_KEY`. Roles and status are always read from the DB, never from claims.
7. Refresh token: opaque 256-bit, 14 days, rotates on every use. Using a revoked token revokes the whole family, emits `auth.refresh_reuse_detected` and a mandatory security email.
8. Web: refresh token in cookie `cr_refresh` (HttpOnly, Secure, SameSite=Strict, Path=/api/v1/auth). Mobile: sends `X-Client: mobile` and receives the refresh token in the body.
9. Logout-all increments `token_version`; access tokens with an older `tv` are rejected (`401 token_revoked`).
10. Platform access gate: a non-`active` user may only call `/auth/*`, `/onboarding/*`, `/files/*` (own documents), `/notifications/*`, `/mobile/*`; anything else → `403 account_not_active` with `details.status` and `details.next_step`.
11. Object access that fails ownership/participation returns 404 `not_found` (never reveals existence).
12. Admins: at least one active Super Admin always exists (`409 last_super_admin`); only Super Admins create, deactivate or change permissions of admins; admins cannot change their own permissions.
13. Admin login is two-step: password, then TOTP (RFC 6238, 30 s, ±1 step) or a recovery code; 5 failed second-factor attempts lock for 15 min and notify every Super Admin (`admin.2fa_locked`, mandatory email). Admin access token 15 min, refresh 12 h; admin sessions carry `mfa=true` on the refresh family; `/admin/*` without it → `403 mfa_required`.
14. Admin accounts are web-only: login with `X-Client: mobile` → `403 admin_web_only`.

## 8. Draft public interface

Routes are under `/api/v1` unless they start with `/health`, `/internal`, `/ws` or `/v1` (AI service). Conventions are in `02-implementer-instructions.md`.

- `POST /auth/register`, `POST /auth/verify-email`, `POST /auth/verify-email/resend`
- `POST /auth/login`, `POST /auth/token/refresh`, `POST /auth/logout`, `POST /auth/logout-all`, `GET /auth/sessions`, `DELETE /auth/sessions/{id}`
- `POST /auth/password/reset`, `POST /auth/password/reset/confirm`, `POST /auth/password/change`
- `POST /auth/social/{provider}` (provider ∈ google, linkedin), `POST /auth/social/complete-role`
- `GET /auth/me`, `POST /auth/deactivate`
- `POST /admin/users/{id}/suspend`, `POST /admin/users/{id}/reactivate`
- Python: `JWTAuthentication`, `IsActiveUser`, `HasRole(*roles)`, `IsAdmin`, `get_object_for_user(qs, user, **lookup)`, `accounts.set_status(user, new_status, actor)`, `auth.register_next_step_resolver(fn)`
- Events: `user.registered`, `user.email_verified`, `auth.login_failed` (audit only), `auth.refresh_reuse_detected`, `user.status_changed`, `user.deactivated`
- `POST /auth/login/mfa {mfa_token, code}`, `POST /auth/mfa/enroll`, `POST /auth/mfa/enroll/confirm {code}`, `POST /auth/mfa/recovery-codes`
- `GET/POST /admin/admins`, `PATCH /admin/admins/{id} {permissions[], is_super_admin}`, `POST /admin/admins/{id}/deactivate` (Super Admin)
- Python: `HasAdminPermission(name)`, `IsSuperAdmin`, `RequiresMfa`
- Events: `admin.created`, `admin.2fa_locked`
- `POST /auth/admin-invite/accept {token, password}` (F10)
- `GET /auth/me` fields: `id, email, full_name, role, status, country, next_step, has_password, email_verified_at` (+ `admin` block for admins)
- Python: `accounts.register_deactivation_hook(fn)`, `accounts.register_deactivation_guard(fn)`, `auth.tokens.revoke_all(user, reason)`, `auth.mail.send_token_email(...)`

## 9. Acceptance criteria

- [ ] Register → verify → login → refresh → logout works through the API for web (cookie) and mobile (body) clients.
- [ ] A reused refresh token revokes the whole family and later refreshes fail with 401.
- [ ] A non-active user gets `403 account_not_active` on a gated endpoint.
- [ ] Accessing another user's resource returns 404.
- [ ] Login 5× with a wrong password locks the account for 15 minutes.
- [ ] Google/LinkedIn sign-in links to an existing account with the same verified email.
- [ ] An admin without a confirmed second factor can only reach the enrolment endpoints.
- [ ] The last Super Admin cannot be deactivated or demoted.

## 10. Assumptions that apply

See `00-overview.md` §3: A-03, A-18, A-33, A-34. Rules in this file marked "(A)" are module-level assumptions filling a gap in the spec.
