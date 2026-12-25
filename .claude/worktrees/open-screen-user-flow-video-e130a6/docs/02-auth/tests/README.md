# AUTH module: test README

Give this file to the Implementer **after AUTH-F11 is ✅** and before `auth.module.prompt.md`. It replaces the per-feature test plans that PLAT had (A-33): every AUTH test is written and run from here, in one pass, against the features as built.

Abbas (or anyone checking the work) can also use Section 6 on its own: it is a copy-paste smoke run of the whole module with `curl`, no test code needed.

## 0. Instructions to the Implementer
1. Read `02-implementer-instructions.md` §6 (testing standards), `architecture/auth-module.md` and the Implementation Reports (Section 9) of AUTH-F01 … AUTH-F11. Tests target the interface **as built and reported**; where a report records a deviation from the feature file, test the reported behaviour and list the deviation in Section 8 below.
2. Write the tests in Sections 2–5. Put them in `apps/core/crowdraise/auth/tests/` (Core) and `apps/realtime/tests/` (gateway), one file per section as named. Put the test ID in each test's name, e.g. `test_auth_t07_lockout_after_five_failures`.
3. Run them. When a test fails, find the real defect and fix it in the owning feature's code in the smallest possible way. Never change a test to match a bug, and never skip, xfail or weaken a test (§7 of the instructions). Each fix is listed in Section 8 with the feature it touched.
4. Run the whole backend suite (`make test`) and the smoke run in Section 6.
5. Update `progress.md` (the "AUTH test README" row and the test counts per feature) and fill Section 8.
6. Stop and report in the usual format. Do not start `auth.module.prompt.md` until this file's gate (Section 7) is met.

## 1. Setup shared by all tests

Tools (fixed in §6 of the instructions): pytest, pytest-django, factory_boy, time-machine, respx, pytest-asyncio and httpx for the gateway. Real Postgres 17 and Redis 8 from Docker Compose; `PROVIDER_MODE=fake`. Never SQLite.

Create these in `apps/core/crowdraise/auth/tests/conftest.py` and `factories.py`:

| Fixture / helper | What it gives |
|---|---|
| `UserFactory` | `status="active"`, verified, Argon2 password `"correct horse battery staple"` (use a fast hasher only if PLAT already configures one for tests; report which). Traits: `pending_email`, `pending_onboarding`, `suspended`, `social_only` (unusable password). |
| `AdminFactory` | admin user + `AdminProfile`; params `super`, `permissions`, `enrolled` (sets a known TOTP secret and `totp_confirmed_at`). |
| `api(client="web"\|"mobile")` | `APIClient` that sets `X-Client` and keeps cookies; helpers `login(email, pw)`, `bearer(token)`. |
| `admin_session(admin)` | logs an enrolled admin in through both steps and returns an authenticated client (MFA family). |
| `totp_now(admin)` | current code from the admin's secret; `totp_at(admin, dt)` for time-travel. |
| `outbox_types()` | list of event types written in the test. `events.testing.drain()` runs handlers. |
| `audit_rows(action)` | audit entries for an action; helper `assert_no_pii(rows)` uses `crowdraise.audit.pii.assert_no_pii`. |
| `fake_email` | the `FakeEmail` provider instance; `last_link(purpose)` pulls the token from the last sent link. |
| `freeze` | time-machine travel helper. |
| `cache_clear` (autouse) | clears the Redis cache DB used for throttles, resend counters, MFA challenges and signup markers, so tests do not leak limits. |

Rules for every test: assert the HTTP status **and** the `error.code`; assert that no raw token, password or TOTP code appears in captured logs (`caplog`) for any test that handles one (helper `assert_no_secrets(caplog, *secrets)`).

## 2. Registration, login, sessions (AUTH-F01, F02, F03): `test_registration.py`, `test_login.py`, `test_sessions.py`

| ID | Feature | Scenario | Expected |
|---|---|---|---|
| AUTH-T01 | F01 | Register founder, investor and engineer | 202 fixed message; user `pending_email`; Argon2 hash (`password.startswith("argon2")`); verify email sent with `/verify-email?token=`; event `user.registered`; audit `auth.registered` without PII |
| AUTH-T02 | F01 | Register with `role=admin`, unknown role, missing role | 400 `validation_error`, `details.fields.role` |
| AUTH-T03 | F01 | Passwords: 11 chars, 129 chars, equal to email (case changed), in common list | 400 `weak_password` each, with the reason in `details.fields.password` |
| AUTH-T04 | F01 | Register an email that exists (active) and one that is `pending_email` | Same 202 body as a new email; no new user; active → `auth.already_registered` email; pending → a fresh verify link and the old link stops working |
| AUTH-T05 | F01 | Verify with valid, reused, expired (24 h + 1 s), wrong-purpose and random tokens | 200 + `pending_onboarding` for valid; others 400 `token_invalid` with `details.resend_url` |
| AUTH-T06 | F01 | Resend 4 times in an hour for a `pending_email` user; resend for unknown and active emails | 202 always; exactly 3 emails; none for unknown/active; after the hour a 4th is sent |
| AUTH-T07 | F02 | 5 wrong passwords within 15 min, then the right one; then travel 15 min | 401 ×4, 423 `account_locked` with `retry_after_s` on the 5th, 423 for the right password during the lock, 200 after; counter reset on success |
| AUTH-T08 | F02 | 4 wrong, wait 16 min, 1 wrong | 401 (window reset, not locked) |
| AUTH-T09 | F02 | Login statuses: `pending_email`, `suspended`, `deactivated`, `pending_onboarding`, `rejected`, `active` | 403 `email_unverified` + `resend_url`; 403 `account_suspended`; 401 `invalid_credentials`; 200; 200; 200 |
| AUTH-T10 | F02 | Unknown email | 401 `invalid_credentials`; audit `auth.login_failed` with `target_id="unknown"` and no email |
| AUTH-T11 | F02 | Web vs mobile login | Web: `cr_refresh` cookie HttpOnly, Secure (unless the dev flag), SameSite=Strict, Path=/api/v1/auth, no `refresh_token` in body. Mobile: `refresh_token` in body, no cookie. Missing `X-Client` → 400 |
| AUTH-T12 | F02 | Access token claims | Exactly `sub, jti, tv, fam, typ="access", iat, exp`; `exp-iat=900`; no role/email/status |
| AUTH-T13 | F02 | `JWTAuthentication`: bad signature, `typ` not access, expired, user deleted, `tv` stale | 401 `unauthenticated` / `token_expired` / `token_revoked` as built; `WWW-Authenticate: Bearer` |
| AUTH-T14 | F02 | Timing: unknown email vs wrong password (20 each) | Medians within ±30% (mark `@pytest.mark.slow` if the suite has the marker; it still runs in `make test`) |
| AUTH-T15 | F03 | Rotation chain T1→T2→T3 (mobile) | Each refresh 200 with a new token in the same family; old rows `revoked_reason="rotated"` and `replaced_by` set |
| AUTH-T16 | F03 | Reuse T1 after rotation | 401 `refresh_reuse_detected`; every row of the family revoked; T3 now 401 `invalid_refresh_token`; event `auth.refresh_reuse_detected`; mandatory security email; the revocation is committed (check in a new transaction) |
| AUTH-T17 | F03 | Two concurrent refreshes with the same token (`transaction=True`, threads) | Exactly one 200 and one 401; family revoked |
| AUTH-T18 | F03 | Web refresh with cookie; without `X-Client`; expired refresh (travel 14 days + 1 s) | 200 + new cookie; 400; 401 `invalid_refresh_token` and cookie cleared |
| AUTH-T19 | F03 | Sessions: two logins, list, delete the other, delete a random id, delete another user's family | 2 entries, one `current`; 204 and that token fails; 404; 404 |
| AUTH-T20 | F03 | Logout and logout-all | Logout: 204, family revoked, cookie cleared, unknown token still 204. Logout-all: `token_version+1`, all families revoked, old access → 401 `token_revoked`, `session.revoked` published on `user:{id}` after commit |
| AUTH-T21 | F03 | Purge task | Rows expired/revoked > 30 days deleted; recent revoked rows kept |

## 3. Access control, passwords, social, status (AUTH-F04 to F07): `test_access.py`, `test_passwords.py`, `test_social.py`, `test_status.py`

| ID | Feature | Scenario | Expected |
|---|---|---|---|
| AUTH-T22 | F04 | Defaults: every URL in the URLconf is either public (listed) or requires auth | Parametrised over `get_resolver()`: anonymous call to each non-public route → 401. The public list is asserted exactly (health, config, schema, register, verify, resend, login, login/mfa, refresh, logout, reset, reset/confirm, social, complete-role, admin-invite/accept) |
| AUTH-T23 | F04 | Access gate for each non-active status | Allowed prefixes (`/auth/`, `/onboarding/`, `/files/`, `/notifications/`, `/mobile/`, `/jobs/`) and `gate_exempt` views pass; a gated test view → 403 `account_not_active` with `details.status` and `details.next_step` |
| AUTH-T24 | F04 | `next_step` resolver | `pending_email` → `verify_email`; a registered resolver with higher priority wins; `active` → null |
| AUTH-T25 | F04 | `HasRole`, `IsAdmin`, `get_object_for_user` | Wrong role → 403 `forbidden_role`; other owner's object → 404 `not_found` (not 403) |
| AUTH-T26 | F04 | `/auth/me` | Fields exactly as built incl. `has_password`; one user query (`django_assert_num_queries`) |
| AUTH-T27 | F05 | Reset request known/unknown/suspended email; 4 requests in an hour | Same 202 always; email only for the known active user; max 3 per hour |
| AUTH-T28 | F05 | Reset confirm: weak password first, then strong; reuse; expired (60 min + 1 s) | Weak → 400 `weak_password` and the token still works; strong → 200, all sessions revoked, lock cleared, `security.password_changed` email; reuse/expired → 400 `token_invalid` |
| AUTH-T29 | F05 | Reset for a `pending_email` user | Status becomes `pending_onboarding` via `set_status`; email verified |
| AUTH-T30 | F05 | Change password from session A with session B open | 200 with a new access token; A's refresh still works; B's refresh 401 and B's access 401 `token_revoked`; security email |
| AUTH-T31 | F05 | Change with wrong current password ×5; social-only user; same password | 400 on `current_password` and lockout reached on the 5th (as built); 400 `no_password_set`; 400 on `new_password` |
| AUTH-T32 | F06 | New social user (fake Google) → role pick → tokens | `needs_role` + `signup_token`; complete-role creates user `pending_onboarding`, `has_password=false`, `SocialAccount`; events `user.registered` (method google) and `user.email_verified`; second use of the token → 400 `token_invalid` |
| AUTH-T33 | F06 | Returning social user; existing verified email; existing `pending_email` email | Tokens directly; link created; pending user verified, password removed, old sessions revoked, audit `auth.social_linked` |
| AUTH-T34 | F06 | Errors | Unverified provider email → 400 `social_email_unverified`; unknown provider → 404; `fake:error` → 503 (PLAT-F09 error code); bad `redirect_uri` → 400; expired `signup_token` (travel 15 min) → 400; admin identity → 403 `admin_password_only`; suspended user → 403 `account_suspended` |
| AUTH-T35 | F06 | Real adapters with `respx` (no network) | Google and LinkedIn: token exchange request body has the right fields (incl. `code_verifier` where supported, as reported); ID token signed by a test RSA key served from a mocked JWKS verifies; wrong `aud`, wrong `iss`, expired, bad signature, wrong `nonce` → 400 `social_auth_failed`; JWKS fetched once for two calls |
| AUTH-T36 | F07 | Transition table | Every allowed transition succeeds; every other pair (parametrised over all 7×7) → 409 `invalid_status_transition`; same status → no-op without audit |
| AUTH-T37 | F07 | Suspend and reactivate (MFA admin with `accounts`) | Reason required (400 without); sessions revoked; `account.suspended` in-app + email; reactivate returns to the previous status (test from `pending_onboarding` and from `active`); suspend an admin → 409 `cannot_suspend_admin`; unknown id → 404; audit with before/after/reason |
| AUTH-T38 | F07 | Self-deactivation | Password user: anonymised email/name, `deleted_at`, unusable password, `SocialAccount` deleted, sessions revoked, hooks called, `user.deactivated` event, contracts/audit untouched (create a dummy FK row in a test model or assert audit rows unchanged); old email can register again |
| AUTH-T39 | F07 | Deactivation edges | Wrong password → 400; social-only with fresh token + confirm → 200; token older than 10 min → 403 `reauth_required`; admin → 403 `forbidden_role`; a registered guard returning `"open_held_payment"` → 409 `deactivation_blocked` with that reason |
| AUTH-T40 | F07 | Status hooks and concurrency | A registered status hook receives (user, old, new, actor); two parallel suspensions → one audit entry, one status change |

## 4. Admins and 2FA (AUTH-F10, F11): `test_admins.py`, `test_mfa.py`

| ID | Feature | Scenario | Expected |
|---|---|---|---|
| AUTH-T41 | F10 | `createadmin --super` | Admin user + profile `is_super_admin`; audit `admin.created`; `/auth/me` admin block with all 10 areas, `mfa_enrolled=false` |
| AUTH-T42 | F10 | Invite flow | `POST /admin/admins` → 201 `invited`, invite email (72 h); accept with strong password → 200; reuse → 400; expired (72 h + 1 s) → 400; resend-invite invalidates the old link; email already used by any account → 409 `email_in_use` |
| AUTH-T43 | F10 | Permission matrix | Parametrised: for each area, an admin with only that area gets 200 on an endpoint of that area (`audit` → `/admin/audit`, `accounts` → suspend) and 403 `forbidden_role` on the others; founder/investor/engineer tokens → 403 on every `/admin/*` route; Super Admin → all |
| AUTH-T44 | F10 | Self and last Super Admin | Self PATCH/deactivate → 403 `cannot_modify_self`; parallel mutual demotion of two Super Admins (`transaction=True`) → one 200, one 409 `last_super_admin`, exactly one active Super Admin left |
| AUTH-T45 | F10 | Admin deactivation | Sessions revoked; login → 401; user row not anonymised; audit `admin.deactivated` |
| AUTH-T46 | F10 | Audit of admin actions | Entries have before/after/reason; Super Admin actions have `actor_role="super_admin"`; `assert_no_pii` passes |
| AUTH-T47 | F11 | Unenrolled admin session | Login gives tokens with `mfa=false`; every `/admin/*` route (parametrised over the URLconf) → 403 `mfa_required`; `/auth/me`, enroll, confirm, logout, password change work |
| AUTH-T48 | F11 | Enrolment | `otpauth_uri` has issuer CrowdRaise, 6 digits, 30 s; secret stored encrypted (`v1:` prefix); confirm with a wrong code → 400 `mfa_invalid_code`; with the right one → 10 unique `xxxx-xxxx` codes stored as hashes, current family upgraded to `mfa=true`; enroll again → 409 `mfa_already_enrolled` |
| AUTH-T49 | F11 | Two-step login | Step 1 → `mfa_required` + `mfa_token`, no cookie; step 2 with right code → tokens, family `mfa=true`, `/auth/me` `mfa_session=true`; token reuse → 401 `mfa_token_invalid`; token after 300 s → 401 |
| AUTH-T50 | F11 | TOTP window and replay | Code from the previous and next step accepted; two steps away rejected; the same code twice → second rejected |
| AUTH-T51 | F11 | Recovery codes | Each works once; case-insensitive and without hyphen; `recovery_codes_left` when ≤2; regenerate (MFA session only) invalidates all old codes |
| AUTH-T52 | F11 | 2FA lockout | 5 wrong codes → 423 on the 5th; every active Super Admin (2 in the test) gets the `admin.2fa_locked` email; event emitted; right code during lock → 423; after 15 min → works; failure counter reset after a success; the counter writes are committed although the requests fail |
| AUTH-T53 | F11 | Web-only and session cap | Admin login or refresh with `X-Client: mobile` → 403 `admin_web_only`; admin refresh after `family_started_at + 12 h` → 401; user refresh is not capped |
| AUTH-T54 | F11 | `RequiresMfa` follows revocation | Revoke the MFA family (session delete) → the access token of that family gets 401 or 403 on `/admin/*` (as built) |
| AUTH-T55 | F11 | Secrets never leak | `caplog` and audit rows contain no TOTP secret, code, recovery code or `mfa_token` |

## 5. Real-time gateway (AUTH-F08): `apps/realtime/tests/test_auth_tokens.py` and Core `test_rt_authorize.py`

Use the gateway's ASGI test client with a real Redis and a stubbed Core (`respx`) for gateway-only tests, plus one test with the real Core running (or Core's authorize view called through `httpx` against the test server) for the `tv` path.

| ID | Feature | Scenario | Expected |
|---|---|---|---|
| AUTH-T56 | F08 | Valid token on `user:{own id}` | Accepted with subprotocol `bearer`; receives a published message |
| AUTH-T57 | F08 | Wrong key, missing `tv`/`fam`/`jti`, `typ` not access, expired, `iat` in the future | Close 4401 each |
| AUTH-T58 | F08 | Core says `token_revoked` | Close 4401 (not 4403); Core view returns `reason: "token_revoked"` when `tv` is stale and `allowed:true` when it matches |
| AUTH-T59 | F08 | `session.revoked` on `user:{id}` | Every socket of that user (`user:`, `dashboard:`) closes with 4401 within 2 s; another user's sockets stay open |
| AUTH-T60 | F08 | End to end | Real Core + gateway: connect, `POST /auth/logout-all`, socket closes 4401; suspend via admin endpoint closes it too |

## 6. Smoke run (manual, copy-paste)

With `make up` running and `PROVIDER_MODE=fake`. Mailpit UI: http://localhost:8025 (API `GET /api/v1/messages`). Requires `curl` and `jq`.

```bash
API=localhost:8000/api/v1
J='Content-Type: application/json'

# 1. Register, read the verify link from Mailpit, verify
curl -s -X POST $API/auth/register -H "$J" -d '{"email":"smoke@example.com","password":"correct horse battery staple","full_name":"Smoke Test","role":"founder"}'
ID=$(curl -s localhost:8025/api/v1/messages | jq -r '.messages[0].ID')
TOKEN=$(curl -s localhost:8025/api/v1/message/$ID | jq -r '.Text' | grep -o 'token=[A-Za-z0-9_-]*' | head -1 | cut -d= -f2)
curl -s -X POST $API/auth/verify-email -H "$J" -d "{\"token\":\"$TOKEN\"}" | jq .user.status        # "pending_onboarding"

# 2. Mobile login, me, gate
LOGIN=$(curl -s -X POST $API/auth/login -H "$J" -H 'X-Client: mobile' -d '{"email":"smoke@example.com","password":"correct horse battery staple"}')
AT=$(echo $LOGIN | jq -r .access_token); RT=$(echo $LOGIN | jq -r .refresh_token)
curl -s $API/auth/me -H "Authorization: Bearer $AT" | jq '{status, next_step, has_password}'

# 3. Rotate, then reuse the old refresh token
NEW=$(curl -s -X POST $API/auth/token/refresh -H "$J" -H 'X-Client: mobile' -d "{\"refresh_token\":\"$RT\"}")
curl -s -X POST $API/auth/token/refresh -H "$J" -H 'X-Client: mobile' -d "{\"refresh_token\":\"$RT\"}" | jq .error.code   # "refresh_reuse_detected"

# 4. Lockout
for i in 1 2 3 4 5; do curl -s -o /dev/null -w "%{http_code} " -X POST $API/auth/login -H "$J" -H 'X-Client: web' -d '{"email":"smoke@example.com","password":"wrong password here"}'; done; echo   # 401 401 401 401 423

# 5. Admin: create, log in, enrol, second step
docker compose exec core uv run python manage.py createadmin --email root@crowdraise.test --super --password-stdin <<< 'a long admin passphrase 2026'
A=$(curl -s -X POST $API/auth/login -H "$J" -H 'X-Client: web' -d '{"email":"root@crowdraise.test","password":"a long admin passphrase 2026"}' | jq -r .access_token)
curl -s $API/admin/audit -H "Authorization: Bearer $A" | jq .error.code                                  # "mfa_required"
SECRET=$(curl -s -X POST $API/auth/mfa/enroll -H "Authorization: Bearer $A" | jq -r .secret)
CODE=$(docker compose exec -T core uv run python -c "import pyotp;print(pyotp.TOTP('$SECRET').now())")
curl -s -X POST $API/auth/mfa/enroll/confirm -H "$J" -H "Authorization: Bearer $A" -d "{\"code\":\"$CODE\"}" | jq '.recovery_codes | length'   # 10
curl -s -o /dev/null -w "%{http_code}\n" $API/admin/audit -H "Authorization: Bearer $A"                  # 200
```

Adapt service names (`core`) and paths to what PLAT-F01 built; record the exact script you ran in Section 8.

## 7. Gate (all must be true)
- [x] AUTH-T01 … AUTH-T60 written, each named with its ID, and passing
- [x] `make test` (all backend, including PLAT) passing; `make lint` and mypy passing
- [x] Smoke run (Section 6) gives the commented results
- [x] Every defect found is fixed in the owning feature and listed in Section 8
- [x] `progress.md` updated with test counts per feature and the README row ✅

## 8. Test report

**Test files and the IDs they hold** (all under `apps/core/crowdraise/auth/tests/` unless noted; the ID is in each test's name)

| File | IDs | Tests |
|---|---|---|
| `test_registration.py` | T01-T06 (F01) | 21 |
| `test_login.py` | T07-T13 (F02) | 31 |
| `test_sessions.py` | T14-T21 (F03) | 15 |
| `test_access.py` | T22-T27 (F04) | 23 |
| `test_passwords.py` | T28-T31 (F05) | 16 |
| `test_social.py` | T32-T35 (F06) | 23 |
| `test_status.py` | T36-T40 (F07) | 61 (the 7x7 transition matrix is one parametrised test) |
| `test_admins.py` | T41-T46 (F10) | 25 |
| `test_mfa.py` | T47-T55 (F11) and the step-2 timing check | 35 |
| `test_rt_authorize.py` | T58 (Core side), T60 (real Core and gateway) | 4 |
| `apps/realtime/tests/test_auth_tokens.py` | T56-T59 (gateway) | 15 |
| `test_auth_pipeline.py` | module pipeline checks P01-P10 | 10 |

Every ID T01-T60 appears in at least one test name (checked with a grep over the test names).

**Commands run and their real results** (final run, after the last code change)
- `make lint`: ruff, format and mypy clean for Core, AI and realtime.
- `make test`: `755 passed` (Core, includes PLAT and AUTH and the pipeline tests), `64 passed, 18 deselected` (AI), `44 passed` (realtime).
- Per file: see the table above; `pytest crowdraise/auth/tests/test_mfa.py` gives `35 passed`, `test_auth_pipeline.py` gives `10 passed`.
- Step-2 timing with ten Argon2 checks (a wrong recovery code): median 216 ms, p95 228 ms (target 500 ms). Logout-all closing a real socket: 0.10 s.

**Smoke run (Section 6)**, run against the rebuilt Docker stack (`make up-app`, then `manage.py migrate` in the core container) with these changes to the script: a random suffix in the email addresses, `docker exec crowdraise-core-1 python ...` instead of `docker compose exec core uv run python ...`, `createadmin ... --password-stdin` through `docker exec -i`, and `EMAIL_FAKE_SMTP=true` for the worker and core so that the fake email provider also relays to Mailpit (it does not by default).
- Step 1 register + verify: `"pending_onboarding"`. Step 2: `{"status":"pending_onboarding","next_step":null,"has_password":true}`. Step 3: refresh `{"token_type":"Bearer","expires_in":900}`, then the old token gives `"refresh_reuse_detected"`.
- Step 4 lockout: `401 401 401 401 423` in the first run. In the second run the auth throttle (10 requests a minute per address) answered `401 401 429 429 429` because steps 1-3 had just used up the budget; I did not repeat it, the T07 test covers the lock.
- Step 5 admin: `createadmin --super` printed "Created admin ... Sign in at http://localhost:3000/admin/login and set up your authenticator app."; `/admin/audit` gave `"mfa_required"`; confirm gave `10` codes; `/admin/audit` then gave `200`. A second login gave `{"mfa_required":true,"expires_in":300}`; the same login with `X-Client: mobile` gave `"admin_web_only"`.
- The first run's steps 1-3 failed only because the worker's fake email provider did not relay to Mailpit (the script read an empty inbox); the admin steps in that run passed.

**Defects found and fixed**
- T52 (F11): the event name `admin.2fa_locked` that the spec requires was refused by the event-type pattern (digits not allowed), which returned 500 on the fifth wrong code. Fixed in `events/registry.py` (digits allowed after the first dot); the bad-type tests still pass.
- T35 (F06): a provider failure (`fake:error`) escaped as 500; now `503 provider_unavailable` (fixed while writing the F06 tests).
- No other product defects were found; the remaining failures during the pass were in test support: the `test_seed.py` fixture and `test_audit.py::test_plat_f06_role_resolver_hook` wiped AUTH's global hooks (now they save and restore), and the pipeline helper `wait_subscribed` counted the gateway's new revocation listener as the socket's own subscription (now waits for both).

**Deviations the tests follow** (from the Implementation Reports)
- Recovery codes are Argon2 hashes (the `AdminProfile` comment said SHA-256).
- An admin whose profile is missing or deactivated gets `401 invalid_credentials` at login; an already-deactivated admin gets `409 admin_deactivated` on update or deactivate (F10).
- Admin sign-in works only on the web; mobile login, step 2 and refresh give `403 admin_web_only` (F11).
- LinkedIn does not send the PKCE `code_verifier` (its discovery document lacks PKCE); Google does (F06).

**Hard to make deterministic, and how**
- Two parallel requests (T17 refresh, T44 mutual demotion, T37 suspension): real threads with `transaction=True`, asserting the invariant (one winner, one Super Admin left), not the order.
- The sign-in challenge lives in real Redis, which `time_machine` cannot expire: the expiry test shortens the TTL to 1 s and sleeps 1.5 s.
- TOTP: all code windows are computed from `time.time()` with fixed offsets; two sign-ins in the same 30 s step use the next step's code, because a used step cannot be used again.
- Sockets: the pipeline fixtures wait until both the gateway's revocation listener and the socket are subscribed before publishing.
