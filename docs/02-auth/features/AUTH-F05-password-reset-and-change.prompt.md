# AUTH-F05: Password reset and change

Module: AUTH (Authentication & Authorization)   Order: 5 of 10   Size: S
Depends on: AUTH-F04, PLAT-F16   Unlocks: —

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
**Do not write new tests for this feature** (A-33). AUTH's tests are written after AUTH-F11 from `tests/README.md`. Build the feature, check every item in Section 7, and keep `make test`, `make lint` and the type check green.
Before writing code: read `architecture/auth-module.md` and the Implementation Reports of AUTH-F01 to AUTH-F04. Reuse `issue_email_token` / `consume_email_token`, `send_token_email` and `TOKEN_EMAILS`, `validate_password`, `revoke_all`, `mint_access`, `notify`. Do not implement anything outside this file's scope.

## 1. Goal
Let users recover a forgotten password with a one-hour, single-use email link, and change their password while signed in. A changed password signs out every other device, and the user always gets a security email (spec M1.5, §6.2).

## 2. Context From Earlier Work
- AUTH-F01: `EmailToken` (purpose `reset_password` already in choices), `issue_email_token(user, purpose, ttl)`, `consume_email_token(raw, purpose)` (resend_url for reset = `/api/v1/auth/password/reset`), `send_token_email`, `TOKEN_EMAILS`, `validate_password(password, email=...)`.
- AUTH-F02: lockout fields on `User`; `mint_access(user, family_id=...)`.
- AUTH-F03: `revoke_all(user, reason)` (bumps `token_version`, revokes families, publishes `session.revoked`), `revoke_family`.
- AUTH-F04: default auth and gate; `request.auth["fam"]`.
- PLAT-F16: `notify`, `CATALOG`, pinned catalogue test.
- Check that these exist. If anything is missing or different, stop and report.

## 3. Requirements

### Functional (spec M1.5, §6.2)
1. **Token email** for `reset_password`: add to `TOKEN_EMAILS` subject "Reset your password", body "Use this link to choose a new CrowdRaise password. It works for 1 hour and only once. If you didn't ask for this, you can ignore this email." Link `FRONTEND_BASE_URL + "/reset-password?token=<raw>"`.
2. **Catalogue**: add `security.password_changed` → `EventSpec(title="Your password was changed", channels={"email"}, mandatory=True)` to PLAT-F16's `CATALOG` and to its pinned test list (extension, not weakening).
3. **Request reset** `POST /api/v1/auth/password/reset` (public, `AuthIPThrottle` + `GlobalUserThrottle`, `gate_exempt = True`) body `{"email"}` → always `202 {"message": "If an account exists for this email, we've sent a reset link."}`. Sends a link only when the user exists, is not `deactivated` and not `suspended`, and at most 3 per hour per email (Redis counter like the resend in AUTH-F01; extra requests silently dropped). TTL `AUTH_RESET_TTL_MINUTES=60`. Issuing a new token invalidates older unused reset tokens (already done by `issue_email_token`). Run one Argon2 hash on every path so timing does not differ. No audit for the request (no account change); log `auth.password_reset_requested` at INFO with `user_id` only when sent.
4. **Confirm reset** `POST /api/v1/auth/password/reset/confirm` (public, throttled, `gate_exempt = True`) body `{"token","new_password"}`:
   - `consume_email_token(token, "reset_password")` → `400 token_invalid` with `details.resend_url` when invalid.
   - `validate_password(new_password, email=user.email)` → `400 weak_password`. Validate **before** consuming the token so a weak password does not burn the link (look the token up, validate, then consume in the same transaction).
   - Set the password (Argon2id), clear `failed_login_count` and `locked_until`, call `revoke_all(user, "password_changed")`, audit `auth.password_reset`, `notify(user.id, "security.password_changed", body="Your CrowdRaise password was changed. If this wasn't you, reset it now and contact support.", path="/forgot-password", dedupe_key=f"pwchange:{user.id}:{now_iso}")`.
   - A `pending_email` user who completes a reset has proven the email: also set `email_verified_at` and move status to `pending_onboarding` (A; through the status service once AUTH-F07 exists; write the field directly here and leave a comment pointing to F07).
   - Response `200 {"message": "Your password was changed. Sign in with your new password."}` (no tokens; the client signs in again).
5. **Change password** `POST /api/v1/auth/password/change` (authenticated, gate allows `/auth/*`) body `{"current_password","new_password"}`:
   - The user has no usable password (social-only, `has_password=false`) → `400 no_password_set` ("Use 'Forgot password' to set a password first.").
   - Wrong `current_password` → `400 validation_error` with `details.fields.current_password = ["Your current password is incorrect."]`; counts toward the login lockout (same counter and lock as AUTH-F02, committed even though the request fails).
   - `new_password` equal to the current one → `400 validation_error` on `new_password` ("Choose a different password."); policy failures → `400 weak_password`.
   - Success, in one transaction: set the password; `token_version += 1`; revoke every family **except** the current one (`request.auth["fam"]`, reason `password_changed`); mint a fresh access token for the current family (the old one is now stale because `tv` changed); audit `auth.password_changed`; notify `security.password_changed` as above; on commit `rt.publish(f"user:{user.id}", "session.revoked", {"reason":"password_changed"})`.
   - Response `200 {"access_token","token_type":"Bearer","expires_in"}` (the refresh token and cookie stay as they are).
6. OpenAPI examples for `token_invalid`, `weak_password`, `no_password_set`, `validation_error`.
7. Env: `AUTH_RESET_TTL_MINUTES=60`, `AUTH_RESET_PER_HOUR=3`.

### Business and validation rules
- Reset request always 202 (no enumeration) (module rule).
- Reset link: 1 hour, single use, newest only (§6.2 [A]).
- Confirm revokes all refresh families and bumps `token_version` (module rule).
- Change keeps the current session and revokes all others (module rule).
- `security.password_changed` email is mandatory (module rule).

### Non-functional
- Reset request p95 similar for known and unknown emails (report both).

### Out of scope
- Setting a first password for social-only users through a dedicated endpoint (they use reset), web screens (frontend engineer).

## 4. Design
- **Reuse AUTH-F01's token machinery** with a different purpose and TTL. Rejected: a separate reset-token table.
- **Return a new access token on change** because bumping `tv` is the only way to cut other devices' access tokens immediately; the current device continues seamlessly.

```
POST /api/v1/auth/password/change   Authorization: Bearer eyJ...
{"current_password":"correct horse battery staple","new_password":"a much longer new passphrase"}
→ 200 {"access_token":"eyJ...new","token_type":"Bearer","expires_in":900}
```

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant C as Client
  participant API as Core
  participant M as Mail
  C->>API: POST /password/reset {email}
  API-->>M: on_commit token email (1 h)
  API-->>C: 202 (always)
  C->>API: POST /password/reset/confirm {token, new_password}
  API->>API: validate → consume token → set password → revoke_all
  API-->>M: security.password_changed (mandatory)
  API-->>C: 200
```

```mermaid
flowchart LR
  F01[AUTH-F01 EmailToken + mail ✅] --> RESET[reset request / confirm]
  F03[AUTH-F03 revoke_all ✅] --> RESET
  F03 --> CHANGE[password change: keep current family]
  CHANGE --> JWT[AUTH-F02 mint_access ✅]
  RESET --> NOTIFY[PLAT-F16 notify ✅]
  CHANGE --> NOTIFY
```

## 6. Implementation Steps
1. Extend `TOKEN_EMAILS`; add the catalogue entry and update the pinned list.
2. Services `request_reset`, `confirm_reset`, `change_password` in `crowdauth/services/passwords.py`.
3. Views, URLs, serializers, OpenAPI examples; env vars.
4. Run `make test`, `make lint`, mypy; go through Section 7.

## 7. Done when
Check each item yourself and record how in your report. Do not write test files.
- [x] Reset request for a known and an unknown email both return the same 202 body; only the known one produces a Mailpit "Reset your password" email.
- [x] Confirm with a weak password → `400 weak_password`, and the same token still works afterwards with a strong password → 200; reusing it → `400 token_invalid`.
- [x] After the reset, the old password fails, the new one logs in, every earlier refresh token fails, and Mailpit shows "Your password was changed".
- [x] A locked account (5 bad logins) can reset and then log in at once.
- [x] With two sessions (two logins), `password/change` from session A returns a new access token; session A keeps working with its refresh token and the new access token; session B's refresh token fails and its access token gets `401 token_revoked`.
- [x] Wrong current password → 400 on `current_password`; a social-only user (set `set_unusable_password()` in the shell) → `400 no_password_set`.
- [x] The audit log has `auth.password_reset` and `auth.password_changed` with ids only; no token or password in logs.
- [x] `make test` (incl. the extended catalogue test), `make lint` and mypy pass.

## 8. Definition of Done
- [x] Every item in Section 7 checked and recorded in the report
- [x] Full existing test suite passing (no regressions)
- [x] `architecture/auth-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [x] `progress.md` updated
- [x] Implementation Report (Section 9) filled with real command output
- [x] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report

**Files**
- `auth/credentials.py` (service layer: `request_reset`, `confirm_reset`, `change_password`; its first version landed in the earlier sweep commit `af6bdf3`, I reviewed it and added `_validate_new` so weak-password errors are filed under `new_password`).
- `auth/serializers.py`, `views.py`, `urls.py`: `PasswordResetView`, `PasswordResetConfirmView` (public, gate-exempt, throttled via `PublicAuthView`) and `PasswordChangeView` (`AuthenticatedAuthView`), with OpenAPI examples for `token_invalid`, `weak_password`, `no_password_set`, `validation_error`, `account_locked`.
- Already in place from the earlier commits and used as is: `TOKEN_EMAILS[reset_password]`, catalogue `security.password_changed` plus the pinned test list, `sessions.revoke_other_families`, `AUTH_RESET_TTL_MINUTES` / `AUTH_RESET_PER_HOUR` in settings, `.env.example` and compose.

**Done-when checks** (real server on :8010, Celery worker, Mailpit via `EMAIL_FAKE_SMTP=true`, throwaway users removed afterwards)
- Reset request: same 202 body for known and unknown email; exactly one "Reset your password" mail, only for the known one. Suspended user: no mail. Five requests for one email: 3 mails (limit works).
- Confirm with `password1234`: 400 `weak_password` under `details.fields.new_password`; the same token then works (200); reuse gives 400 `token_invalid` with `resend_url`.
- After the reset: old password 401, new password logs in, the earlier refresh token fails, the earlier access token gets `token_revoked`, and the "Your password was changed" mail arrives.
- Locked account (5 bad logins, 423): reset works, login succeeds at once. `pending_email` user: reset moves them to `pending_onboarding` with `email_verified_at` set.
- Change with two sessions: new access token returned (`access_token, token_type, expires_in`); A's new access token and refresh token work, A's old access token is `token_revoked`, B's refresh token fails and B's access token is `token_revoked`; the change mail arrives.
- Wrong current password: 400 on `current_password`; 5 wrong attempts give 400 x4 then 423 (shared lockout counter). Same password: 400 on `new_password`; weak: `weak_password`. Social-only user (`set_unusable_password`): 400 `no_password_set`, and `/auth/me` shows `has_password: false`.
- Audit has `auth.password_reset` and `auth.password_changed` with `data {}` (ids as target only). No token, link or password appears in the server or worker logs (grep count 0).
- Reset request timing, median / p95 over 12 calls: known email 36.5 / 43.7 ms, unknown email 36.7 / 55.1 ms.
- `make test`: Core 472 passed, AI 64 passed (18 deselected), realtime 29 passed. Ruff, format and mypy are clean for `crowdraise/auth`; `make lint` currently reports errors only in the untracked `platform/tests/pipeline/conftest.py`, which belongs to another session.

**Notes for the next engineer**
- A weak new password during confirm raises inside the same transaction as the token consume, so the "used" mark rolls back and the link stays valid.
- Change returns the outcome from the atomic block and raises afterwards, so a wrong current password still commits the lockout counter.
- `confirm_reset` writes `status` directly for `pending_email` users; AUTH-F07's status service should take that over.

**Known limitations and follow-ups**
- The reset limiter fails closed when Redis is down (no mail is sent), by design.
- `weak_password` from F01 registration is still filed under `details.fields.password`; reset and change use `new_password`.
