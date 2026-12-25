# Module: Authentication & Authorization (AUTH)

## 0. Instructions to the Implementer
All features of this module are implemented and tested. Do not add features. Your job: run a few end-to-end pipeline checks across the features, finalise the architecture file, and write the module report.
Before starting, confirm that every backend feature in `progress.md` is ✅ **and** that the AUTH test README (`tests/README.md`) row is ✅ with its gate met (AUTH-T01 … AUTH-T60 passing). Rows marked FE are the frontend engineer's and are not checked. If anything is missing, stop and report.
The module's tests live in `tests/README.md` (A-33). This file adds only the cross-feature pipeline checks in Section 4.

## 1. Module Overview
AUTH lets people register, verify their email, sign in with a password or Google/LinkedIn, keep rotating sessions on web and mobile, recover and change passwords, and deactivate their account. It enforces authentication, roles, object-level 404s and the platform access gate on every Core request, validates tokens in the real-time gateway, and provides admin accounts with per-area permissions, a Super Admin, TOTP 2FA and 12-hour admin sessions.

### Final public interface
- **HTTP, public**: `POST /auth/register`, `/auth/verify-email`, `/auth/verify-email/resend`, `/auth/login`, `/auth/login/mfa`, `/auth/token/refresh`, `/auth/logout`, `/auth/password/reset`, `/auth/password/reset/confirm`, `/auth/social/{google|linkedin}`, `/auth/social/complete-role`, `/auth/admin-invite/accept`.
- **HTTP, authenticated**: `GET /auth/me`, `POST /auth/logout-all`, `GET /auth/sessions`, `DELETE /auth/sessions/{id}`, `POST /auth/password/change`, `POST /auth/deactivate`, `POST /auth/mfa/enroll`, `/auth/mfa/enroll/confirm`, `/auth/mfa/recovery-codes`.
- **HTTP, admin (MFA session + area)**: `POST /admin/users/{id}/suspend|reactivate` (`accounts`), `GET|POST /admin/admins`, `PATCH /admin/admins/{id}`, `POST /admin/admins/{id}/deactivate|resend-invite` (Super Admin); PLAT's `/admin/audit*` now need `audit`.
- **Python**: `JWTAuthentication`, `IsActiveUser`, `IsAuthenticatedAnyStatus`, `HasRole(*roles)`, `IsAdmin`, `HasAdminPermission(area)`, `IsSuperAdmin`, `RequiresMfa`, `ADMIN_BASE_PERMISSIONS`, `get_object_for_user`, `register_next_step_resolver`, `register_me_extension`, `accounts.set_status`, `accounts.register_status_hook`, `accounts.register_deactivation_hook`, `accounts.register_deactivation_guard`, `sessions.revoke_all`, `crowdauth.mail.send_token_email`, providers `oauth_google`, `oauth_linkedin`.
- **Events**: `user.registered`, `user.email_verified`, `auth.refresh_reuse_detected`, `user.status_changed`, `user.deactivated`, `admin.created`, `admin.2fa_locked`. RT message `session.revoked` on `user:{id}`.
- **Gateway**: close 4401 on bad, expired or revoked tokens; `tv` checked through `/internal/rt/authorize`.

### How other modules consume it
ONBD registers `next_step` resolvers, uses `set_status` for onboarding and KYC decisions, the `kyc` admin area and the deactivation hook (KYC image retention). CNTR and ADMN use the status hook for suspension holds and `HasAdminPermission`. Every module's views inherit `IsActiveUser`, use `get_object_for_user` or `for_participant`, and admin views use `ADMIN_BASE_PERMISSIONS` + an area. The frontend builds against `GET /api/v1/schema`, the `X-Client` header, the `cr_refresh` cookie and the close codes.

## 2. Feature Index

| Order | ID | Feature | Prompt file |
|---|---|---|---|
| 1 | AUTH-F01 | Local registration and email verification | [features/AUTH-F01-local-registration-and-email-verification.prompt.md](features/AUTH-F01-local-registration-and-email-verification.prompt.md) |
| 2 | AUTH-F02 | Password login, lockout and access tokens | [features/AUTH-F02-password-login-lockout-and-access-tokens.prompt.md](features/AUTH-F02-password-login-lockout-and-access-tokens.prompt.md) |
| 3 | AUTH-F03 | Refresh rotation, reuse detection and sessions | [features/AUTH-F03-refresh-rotation-reuse-detection-and-sessions.prompt.md](features/AUTH-F03-refresh-rotation-reuse-detection-and-sessions.prompt.md) |
| 4 | AUTH-F04 | Authentication class, permissions and access gate | [features/AUTH-F04-authentication-class-permissions-and-access-gate.prompt.md](features/AUTH-F04-authentication-class-permissions-and-access-gate.prompt.md) |
| 5 | AUTH-F05 | Password reset and change | [features/AUTH-F05-password-reset-and-change.prompt.md](features/AUTH-F05-password-reset-and-change.prompt.md) |
| 6 | AUTH-F06 | Social sign-in (Google, LinkedIn) | [features/AUTH-F06-social-sign-in-google-linkedin.prompt.md](features/AUTH-F06-social-sign-in-google-linkedin.prompt.md) |
| 7 | AUTH-F07 | Account status machine, suspension and deactivation | [features/AUTH-F07-account-status-machine-suspension-and-deactivation.prompt.md](features/AUTH-F07-account-status-machine-suspension-and-deactivation.prompt.md) |
| 8 | AUTH-F08 | Real-time gateway JWT validation | [features/AUTH-F08-real-time-gateway-jwt-validation.prompt.md](features/AUTH-F08-real-time-gateway-jwt-validation.prompt.md) |
| — | AUTH-F09 | Web auth screens and route guards (FE) | frontend engineer |
| 9 | AUTH-F10 | Admin and Super Admin roles and permissions | [features/AUTH-F10-admin-and-super-admin-roles-and-permissions.prompt.md](features/AUTH-F10-admin-and-super-admin-roles-and-permissions.prompt.md) |
| 10 | AUTH-F11 | Admin TOTP 2FA and admin sessions | [features/AUTH-F11-admin-totp-2fa-and-admin-sessions.prompt.md](features/AUTH-F11-admin-totp-2fa-and-admin-sessions.prompt.md) |
| — | AUTH-F12 | Web Admin Panel shell, admin login and 2FA enrolment (FE) | frontend engineer |
| — | Tests | AUTH test README | [tests/README.md](tests/README.md) |

## 3. Final Architecture

Update `architecture/auth-module.md` so every backend node is ✅ and matches the code, then copy its final component and ER diagrams here. The major flows to show:

```mermaid
sequenceDiagram
  title Flow A: sign-up to first gated request
  participant C as Client
  participant Core as Core
  participant M as Mail
  C->>Core: register
  Core-->>M: verify link (direct, after commit)
  C->>Core: verify-email → pending_onboarding
  C->>Core: login → access + refresh
  C->>Core: GET /deals → 403 account_not_active (gate)
  C->>Core: GET /auth/me → next_step
```

```mermaid
sequenceDiagram
  title Flow B: stolen refresh token
  participant A as Real user
  participant X as Attacker
  participant Core as Core
  participant G as RT gateway
  A->>Core: refresh T1 → T2
  X->>Core: refresh T1 (copied earlier)
  Core->>Core: revoke family, event, security email
  Core-->>X: 401 refresh_reuse_detected
  A->>Core: refresh T2 → 401 (family gone) → sign in again
```

```mermaid
sequenceDiagram
  title Flow C: admin sign-in and revocation
  participant Ad as Admin
  participant Core as Core
  participant G as RT gateway
  Ad->>Core: login → mfa_required
  Ad->>Core: login/mfa (TOTP) → MFA session
  Ad->>Core: POST /admin/users/{id}/suspend (accounts)
  Core->>Core: set_status → revoke_all → session.revoked
  Core-->>G: user:{id} session.revoked
  G-->>G: close user's sockets 4401
```

## 4. Full-Pipeline Checks

Write these as `apps/core/crowdraise/auth/tests/test_auth_pipeline.py` (real Postgres, Redis, Celery eager or a worker, fake providers; P08 also needs the gateway). They chain features that the README tests check one at a time.

| ID | Journey | Expected |
|---|---|---|
| P01 | Register (web) → email link → verify → login (cookie) → `/auth/me` → refresh via cookie → logout → refresh fails | Every step as specified; one family created and revoked; audit and outbox entries for each step, all PII-free |
| P02 | Same journey on mobile (`X-Client: mobile`, tokens in body) | Same results, no cookies |
| P03 | Social new user (fake LinkedIn) → role pick → `/auth/me` → reset password by email (sets a first password) → password login | `has_password` goes false → true; both sign-in methods work for the same user |
| P04 | Two devices → password change on device 1 → device 2's socket, refresh and access all fail; device 1 continues | As in AUTH-F05/F08; one `session.revoked` message |
| P05 | `createadmin --super` → first login (restricted) → enrol → invite a `kyc` admin → invitee accepts, logs in, enrols → Super Admin grants `accounts` → invitee suspends a founder → founder's sockets close and login gives 403 → invitee reactivates | Every step's status codes; notifications to the founder; audit trail with before/after and `actor_role` values |
| P06 | Admin 2FA lock → both Super Admins notified → wait 15 min → recovery-code login | 423 then 200; recovery code count decreases |
| P07 | Self-deactivation of a founder with open sessions and a socket | Anonymised row, sessions gone, socket closed, email reusable, audit chain still verifies (`audit.verify()` valid) |
| P08 | No secrets anywhere | After P01–P07: scan logs captured during the run, all `OutboxEvent` payloads, `Notification` rows and audit rows for raw tokens, passwords, TOTP secrets/codes and emails (in audit) → none found |
| P09 | OpenAPI contract | `GET /api/v1/schema` validates (openapi-spec-validator) and lists every endpoint in Section 1 with its error examples; diff it against the frontend spec's API table (`modules/02-auth.md` §6 of the frontend spec, if present in `docs/`) and report differences |
| P10 | Regression | `make test` | All PLAT and AUTH tests pass |

## 5. Implementation Steps
1. Write the pipeline checks above, reusing the README fixtures.
2. Run them. For each failure, find the real defect, fix it in the owning feature's code in the smallest way, and add a regression test next to that feature's README tests (ID `AUTH-T6x`).
3. Re-run until the pipeline checks and the full suite are green.
4. Update `architecture/auth-module.md` (everything ✅), `progress.md` (module row ✅) and fill the report below.

## 6. Definition of Done
- [x] Test README gate met (AUTH-T01 … AUTH-T60)
- [x] Pipeline checks P01–P10 written and passing
- [x] Full suite for all modules passing
- [x] Module architecture file shows everything ✅ and matches the code
- [x] Module Implementation Report (below) filled with real output

## 7. Module Implementation Report

**Final folder structure** (`apps/core/crowdraise/`)
- `accounts/`: `User` (with `status_before_suspension`), `status.py` (`set_status`, transition table, status, deactivation and guard registries).
- `auth/`: `models.py` (`RefreshToken`, `EmailToken`, `SocialAccount`, `AdminProfile`); `jwt.py`, `authentication.py`, `permissions.py`, `access.py`; `registration.py`, `login.py`, `sessions.py`, `credentials.py`, `passwords.py`, `tokens.py`, `mail.py`; `social.py` and `oauth/` (`base`, `fake`, `oidc`); `deactivation.py`; `admins.py`, `admin_views.py`; `mfa.py`, `enrollment.py`, `mfa_views.py`; `me.py`, `next_step.py`, `cookies.py`, `schema.py`, `views.py`, `serializers.py`, `urls.py`; migrations `0001`-`0004`.
- `apps/realtime/app/`: `user_token.py`, `core_client.py`, `ws.py` (`Revocations`, `Hub.revoke_user`), `close_codes.py`; `apps/realtime/README.md`.
- Tests: `auth/tests/` (11 test files, 264 tests, including `test_auth_pipeline.py`) and `apps/realtime/tests/test_auth_tokens.py` (15).

**Configuration** (`infra/.env.example`, all with defaults): `JWT_SIGNING_KEY`, `AUTH_ACCESS_TTL_SECONDS=900`, `AUTH_REFRESH_TTL_DAYS=14`, `AUTH_ADMIN_SESSION_HOURS=12`, `AUTH_LOCKOUT_THRESHOLD/WINDOW_MINUTES/MINUTES=5/15/15`, `AUTH_VERIFY_EMAIL_TTL_HOURS`, `AUTH_RESET_TTL_MINUTES`, `AUTH_RESEND_PER_HOUR`, `AUTH_RESET_PER_HOUR`, `AUTH_COOKIE_SECURE`, `AUTH_SIGNUP_TOKEN_TTL_MINUTES`, `AUTH_OAUTH_REDIRECT_URIS`, `GOOGLE_CLIENT_ID/SECRET`, `LINKEDIN_CLIENT_ID/SECRET`. New dependency: `pyotp` (and `openapi-spec-validator` for tests).

**Pipeline checks and real results** (`apps/core/crowdraise/auth/tests/test_auth_pipeline.py`)
- P01 web journey, P02 mobile journey, P03 social then password, P04 password change with two devices, P05 admin journey (createadmin, enrol, invite, accept, grant, suspend, reactivate), P06 2FA lock then recovery code, P07 self-deactivation, P08 no secrets in logs, events, notifications or audit (two tests: user journeys, admin journeys), P09 OpenAPI contract (validated with `openapi-spec-validator`, every endpoint and the error examples present): `10 passed`.
- P10 `make test`: `755 passed` (Core), `64 passed, 18 deselected` (AI), `44 passed` (realtime); `make lint` and mypy clean.
- P04, P05 and P07 check the socket effect through the `session.revoked` publish (the test suite mocks `rt.publish`); that the real gateway then closes the sockets is checked by T59 and by T60 (real Core and gateway processes: logout-all closed in 0.10 s, suspension closed the socket).
- Smoke run against the Docker stack: see `tests/README.md` section 8.

**Integration points registered so far**
- Core `apps.py`: OAuth providers `oauth_google` and `oauth_linkedin`; `social_providers` public-config entry; the audit role resolver (`super_admin` for Super Admins); the `/auth/me` extension (`admin` block); the `createadmin` hook that creates the profile.
- Registries other modules fill: `register_next_step_resolver`, `register_status_hook`, `register_deactivation_hook`, `register_deactivation_guard`. None is used by another module yet: ONBD (next steps, KYC image retention), CNTR (suspension holds on active contracts) and ADMN still have to register theirs.
- The platform event pattern now allows digits after the first dot (`admin.2fa_locked`).

**How to run, test and extend**
- Run: `make up-app`, then `docker exec crowdraise-core-1 python manage.py migrate` (the entrypoint does not migrate), and `createadmin --email ... --super --password-stdin`.
- Test: `make test` (Core, AI, realtime); `make lint`. Test helpers: `AdminFactory` (enrolled by default; `enrolled=False` for the first-login state), `signed_in` (does both sign-in steps for admins), `totp_now`, `force_mfa`.
- Add an admin area: append it to `PERMISSION_AREAS` in `auth/models.py` (the database constraint reads the list, so add a migration), then protect the views with `(*ADMIN_BASE_PERMISSIONS, HasAdminPermission("<area>"))`.
- Add a next-step resolver: `register_next_step_resolver(fn, priority=...)` in the module's `apps.py`. Add a deactivation guard: `accounts.status.register_deactivation_guard(fn)` returning a message when the user cannot deactivate yet; a deactivation hook runs after the account is anonymised.
- A status change always goes through `set_status(user, new, actor=, reason=)`; it locks the row, audits, emits `user.status_changed`, revokes sessions on suspend and deactivate and pushes `session.revoked`.

**Known limitations and risks**
- No self-service authenticator reset: a Super Admin deactivates the admin and invites them again.
- The real Google and LinkedIn endpoints were never called (no client credentials here); the adapters are tested against stubbed discovery, JWKS and token responses. LinkedIn does not receive a PKCE verifier because its discovery document does not advertise PKCE.
- Social sign-in is refused for admins (`403 admin_password_only`), by design.
- The auth throttle (10 requests a minute per address) applies to every public auth endpoint, so a smoke run that exceeds it gets 429.
- The Docker `core` container does not run migrations on start; a stack started from older images needs `migrate`.
- The fake email provider relays to Mailpit only when `EMAIL_FAKE_SMTP=true`.
- The gateway's revocation listener is one Redis subscription per gateway instance; if it loses Redis it stops and sockets then close only at token expiry (logged as `rt.revocation_listener_failed`).
- CI (ClamAV, MinIO, venv sync for the new packages) was deferred by agreement and is not updated.
