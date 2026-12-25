# AUTH-F03: Refresh rotation, reuse detection and sessions

Module: AUTH (Authentication & Authorization)   Order: 3 of 10   Size: M
Depends on: AUTH-F02, PLAT-F16, PLAT-F15   Unlocks: AUTH-F04

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
**Do not write new tests for this feature** (A-33). AUTH's tests are written after AUTH-F11 from `tests/README.md`. Build the feature, check every item in Section 7, and keep `make test`, `make lint` and the type check green.
Before writing code: read `architecture/auth-module.md` and the Implementation Reports of AUTH-F01 and AUTH-F02. Reuse `RefreshToken`, `start_session`, `mint_access`, `JWTAuthentication`, the cookie helpers and `UserSummarySerializer`. Do not implement anything outside this file's scope.

## 1. Goal
Keep people signed in safely for up to 14 days by rotating the refresh token on every use, and detect a stolen refresh token: if an old token is used again, the whole session (family) is revoked and the user is warned (spec M1.3, FR1.1.2, §6.2). Users can log out of this device or all devices, and see and end their sessions.

## 2. Context From Earlier Work
- AUTH-F02: `RefreshToken` (`family_id`, `jti`, `token_hash`, `mfa`, `family_started_at`, `expires_at`, `last_used_at`, `revoked_at`, `revoked_reason`, `replaced_by`), `start_session`, `mint_access(user, family_id=...)`, `JWTAuthentication` (sets `request.auth["fam"]`), `set_refresh_cookie` / `clear_refresh_cookie`, `UserSummarySerializer`.
- PLAT-F07: `events.emit`. PLAT-F16: `notify` and catalogue entry `security.refresh_reuse` (email, mandatory). PLAT-F15: `rt.publish`.
- Check that these exist. If anything is missing or different, stop and report.

## 3. Requirements

### Functional (spec M1.3, FR1.1.2, §6.2)
1. **Reading the presented refresh token**: `X-Client: web` → cookie `cr_refresh`; `X-Client: mobile` → body `{"refresh_token"}`. Missing `X-Client` → `400 validation_error`. For web, requiring the custom `X-Client` header on these cookie endpoints is the CSRF defence (a cross-site form cannot set it), together with `SameSite=Strict`.
2. **Refresh** `POST /api/v1/auth/token/refresh` (public, `AuthIPThrottle` + `GlobalUserThrottle`, `gate_exempt = True`), service `crowdauth.sessions.rotate(raw, request)` in one transaction:
   1. Find the row by `token_hash` with `SELECT ... FOR UPDATE`. Not found or `expires_at <= now` → `401 invalid_refresh_token` ("Sign in again."); web response also clears the cookie.
   2. Row already revoked (`revoked_at` set) → **reuse detected**: revoke every non-revoked row of that family (`revoked_reason="reuse_detected"`), emit `auth.refresh_reuse_detected` `{"user_id","family_id"}`, audit `auth.refresh_reuse_detected`, `notify(user.id, "security.refresh_reuse", body="Someone used an old sign-in token for your CrowdRaise account, so we signed that device out. If this wasn't you, change your password.", path="/settings/security", dedupe_key=f"reuse:{family_id}")`, respond `401 refresh_reuse_detected` and clear the cookie.
   3. User not allowed to hold a session (`status` in `suspended`, `deactivated`) → revoke the family (`status_changed`), `401 invalid_refresh_token`.
   4. Otherwise: revoke the presented row (`revoked_reason="rotated"`), create the successor in the same family with a new `jti` and raw token, copying `family_started_at`, `mfa`, `user_agent` and the current IP, `expires_at = now + AUTH_REFRESH_TTL_DAYS` (sliding; AUTH-F11 caps admin families), set the old row's `replaced_by`, set `last_used_at=now` on the new row; mint a new access token with the same `fam`.
   5. Response like login: `200 {"access_token","token_type","expires_in","user"}` + new cookie (web) or `refresh_token` in the body (mobile).
   - Pitfall: the revocations in steps 2 and 3 must be **committed** even though the request fails. Return a result from the service and raise the `DomainError` only after the `transaction.atomic()` block has exited; raising inside it would roll the revocation back.
   - Concurrency: two simultaneous refreshes with the same token → the row lock serialises them; the first rotates, the second sees a revoked row and is treated as reuse (module rule). This is intended.
3. **Logout** `POST /api/v1/auth/logout` (public auth, `gate_exempt = True`): revoke the presented refresh token's family (`revoked_reason="logout"`) if found; unknown or missing token is fine. Always `204`; web clears the cookie.
4. **Logout-all** `POST /api/v1/auth/logout-all` (`JWTAuthentication`, authenticated, `gate_exempt = True`): service `crowdauth.sessions.revoke_all(user, reason)` → `token_version += 1`, revoke every live row (`revoked_reason=reason`), audit `auth.logout_all`, then on commit `rt.publish(f"user:{user.id}", "session.revoked", {"reason": reason})` (the gateway acts on it in AUTH-F08). `204`; web clears the cookie. `revoke_all` is the shared helper later features call (password change, suspension, deactivation).
5. **Session list** `GET /api/v1/auth/sessions` (authenticated, `gate_exempt = True`) → `200 {"results": [...], "next_cursor": null}` (not paginated in practice: max 50 live families, newest first) with one entry per live family (its latest non-revoked row): `{"id": <family_id>, "user_agent", "ip", "created_at": <family_started_at>, "last_used_at", "current": <family_id == request.auth["fam"]>, "mfa"}`.
6. **Revoke one session** `DELETE /api/v1/auth/sessions/{family_id}` (authenticated, `gate_exempt = True`): revoke that family (`session_revoked`) → `204`. A family of another user or unknown → `404 not_found`. Revoking the current family is allowed (the client then behaves as logged out; web clears the cookie).
7. **Cleanup job**: daily Celery beat task `crowdauth.purge_refresh_tokens` at 04:00 UTC deletes rows whose `expires_at` (or `revoked_at`) is older than 30 days. Families are kept long enough for reuse detection within the token lifetime.
8. Catalogue: confirm `security.refresh_reuse` exists in PLAT-F16's catalogue (email, mandatory); if the event name differs, use the existing name and report it.

### Business and validation rules
- Refresh token: opaque 256-bit, 14 days, rotates on every use; reuse revokes the whole family, emits `auth.refresh_reuse_detected` and sends a mandatory security email (module rule 7).
- Logout revokes the current family; logout-all increments `token_version` and revokes all families (module rule 9).
- Another user's session id → 404 (module rule 11).

### Non-functional
- Refresh p95 < 100 ms locally (no Argon2). Report a measured number.

### Out of scope
- Gateway socket closing on revocation (AUTH-F08), admin session cap and MFA flag (AUTH-F11), password-change revocation (AUTH-F05 calls `revoke_all`).

## 4. Design
- **Rotation with families** (OAuth 2.0 Security BCP refresh-token rotation). Rejected: long-lived non-rotating tokens (theft undetectable).
- **Strict reuse rule with no grace window**: simpler and safer; a client that fires two refreshes at once is logged out, so the frontend serialises refreshes (FE spec F-04 single-flight).
- **Session = family** so "sign out this device" maps to one id that survives rotations.

```
POST /api/v1/auth/token/refresh   X-Client: mobile
{"refresh_token":"m0b1..."}
→ 200 {"access_token":"eyJ...","token_type":"Bearer","expires_in":900,"refresh_token":"n3w...","user":{...}}
→ 401 {"error":{"code":"refresh_reuse_detected","message":"This session was signed out for your security. Sign in again.","details":{}}}

GET /api/v1/auth/sessions
→ 200 {"results":[{"id":"a7c...","user_agent":"Mozilla/5.0 ...","ip":"203.0.113.7","created_at":"2026-12-01T09:00:00Z","last_used_at":"2026-12-02T10:00:00Z","current":true,"mfa":false}],"next_cursor":null}
```

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant C as Client
  participant R as /auth/token/refresh
  participant DB as Postgres
  C->>R: refresh token T1
  R->>DB: SELECT row(T1) FOR UPDATE
  alt T1 live
    R->>DB: revoke T1 (rotated), INSERT T2 (same family)
    R-->>C: 200 access + T2
  else T1 already revoked
    R->>DB: revoke whole family (reuse_detected)
    R->>DB: outbox auth.refresh_reuse_detected, notify security email
    R-->>C: 401 refresh_reuse_detected
  end
```

```mermaid
stateDiagram-v2
  [*] --> Live: login / rotate
  Live --> Rotated: used once
  Live --> Revoked: logout / logout-all / session delete / status change
  Rotated --> FamilyRevoked: presented again (reuse)
  Live --> Expired: 14 days
```

```mermaid
flowchart LR
  F02[AUTH-F02 RefreshToken, mint_access ✅] --> ROT[rotate]
  ROT --> REUSE[reuse → revoke family + event + email]
  LA[logout-all] --> RA[revoke_all: tv+1, revoke rows]
  RA --> RT[rt.publish session.revoked]
  SL[GET/DELETE /auth/sessions] --> DB[(RefreshToken)]
```

## 6. Implementation Steps
1. Token reading helper (cookie vs body by `X-Client`).
2. `rotate`, `revoke_family`, `revoke_all` in `crowdauth/services/sessions.py`.
3. Views for refresh, logout, logout-all, sessions list and delete; URLs; OpenAPI examples (`invalid_refresh_token`, `refresh_reuse_detected`).
4. Beat entry and purge task.
5. Run `make test`, `make lint`, mypy; go through Section 7.

## 7. Done when
Check each item yourself and record how in your report. Do not write test files.
- [ ] Mobile flow by curl: login → refresh with token T1 → 200 with T2 → refresh with T2 → 200 with T3.
- [ ] Refresh again with T1 → `401 refresh_reuse_detected`; then refresh with T3 → `401 invalid_refresh_token` (family revoked); Mailpit shows the security email.
- [ ] Web flow by curl with a cookie jar (`-c/-b`): login → refresh → new `cr_refresh` cookie; refresh without `X-Client` → 400.
- [ ] Two logins (two families) → `GET /auth/sessions` lists two entries, exactly one `current: true`; `DELETE` the other → 204, and its refresh token now fails with 401.
- [ ] `DELETE /auth/sessions/<random uuid>` and another user's family id → 404.
- [ ] `POST /auth/logout-all` → 204; the old access token now gets `401 token_revoked` on `/auth/sessions`; every refresh token of the user fails.
- [ ] `POST /auth/logout` with an unknown token → 204.
- [ ] Running two refreshes with the same token in parallel (e.g. two background `curl` calls) gives one 200 and one 401, and the family ends revoked.
- [ ] The outbox has `auth.refresh_reuse_detected`; the audit log has `auth.refresh_reuse_detected` and `auth.logout_all` with ids only.
- [ ] `make test`, `make lint` and mypy pass.

## 8. Definition of Done
- [ ] Every item in Section 7 checked and recorded in the report
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/auth-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] `progress.md` updated
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report (left blank; the Implementer fills this in)
- Files created/modified (with one-line purpose each)
- Public interface as actually built (signatures/routes), including any deviations from Section 4 and why
- Done-when checks: each command run and its real result; full suite command and real summary
- Notes for the next engineer: how to call and extend this feature, pitfalls
- Known limitations and follow-ups

### Filled in by the Implementer (AUTH-F03)

**Files**
- `crowdraise/auth/sessions.py` (extended F02's file): `rotate`, `logout`, `revoke_family`, `revoke_all`, `list_sessions`, `revoke_session`, `RotateResult`, the two 401 error factories.
- `crowdraise/auth/views.py`, `urls.py`, `serializers.py`: `RefreshView`, `LogoutView`, `LogoutAllView`, `SessionListView`, `SessionDetailView` with OpenAPI examples (`invalid_refresh_token`, `refresh_reuse_detected`).
- `crowdraise/auth/tasks.py`, `config/celery.py`: `crowdauth.purge_refresh_tokens`, beat at 04:00 UTC. No new model, no migration.

**Interface**: `POST /auth/token/refresh`, `POST /auth/logout`, `POST /auth/logout-all` (JWT), `GET /auth/sessions` (JWT), `DELETE /auth/sessions/{family_id}` (JWT). `sessions.rotate(raw, request) -> RotateResult`; `sessions.revoke_all(user, reason)` is the shared helper for password change / suspension.

**Deviations**
- Reuse means the presented row is revoked with reason `rotated`. A token revoked for another reason (logout, logout-all, session_revoked, reuse_detected) gives `invalid_refresh_token`. The literal "any revoked row" rule would make Done-when 2 impossible (T3 must give `invalid_refresh_token`) and would raise a theft alert after a normal logout.
- Audit data uses `revoked_count`; the key `revoked_tokens` is redacted by the audit PII guard.
- `DELETE /auth/sessions/{id}` also writes `auth.session_revoked` and publishes `session.revoked`; `logout` writes `auth.logout`.

**Done-when (curl against an isolated DB, real results)**
1. T1→T2→T3 refreshes: 200, 200.
2. T1 again: 401 `refresh_reuse_detected`; T3: 401 `invalid_refresh_token`; Mailpit received "Security alert: session reuse" (worker run with `EMAIL_FAKE_SMTP=true`; delivery goes through the outbox, so beat/`dispatch_pending` must run).
3. Web with cookie jar: refresh 200, cookie `cr_refresh` HttpOnly, path `/api/v1/auth`; without `X-Client` 400 `validation_error` on `x_client`.
4. Two logins: sessions list `[True, False]` (one `current`); DELETE other 204; its refresh then 401.
5. DELETE random uuid 404; another user's family 404.
6. logout-all 204; old access token 401 `token_revoked`; refresh 401.
7. logout with unknown token 204.
8. Two parallel refreshes with the same token: one 200, one 401; family ends revoked.
9. Outbox has `auth.refresh_reuse_detected` `{user_id, family_id}`; audit has `auth.refresh_reuse_detected` and `auth.logout_all`, ids and counts only.
- Refresh latency, 60 sequential calls locally: p50 12 ms, p95 16 ms (target < 100 ms).
- `make lint` (ruff, format, mypy) passes. Full `make test` result: see the report.

**Notes / follow-ups**: no concurrency grace window (a second concurrent refresh is treated as reuse, per spec). Session list returns one row per live family, so a family whose latest token expired disappears. Call `revoke_all(user, "password_changed")` / `"status_changed"` from AUTH-F05 and the admin suspend flow.
