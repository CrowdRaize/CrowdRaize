# AUTH-F02: Password login, lockout and access tokens

Module: AUTH (Authentication & Authorization)   Order: 2 of 10   Size: M
Depends on: AUTH-F01, PLAT-F07, PLAT-F10   Unlocks: AUTH-F03

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
**Do not write new tests for this feature** (A-33). AUTH's tests are written after AUTH-F11 from `tests/README.md`. Build the feature, check every item in Section 7, and keep `make test`, `make lint` and the type check green.
Before writing code: read `architecture/auth-module.md` and the Implementation Report of AUTH-F01 (and PLAT-F10, PLAT-F15 for the throttles and the token format the gateway already accepts). Reuse `validate_password`, `crowdauth` services and `audit.record`. Do not implement anything outside this file's scope.

## 1. Goal
Let a verified user sign in with email and password on web or mobile and receive a short-lived access token plus a refresh token, with brute-force protection (spec M1.2, §6.2). This feature also provides the DRF authentication class that every later endpoint uses to recognise the caller (moved here from AUTH-F04 because AUTH-F03's logout-all and session list need an authenticated user).

## 2. Context From Earlier Work
- AUTH-F01: app `crowdauth`, Argon2id hasher, `EmailToken`, `send_token_email`, register/verify endpoints; users reach `pending_onboarding` after verifying.
- PLAT-F04: `User` with `status`, `token_version`, `email_verified_at`.
- PLAT-F10: `AuthIPThrottle`, `GlobalUserThrottle`, the trusted-proxy client-IP helper.
- PLAT-F15: the gateway currently accepts HS256 tokens signed with `JWT_SIGNING_KEY` with claims `sub`, `typ="access"`, `exp`. Your tokens must keep these claims so the gateway still works until AUTH-F08.
- PLAT-F06: `audit.record`.
- Check that these exist. If anything is missing or different, stop and report.

## 3. Requirements

### Functional (spec M1.2, §6.2, §8 M1)
1. **User lockout fields** (migration in `accounts`, owned by AUTH): `failed_login_count` PositiveSmallIntegerField default 0, `last_failed_login_at` DateTimeField null, `locked_until` DateTimeField null.
2. **RefreshToken model** (`crowdauth.models.RefreshToken(BaseModel)`): `user` FK CASCADE, `family_id` UUID indexed, `jti` UUID unique, `token_hash` CharField(64) unique, `user_agent` CharField(300) blank, `ip` GenericIPAddressField null, `mfa` BooleanField default False (used by AUTH-F11), `family_started_at` DateTimeField, `expires_at`, `last_used_at` null, `revoked_at` null, `revoked_reason` CharField(40) blank (`rotated`, `logout`, `logout_all`, `reuse_detected`, `password_changed`, `status_changed`, `session_revoked`), `replaced_by` FK self null. Index `(user, revoked_at)`.
3. **Access tokens** `crowdauth.jwt`:
   - `mint_access(user, *, family_id) -> (token, expires_in)`: HS256 with `JWT_SIGNING_KEY` (PyJWT), claims `sub` (user id), `jti` (uuid4), `tv` (user.token_version), `fam` (family id), `typ="access"`, `iat`, `exp = iat + AUTH_ACCESS_TTL_SECONDS` (default 900). No role, status or email in the token.
   - `decode_access(token) -> dict`: verifies signature, `exp` (10 s leeway), `typ == "access"`, required claims; any failure raises `AuthenticationFailed` mapped to `401 unauthenticated` ("Sign in again."); an expired token uses `401 token_expired`.
4. **Refresh tokens** `crowdauth.sessions.start_session(user, request, *, mfa=False) -> (raw_refresh, RefreshToken)`: raw = `secrets.token_urlsafe(32)`; stores SHA-256; new `family_id`; `expires_at = now + AUTH_REFRESH_TTL_DAYS` (default 14); `user_agent` (truncated to 300) and client IP from the PLAT-F10 helper.
5. **`JWTAuthentication`** (`crowdauth.authentication.JWTAuthentication`, DRF `BaseAuthentication`):
   - Reads `Authorization: Bearer <token>`; no header → returns `None` (anonymous).
   - `decode_access`, then loads the user by `sub` (one query; `select_related` nothing else). Missing user → `401 unauthenticated`. `tv` ≠ `user.token_version` → `401 token_revoked` ("Your session has ended. Sign in again.").
   - Sets `request.auth` to the claims dict so later features can read `fam`.
   - `authenticate_header` returns `Bearer` so 401s carry `WWW-Authenticate: Bearer`.
   - Not yet the global default (AUTH-F04 makes it default); use it explicitly on AUTH views that need a user.
6. **Login** `POST /api/v1/auth/login` (public, `AuthIPThrottle` + `GlobalUserThrottle`, `gate_exempt = True`), body `{"email","password"}`, header `X-Client: web|mobile` (missing or other value → `400 validation_error` on `details.fields.x_client`):
   1. Normalise email; load the user (`select_for_update` inside a transaction).
   2. Unknown email → run `check_password` against a fixed dummy Argon2 hash (constant time), audit `auth.login_failed` with `target_type="auth"`, `target_id="unknown"`, `data={"reason":"unknown_email"}`, respond `401 invalid_credentials` ("Email or password is incorrect.").
   3. `locked_until > now` → `423 account_locked` ("Too many attempts. Try again in 15 minutes.", `details.retry_after_s`), without checking the password.
   4. Wrong password → if `last_failed_login_at` is older than `AUTH_LOCKOUT_WINDOW_MINUTES` (15), reset the counter to 0 first; increment `failed_login_count`, set `last_failed_login_at`; audit `auth.login_failed` (`target_type="user"`, `data={"reason":"bad_password","count":n}`). If the count reaches `AUTH_LOCKOUT_THRESHOLD` (5): set `locked_until = now + AUTH_LOCKOUT_MINUTES` (15), audit `auth.locked`, respond `423 account_locked`; otherwise `401 invalid_credentials`.
   5. Correct password, then status checks: `deactivated` → `401 invalid_credentials` (and count as a failure); `pending_email` → `403 email_unverified` with `details.resend_url="/api/v1/auth/verify-email/resend"`; `suspended` → `403 account_suspended` ("This account is suspended. Contact support."). Other statuses (`pending_onboarding`, `pending_verification`, `rejected`, `active`) may log in.
   6. Success: reset `failed_login_count=0`, `locked_until=None`; if the stored hash needs an upgrade (`check_password` setter), re-hash; `start_session`; mint access; audit `auth.login_succeeded` (`data={"client":"web|mobile","method":"password"}`).
   7. Response `200 {"access_token","token_type":"Bearer","expires_in":900,"user":{...}}` where `user` is `UserSummarySerializer` (`id, email, full_name, role, status, country, email_verified_at`; AUTH-F04 adds `next_step` and `has_password`). Web (`X-Client: web`): refresh token in cookie `cr_refresh` (HttpOnly, `Secure` unless `AUTH_COOKIE_SECURE=false` for local http, `SameSite=Strict`, `Path=/api/v1/auth`, `Max-Age` = refresh TTL), not in the body. Mobile: `"refresh_token": "<raw>"` in the body, no cookie.
   - Pitfall: the failure counter, the lock and the `auth.login_failed` audit entry must be **committed** although the request fails. Let the service return an outcome and raise the `DomainError` only after the `transaction.atomic()` block has exited.
7. Admin users log in here too for now; AUTH-F11 adds the second factor and the web-only rule. Do not special-case admins in this feature.
8. Settings/env (in `.env.example` with comments): `JWT_SIGNING_KEY` (already from PLAT-F15; require ≥32 bytes, `ImproperlyConfigured` otherwise), `AUTH_ACCESS_TTL_SECONDS=900`, `AUTH_REFRESH_TTL_DAYS=14`, `AUTH_LOCKOUT_THRESHOLD=5`, `AUTH_LOCKOUT_WINDOW_MINUTES=15`, `AUTH_LOCKOUT_MINUTES=15`, `AUTH_COOKIE_SECURE=true`.
9. Logging: never log the password, tokens or the `Authorization` header; check `redact()` covers `access_token`, `refresh_token`, `password` keys and the `cr_refresh` cookie.

### Business and validation rules
- Lockout: 5 failures within 15 minutes lock for 15 minutes → `423 account_locked` with `details.retry_after_s`; success resets (module rule 4).
- Error codes exactly: `invalid_credentials` 401, `email_unverified` 403, `account_suspended` 403, `account_locked` 423 (module rule 5).
- Access JWT 15 min; roles and status are never read from claims (module rule 6).
- Web refresh token only in the `cr_refresh` cookie; mobile in the body (module rule 8).

### Non-functional
- Login p95 < 400 ms locally; unknown-email and wrong-password responses take about the same time (both run one Argon2 verification). Report measured timings for both paths (20 calls each).

### Out of scope
- Refresh, logout and session list (AUTH-F03), default permission classes and `/auth/me` (AUTH-F04), admin 2FA (AUTH-F11), gateway verification (AUTH-F08).

## 4. Design
- **HS256 with the shared `JWT_SIGNING_KEY`**: one issuer, verifiers are Core and our own gateway. Rejected: RS256 (key distribution adds nothing here).
- **`tv` claim + DB check** gives instant global sign-out (logout-all, password change, suspension) without a token denylist.
- **`fam` claim** links each access token to its refresh family so AUTH-F03 can mark the current session and AUTH-F11 can check the MFA flag.
- **Row lock on login** makes the failure counter correct under parallel guessing.
- Lockout reveals that an account exists; the spec requires the explicit 423, so this is accepted and rate-limited by IP.

```
POST /api/v1/auth/login   X-Client: web
{"email":"ada@example.com","password":"correct horse battery staple"}
→ 200 Set-Cookie: cr_refresh=<raw>; HttpOnly; Secure; SameSite=Strict; Path=/api/v1/auth; Max-Age=1209600
{"access_token":"eyJ...","token_type":"Bearer","expires_in":900,
 "user":{"id":"8f1...","email":"ada@example.com","full_name":"Ada Lovelace","role":"founder","status":"pending_onboarding","country":null,"email_verified_at":"2026-12-02T10:00:00Z"}}
```

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant C as Client
  participant L as /auth/login
  participant DB as Postgres
  C->>L: email, password, X-Client
  L->>DB: SELECT user FOR UPDATE
  alt locked
    L-->>C: 423 account_locked
  else wrong password
    L->>DB: failed_login_count+1 (lock at 5), audit login_failed
    L-->>C: 401 / 423
  else status blocks login
    L-->>C: 403 email_unverified / account_suspended
  else ok
    L->>DB: reset counter, INSERT RefreshToken(family), audit login_succeeded
    L-->>C: 200 access + refresh (cookie or body)
  end
```

```mermaid
flowchart LR
  F01[AUTH-F01 users + Argon2 ✅] --> LOGIN[/auth/login]
  LOGIN --> SESS[start_session → RefreshToken]
  LOGIN --> JWT[mint_access sub,jti,tv,fam,typ]
  JWTA[JWTAuthentication] --> JWT
  JWTA --> DB[(User.token_version)]
  GW[PLAT-F15 gateway ✅] -.accepts same claims.-> JWT
```

```mermaid
erDiagram
  USER ||--o{ REFRESH_TOKEN : holds
  REFRESH_TOKEN ||--o| REFRESH_TOKEN : replaced_by
  REFRESH_TOKEN {
    uuid id PK
    uuid family_id
    uuid jti UK
    string token_hash UK
    bool mfa
    datetime family_started_at
    datetime expires_at
    datetime revoked_at
    string revoked_reason
  }
```

## 6. Implementation Steps
1. Migration for the three lockout fields on `User`.
2. `RefreshToken` model + migration; `start_session`.
3. `crowdauth.jwt` (add `PyJWT` to Core dependencies) and `JWTAuthentication`.
4. Login service with the ordered checks above; thin view; `UserSummarySerializer` in `crowdauth/api/serializers.py`.
5. Cookie helper `set_refresh_cookie(response, raw)` / `clear_refresh_cookie(response)` (AUTH-F03 reuses them).
6. Settings and `.env.example`; extend `redact()` keys if needed.
7. Run `make test`, `make lint`, mypy; go through Section 7.

## 7. Done when
Check each item yourself and record how in your report. Do not write test files.
- [x] Migrations apply on a fresh database.
- [x] With a verified user from AUTH-F01, `curl -i -X POST localhost:8000/api/v1/auth/login -H 'X-Client: web' -H 'Content-Type: application/json' -d '{"email":"ada@example.com","password":"correct horse battery staple"}'` returns 200, a `cr_refresh` cookie with the attributes above and no `refresh_token` in the body; with `X-Client: mobile` the body has `refresh_token` and there is no cookie.
- [x] Decoding the access token (e.g. `python -c` with PyJWT and the dev key) shows exactly `sub, jti, tv, fam, typ, iat, exp`, `exp - iat == 900`.
- [x] Wrong password 4 times → four `401 invalid_credentials`; the 5th → `423 account_locked` with `retry_after_s` close to 900; the correct password during the lock → still 423.
- [x] An unverified user → `403 email_unverified` with `resend_url`; setting a user to `suspended` in the shell → `403 account_suspended`.
- [x] Unknown email → `401 invalid_credentials`; its timing is within ±30% of a wrong-password attempt (report both numbers).
- [x] A test view (or the shell with DRF's `APIRequestFactory`) using `JWTAuthentication` accepts the token, and returns `401 token_revoked` after `token_version` is incremented in the shell.
- [x] The audit log shows `auth.login_failed` (no email in data), `auth.locked` and `auth.login_succeeded`; no password or token appears in any log line.
- [x] `make test`, `make lint` and mypy pass.

## 8. Definition of Done
- [x] Every item in Section 7 checked and recorded in the report
- [x] Full existing test suite passing (no regressions)
- [x] `architecture/auth-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [x] `progress.md` updated
- [x] Implementation Report (Section 9) filled with real command output
- [x] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report

**Files**
- `accounts/models.py` + migration `accounts/0002_user_lockout_fields.py`: `failed_login_count`, `last_failed_login_at`, `locked_until`.
- `auth/models.py` + `auth/migrations/0002_refresh_token.py`: `RefreshToken` (family, jti, SHA-256 token hash, expiry, revocation, `replaced_by`). F03 builds on it.
- `auth/errors.py`, `auth/jwt.py`, `auth/cookies.py`, `auth/authentication.py`, `auth/sessions.py` (`hash_refresh_token`, `request_ip`, `start_session`), `auth/login.py`.
- `auth/serializers.py`, `views.py`, `urls.py`: `LoginView` at `auth/login`, appended to F01's flat files (no `api/` package).
- `platform/exceptions.py`: 401 mapping now keeps custom codes (`token_expired`, `token_revoked`) and sets `WWW-Authenticate`. `platform/logging.py`: `cr_refresh` is redacted.
- `config/settings.py`, `infra/.env.example`, `infra/docker-compose.yml`, `.github/workflows/ci.yml`: `JWT_SIGNING_KEY` is now required at import (CI generates one; the docker smoke step passes one), plus `AUTH_*` settings, `CORS_ALLOW_CREDENTIALS`, `x-client` CORS header.

**Done-when checks (local runserver, throwaway users, password "correct horse battery staple")**
- Migrations applied (accounts.0002, crowdauth.0001/0002).
- Web login: 200, `Set-Cookie: cr_refresh=...; HttpOnly; Max-Age=1209600; Path=/api/v1/auth; SameSite=Strict; Secure`, no `refresh_token` in body. Mobile: `refresh_token` in body, no cookie. Missing `X-Client`: 400 with `details.fields.x_client`.
- Token claims exactly `exp, fam, iat, jti, sub, tv, typ`; exp-iat = 900.
- Wrong password x4: 401 `invalid_credentials`; 5th: 423 `account_locked`, `retry_after_s` 900 (then 899); correct password while locked: 423.
- Unverified: 403 `email_unverified` with `resend_url`; suspended: 403 `account_suspended`.
- Timing (n runs each, lock reset first): success median 45.1 ms, wrong password 40.7 ms, unknown email 33.2 ms (unknown email is 18% faster than wrong password, inside the ±30% bound).
- `JWTAuthentication` via `APIRequestFactory`: valid 200; missing/garbage/wrong typ/wrong key/Basic: 401 `unauthenticated`; expired: 401 `token_expired`; after `token_version` bump: 401 `token_revoked`; all with `WWW-Authenticate: Bearer`.
- Audit: `auth.login_failed` (no email in data; unknown email target `auth/unknown`), `auth.locked`, `auth.login_succeeded`; `audit.verify()` valid. Server log scan found no password, token or cookie value.
- `make test`: Core 444 passed, AI 64 passed (18 deselected), realtime 29 passed, exit 0. `make lint`: clean (ruff, format, mypy, env-example OK). `make security`: no fixable vulnerabilities.

**Notes for the next engineer**
- Login runs under `select_for_update`; the outcome is returned and the `DomainError` is raised after the atomic block so counters, locks and audit rows commit. Do not raise inside it.
- Unknown/no-password users burn one Argon2 verify (`_dummy_hash`) to keep timing level.
- Reuse `cookies.set_refresh_cookie/clear_refresh_cookie` and `sessions.start_session` from other flows (F03, F06, F11).
- Dev: the 10/min `AuthIPThrottle` is shared in Redis; set `THROTTLE_AUTH_IP=1000/min` for manual checks.

**Deviations / follow-ups**
- Login audit also records reasons `email_unverified`, `suspended`, `no_password` beyond the spec.
- `Idempotency-Key` is still missing from CORS allow headers (latent gap, not F02).
- Unknown-email timing is about 18% faster than a wrong password (33.2 vs 40.7 ms), inside the 30% bound but not identical (the DB row lock is skipped).
