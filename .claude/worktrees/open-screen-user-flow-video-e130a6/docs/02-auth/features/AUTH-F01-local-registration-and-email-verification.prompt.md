# AUTH-F01: Local registration and email verification

Module: AUTH (Authentication & Authorization)   Order: 1 of 10   Size: M
Depends on: PLAT-F04, PLAT-F06, PLAT-F10, PLAT-F16, PLAT-F07, PLAT-F11   Unlocks: AUTH-F02

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
**Do not write new tests for this feature** (A-33). AUTH's tests are written after AUTH-F11 from `tests/README.md`. Your job here is to build the feature, check every item in Section 7 "Done when", and keep the existing suite (`make test`), `make lint` and the type check green.
Before writing code: read `architecture/auth-module.md`, `modules/01-plat/architecture/plat-module.md` and the Implementation Reports of PLAT-F04, PLAT-F06, PLAT-F07, PLAT-F10 and PLAT-F16. Reuse `User`, `BaseModel`, `DomainError`, `audit.record`, `events.emit`, `notify`, the `email` provider and the throttle classes. Do not duplicate them. Do not implement anything outside this file's scope.

## 1. Goal
Let a visitor create a CrowdRaise account as a founder, investor or automation engineer, and prove they own the email address before they can sign in (spec M1.1, FR1.1.1). Nobody can use the register endpoint to find out whether an email is already registered.

## 2. Context From Earlier Work
- PLAT-F04: `crowdraise.accounts.User` with fields `email` (citext, unique), `full_name`, `role`, `status` (default `pending_email`), `email_verified_at`, `token_version`, `country`, `deleted_at`, `is_staff`; `UserManager.create_user`. No auth logic yet.
- PLAT-F02: `DomainError(code, message, status=400, details=None)`, error envelope, `redact()`, env-driven settings.
- PLAT-F06: `audit.record(actor=..., action=..., target_type=..., target_id=..., data=...)`; PII guard rejects emails and names in audit data.
- PLAT-F07: `events.emit(type, payload, dedupe_key=None)` inside a transaction; Celery app.
- PLAT-F10: `AuthIPThrottle` (10/min per IP), `GlobalUserThrottle`, Redis-backed Django cache `default`.
- PLAT-F11: `crypto.encrypt(bytes, aad=...) -> str` and `crypto.decrypt(...)`.
- PLAT-F16: `notify(user_id, event_type, *, body, payload=None, path="", dedupe_key)`, `CATALOG`, the `email` provider (`providers.get("email").send(to, subject, text, html)`), the email templates `templates/notifications/email.html|.txt`, `FRONTEND_BASE_URL`. The catalogue test in PLAT-F16 pins the list of event types.
- Check that these exist with these names. If anything is missing or different, stop and report.

## 3. Requirements

### Functional (spec M1.1, FR1.1.1, §6.2)
1. Django app `crowdraise.auth` (label `crowdauth`, to avoid clashing with `django.contrib.auth`) holding AUTH's models, services and API. `accounts` keeps the `User` model.
2. **Password hashing:** `PASSWORD_HASHERS = ["django.contrib.auth.hashers.Argon2PasswordHasher", ...]` (Argon2id first; keep PBKDF2 after it only so old hashes can be read). Add `argon2-cffi` to Core dependencies.
3. **Password policy** `crowdauth.passwords.validate_password(password, *, email) -> None`, raising `DomainError("weak_password", <message>, 400, {"fields": {"password": [<reason>]}})` when:
   - length < 12 or > 128 characters (`"Use 12 to 128 characters."`);
   - it equals the email, case-insensitive (`"Don't use your email as your password."`);
   - it is in the bundled common-password list (`"This password is too common."`). Bundle a top-10,000 list as `crowdauth/data/common-passwords.txt` (one per line, lower case, compare lower case); load once at import into a `frozenset`. Name the list's source in your report.
4. **EmailToken model** (`crowdauth.models.EmailToken(BaseModel)`): `user` FK (CASCADE), `purpose` CharField choices `verify_email`, `reset_password`, `admin_invite` (the last two are used by AUTH-F05 and AUTH-F10), `token_hash` CharField(64) unique (hex SHA-256 of the raw token), `expires_at`, `used_at` null. Index `(user, purpose)`.
   - Service `crowdauth.tokens.issue_email_token(user, purpose, ttl) -> str`: generates `secrets.token_urlsafe(32)`, stores only its SHA-256, **marks every earlier unused token of the same user and purpose as used** (only the newest link works), returns the raw token.
   - Service `crowdauth.tokens.consume_email_token(raw, purpose) -> User`: looks up by hash with `SELECT ... FOR UPDATE`; missing, wrong purpose, used or expired → `DomainError("token_invalid", "This link is invalid or has expired.", 400, {"resend_url": <per purpose>})`; otherwise sets `used_at=now()` and returns the user. For `verify_email` the `resend_url` is `/api/v1/auth/verify-email/resend`; for `reset_password` it is `/api/v1/auth/password/reset`.
5. **Token emails** `crowdauth.mail.send_token_email(user, purpose, raw_token)`: links must never be stored in the database, so they do **not** go through `notify()` (whose outbox payload and delivery rows are stored).
   - Called inside the transaction; registers `transaction.on_commit` to enqueue Celery task `crowdauth.send_token_email_task(user_id, purpose, encrypted_token)` where `encrypted_token = crypto.encrypt(raw.encode(), aad=b"auth.email_token")`. The task decrypts, builds the link and sends through `providers.get("email").send(...)` using PLAT-F16's email template with the mandatory-email footer.
   - Links: `verify_email` → `FRONTEND_BASE_URL + "/verify-email?token=<raw>"`; `reset_password` → `"/reset-password?token=<raw>"`; `admin_invite` → `"/admin/invite?token=<raw>"`.
   - Subjects and body sentences: `verify_email` "Verify your email" / "Confirm your email address to finish creating your CrowdRaise account. The link works for 24 hours."; the other two purposes are added by AUTH-F05 and AUTH-F10 (keep a dict `TOKEN_EMAILS` that they extend).
   - Task retries: 3 attempts (60 s, 300 s, 900 s) on provider errors, then ERROR log `auth.token_email_failed` with `user_id` and `purpose` only. Never log the token or the link; enqueue with `apply_async(..., argsrepr="[redacted]", kwargsrepr="[redacted]")` so Celery never logs the arguments.
6. **Catalogue entry for the duplicate-registration email:** add `auth.already_registered` to PLAT-F16's `CATALOG` as `EventSpec(title="You already have a CrowdRaise account", channels={"email"}, mandatory=True)` and add it to the pinned list in PLAT-F16's catalogue test (allowed: this extends the catalogue, it does not weaken the test).
7. **Endpoints** (all public, `permission_classes = [AllowAny]`, `throttle_classes = [AuthIPThrottle, GlobalUserThrottle]`, `authentication_classes = []`, `gate_exempt = True`):
   - `POST /api/v1/auth/register` body `{"email","password","full_name","role"}`:
     - Validation: `email` valid format, ≤254 chars, stored lower-case and stripped; `full_name` stripped, 2–120 chars; `role` ∈ `founder`, `investor`, `engineer` (anything else, including `admin`, → `400 validation_error` with `details.fields.role`); password policy from requirement 3.
     - New email → in one transaction: create user (`status=pending_email`, Argon2 hash), issue `verify_email` token (24 h), `send_token_email`, emit `user.registered` `{"user_id","role","method":"password"}` (dedupe `user.registered:<user_id>`), audit `auth.registered` (actor = the new user, target `user`/<id>, data `{"role","method":"password"}`).
     - Existing email (any status except `deactivated`, which no longer has its real email after anonymisation) → **same `202` body**, no user change; `notify(existing.id, "auth.already_registered", body="Someone tried to create a CrowdRaise account with this email. If it was you, sign in or reset your password.", path="/login", dedupe_key=f"already_registered:{existing.id}:{date}")` (at most one per user per day). If the existing user is still `pending_email`, send a fresh verification link instead (same 202). Audit nothing (no new account).
     - Response always `202 {"message": "Check your email to finish creating your account."}`. Respond in roughly constant time: always run one Argon2 hash, even on the duplicate path.
   - `POST /api/v1/auth/verify-email` body `{"token"}` → `consume_email_token(token, "verify_email")`; then set `email_verified_at=now()`, status `pending_email → pending_onboarding` (write the status field directly in this feature; AUTH-F07 later routes it through `set_status`), emit `user.email_verified` `{"user_id"}`, audit `auth.email_verified`. Response `200 {"user": {"id","email","full_name","role","status"}}`. A user whose email is already verified and who presents a used token gets the same `400 token_invalid` (do not reveal).
   - `POST /api/v1/auth/verify-email/resend` body `{"email"}` → always `202 {"message": "If an account needs verifying, we've sent a new link."}`. Sends a new link only when the user exists and is `pending_email`, and at most **3 per hour per email** (Redis counter `auth:resend:<sha256(email)>` with 1-hour expiry; the 4th within the hour is silently dropped).
8. OpenAPI: request and response serializers, the 202/200 bodies and examples for `validation_error`, `weak_password`, `token_invalid`, `rate_limited`.
9. Env/settings: `AUTH_VERIFY_EMAIL_TTL_HOURS=24`, `AUTH_RESEND_PER_HOUR=3` in `.env.example` with comments.

### Business and validation rules
- Roles at registration: founder, investor, engineer only (module rule; admins are created by Super Admins, A-18).
- No enumeration: register and resend always answer `202` with fixed text (module rule 2).
- Verification token: 24 h, single use, newest link only (§6.2, M1.1).
- Raw tokens are never stored or logged; only their SHA-256 (A-34).
- Audit and event payloads carry ids, role and method only (A-30).

### Non-functional
- Register p95 < 400 ms locally (Argon2 dominates); report a measured number from 20 calls.
- `make lint` and mypy clean on the new app.

### Out of scope
- Login and tokens (AUTH-F02), password reset (AUTH-F05), social sign-up (AUTH-F06), the `next_step` resolver and `/auth/me` (AUTH-F04), web screens (frontend engineer, AUTH-F09).

## 4. Design
- **Separate `crowdauth` app** keeps the `accounts` app (PLAT) a plain model owner; services live in `crowdauth/services/*.py` (`registration.py`, `tokens.py`, `mail.py`, `passwords.py`).
- **Hash-only tokens** (SHA-256 is enough for 256-bit random tokens; no salt needed). Rejected: signed stateless tokens (cannot be single-use without a table).
- **Direct token mail instead of `notify()`**: `notify()` writes its payload to the outbox table, which would put a live login link in the database. The encrypted Celery argument lives only in the broker for seconds. Rejected: putting the token in the notification body.
- **Duplicate email** follows OWASP guidance: identical response, owner informed by email.

```
POST /api/v1/auth/register
{"email": "ada@example.com", "password": "correct horse battery staple", "full_name": "Ada Lovelace", "role": "founder"}
→ 202 {"message": "Check your email to finish creating your account."}

POST /api/v1/auth/verify-email {"token": "Qm9n..."}
→ 200 {"user": {"id": "8f1...", "email": "ada@example.com", "full_name": "Ada Lovelace", "role": "founder", "status": "pending_onboarding"}}
→ 400 {"error": {"code": "token_invalid", "message": "This link is invalid or has expired.", "details": {"resend_url": "/api/v1/auth/verify-email/resend"}}}
```

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant C as Client
  participant API as /auth/register
  participant S as registration service
  participant DB as Postgres
  participant Q as Celery
  participant E as email provider
  C->>API: POST {email, password, full_name, role}
  API->>S: register(...)
  alt new email
    S->>DB: INSERT user (pending_email), EmailToken(hash)
    S->>DB: outbox user.registered + audit auth.registered
    S-->>Q: on_commit: send_token_email_task(user_id, purpose, encrypted token)
    Q->>E: send(verify link)
  else existing email
    S->>DB: notify(auth.already_registered) (no token)
  end
  API-->>C: 202 same body
```

```mermaid
flowchart LR
  P04[PLAT-F04 User ✅] --> REG[register / verify / resend]
  P10[PLAT-F10 AuthIPThrottle ✅] --> REG
  REG --> TOK[EmailToken issue/consume]
  REG --> MAIL[send_token_email → Celery → email provider]
  REG --> AUD[PLAT-F06 audit ✅]
  REG --> EV[PLAT-F07 events ✅]
  REG --> NOT[PLAT-F16 notify ✅ duplicate email]
```

```mermaid
erDiagram
  USER ||--o{ EMAIL_TOKEN : receives
  EMAIL_TOKEN {
    uuid id PK
    uuid user_id FK
    string purpose
    string token_hash UK
    datetime expires_at
    datetime used_at
  }
```

## 6. Implementation Steps
1. Create app `crowdraise.auth` (label `crowdauth`), add to `INSTALLED_APPS`, configure `PASSWORD_HASHERS`, add `argon2-cffi`.
2. Add the common-password list and `validate_password`.
3. Model `EmailToken` + migration; `issue_email_token` / `consume_email_token`.
4. `send_token_email` and the Celery task with argument redaction; `TOKEN_EMAILS` dict.
5. Add `auth.already_registered` to the catalogue and to PLAT-F16's pinned catalogue list.
6. Registration, verify and resend services, then thin views, serializers and URLs under `/api/v1/auth/`.
7. OpenAPI examples; env vars in `.env.example`.
8. Run `make test`, `make lint`, mypy; then go through Section 7.

## 7. Done when
Check each item yourself and record how in your report (command and result). Do not write test files.
- [x] `make migrate` (or `uv run python manage.py migrate`) applies the new migration on a fresh database.
- [x] `curl -s -X POST localhost:8000/api/v1/auth/register -H 'Content-Type: application/json' -d '{"email":"ada@example.com","password":"correct horse battery staple","full_name":"Ada Lovelace","role":"founder"}'` returns 202 with the fixed message, and Mailpit (`http://localhost:8025`) shows a "Verify your email" message with a `/verify-email?token=` link.
- [x] Repeating the same request returns the identical 202 body; the database still has one user with that email.
- [x] `role":"admin"` returns `400 validation_error` with `details.fields.role`; a 10-character password and `password123password` (common) return `400 weak_password`. *(Checked with `q1w2e3r4t5y6`: `password123password` is not in the bundled 10k list, see report.)*
- [x] Posting the token from the email to `/auth/verify-email` returns 200 with status `pending_onboarding`; posting it again returns `400 token_invalid` with `details.resend_url`.
- [x] Four resend requests within an hour for one `pending_email` address all return 202, and Mailpit shows only three new messages.
- [x] `SELECT token_hash FROM crowdauth_emailtoken` shows 64-char hex only; `grep` of the Core and worker logs for the raw token finds nothing.
- [x] The audit log has `auth.registered` and `auth.email_verified` entries without email or name in `data`; the outbox has `user.registered` and `user.email_verified`.
- [x] `GET /api/v1/schema` lists the three endpoints with their error examples.
- [x] `make test`, `make lint` and mypy pass (PLAT-F16's catalogue test passes with the new entry).

## 8. Definition of Done
- [x] Every item in Section 7 checked and recorded in the report
- [x] Full existing test suite passing (no regressions)
- [x] `architecture/auth-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [x] `progress.md` updated
- [x] Implementation Report (Section 9) filled with real command output
- [x] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report

**Files created** (`apps/core/crowdraise/auth/`, a new Django app, label `crowdauth`)
- `apps.py`, `models.py`: `EmailToken` (user FK, purpose, unique SHA-256 `token_hash`, `expires_at`, `used_at`). `migrations/0001_initial.py`.
- `passwords.py` + `data/common-passwords.txt`: `validate_password(password, *, email)` (12 to 128 characters, not the email, not in a 10,000-entry common list).
- `tokens.py`: `hash_token`, `issue_email_token`, `consume_email_token`, `token_invalid`, `RESEND_URLS`.
- `mail.py` + `tasks.py`: `TOKEN_EMAILS`, `send_token_email`, `deliver_token_email`, Celery task `crowdauth.send_token_email`. The raw token is encrypted (AAD `auth.email_token`) inside the Celery message, whose args and kwargs are redacted in Celery's own logs. Retries after 60, 300 and 900 seconds, then logs `auth.token_email_failed` without the token.
- `registration.py`: `register`, `verify_email`, `resend_verification`, `resend_allowed`.
- `serializers.py`, `views.py`, `urls.py`: the three endpoints with OpenAPI examples (`auth_register`, `auth_verify_email`, `auth_verify_email_resend`).

**Files modified**: `config/settings.py` (app, Argon2id `PASSWORD_HASHERS`, `AUTH_VERIFY_EMAIL_TTL_HOURS`, `AUTH_RESEND_PER_HOUR`), `config/urls.py`, `notifications/catalog.py` (new mandatory `auth.already_registered`) and its catalogue test lists, `pyproject.toml`/`uv.lock` (`argon2-cffi`), `infra/.env.example`, `infra/docker-compose.yml`.

**Public interface**: as in Section 4, with flat modules (`auth.passwords`, `auth.tokens`, `auth.mail`, `auth.registration`) instead of a `services/` package. `register()` runs one Argon2 hash on every path and returns the same 202 for new and existing emails. An existing `pending_email` account gets a fresh link (subject to the hourly limit); any other existing account gets an `auth.already_registered` notice.

**Done-when checks** (run for real against a fresh database, `runserver`, a local Celery worker and Mailpit; no per-feature tests, A-33)
- Fresh migrate applied `crowdauth.0001_initial`.
- Register returned 202 with the fixed message; Mailpit showed "Verify your email" with a `/verify-email?token=` link. Repeating it (upper-cased email) returned the identical body and left one user row.
- `role=admin` returned 400 `validation_error` with `details.fields.role`; `short12345` returned 400 `weak_password`. **Deviation:** `password123password` is not in the bundled list (nor in Django's full 20k list) and returned 202, so I checked the intent with `q1w2e3r4t5y6` (in the list), which returned 400 `weak_password`.
- Verify returned 200 with status `pending_onboarding`; reusing the token returned 400 `token_invalid` with `details.resend_url`. A newer link invalidates the older one.
- Resend: four requests in an hour all returned 202 and three emails were sent in total; unknown and active addresses received nothing.
- `token_hash` is 64-character hex for every row; passwords start `argon2$argon2id`. Neither token appears in server or worker logs.
- Audit rows `auth.registered` (data: role, method) and `auth.email_verified` (empty), and outbox rows `user.registered` and `user.email_verified`, hold no email or name.
- A repeat registration of a verified account sent exactly one "You already have a CrowdRaise account" email.
- OpenAPI lists all three endpoints with 400 and 429 examples.
- Timing over 20 registrations: median 37 ms, p95 43 ms.
- `make test`: Core 444 passed, AI 64 passed (18 deselected), realtime 29 passed. `make lint`: ruff, format and mypy clean for the F01 files.

**Notes for the next engineer**: add a purpose to `TOKEN_EMAILS` (AUTH-F05 reset, AUTH-F10 invite) and call `issue_email_token` then `send_token_email` inside the same transaction. Never pass a raw token to `notify()`. `user.registered` and `user.email_verified` have no subscribers yet.

**Known limitations and follow-ups**
- The common-password list is the first 10,000 entries of Django's list; only 84 are 12+ characters, so the rule rarely rejects.
- A verify token for an account that is no longer `pending_email` returns `token_invalid`.
- The resend limiter counts every request and fails closed (no send) if Redis is down.
- The `IntegrityError` race path in `register` is implemented but not exercised.
- The status change is written directly; AUTH-F07 will route it through `set_status`.
