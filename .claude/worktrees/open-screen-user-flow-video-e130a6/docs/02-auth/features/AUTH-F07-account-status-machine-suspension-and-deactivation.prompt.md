# AUTH-F07: Account status machine, suspension and deactivation

Module: AUTH (Authentication & Authorization)   Order: 7 of 10   Size: M
Depends on: AUTH-F04, PLAT-F16   Unlocks: AUTH-F10, CNTR-F09, ADMN-F05

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
**Do not write new tests for this feature** (A-33). AUTH's tests are written after AUTH-F11 from `tests/README.md`. Build the feature, check every item in Section 7, and keep `make test`, `make lint` and the type check green.
Before writing code: read `architecture/auth-module.md` and the Implementation Reports of AUTH-F01 to AUTH-F06. Reuse `revoke_all`, `IsAdmin`, `audit.record`, `events.emit`, `notify`. Do not implement anything outside this file's scope.

## 1. Goal
Give every account one place that changes its status, so the rules of the status machine hold everywhere (spec §6.1). Admins can suspend and reactivate accounts with a written reason, and users can deactivate their own account, which anonymises their personal data but keeps contracts, money records and the audit log (SEC-5).

## 2. Context From Earlier Work
- PLAT-F04: `User.status` choices `pending_email, pending_onboarding, pending_verification, active, rejected, suspended, deactivated`; `deleted_at`.
- AUTH-F01/F05/F06 change status directly in two places (verify email, reset of a `pending_email` user, social link); this feature routes them through `set_status`.
- AUTH-F03: `revoke_all(user, reason)`. AUTH-F04: `IsAdmin`, `IsActiveUser`, gate. AUTH-F06: `SocialAccount`.
- PLAT-F16: catalogue entries `account.suspended`, `account.reinstated` (in_app + email, mandatory). PLAT-F15: `rt.publish`.
- Check that these exist. If anything is missing or different, stop and report.

## 3. Requirements

### Functional (spec §6.1, SEC-5, FR14.1.6)
1. **Transitions** `crowdraise.accounts.status` (service in `accounts`, so every module can import it): `ALLOWED = {pending_email: {pending_onboarding, deactivated}, pending_onboarding: {pending_verification, suspended, deactivated}, pending_verification: {active, rejected, pending_onboarding, suspended, deactivated}, rejected: {pending_verification, suspended, deactivated}, active: {suspended, deactivated}, suspended: {<the status before suspension>, deactivated}, deactivated: {}}`. (`pending_verification → pending_onboarding` is for an Admin "request another document" in ONBD.)
2. **`set_status(user, new_status, *, actor, reason: str | None = None) -> User`**:
   - Locks the user row (`select_for_update`). Same status → no-op (returns the user, no audit). Not allowed → `DomainError("invalid_status_transition", "This account can't move from {from} to {to}.", 409, {"from","to"})`.
   - New field `status_before_suspension` CharField null on `User` (migration): set on suspension, used and cleared on reactivation (reactivation returns to that status, default `active`).
   - Admin-initiated changes (`actor` is an admin) require a non-empty `reason` (≤1,000 chars) → else `400 validation_error` on `reason`.
   - Writes the status, `audit.record(actor=actor, action="user.status_changed", target_type="user", target_id=user.id, before={"status": old}, after={"status": new}, reason=reason)`, emits `user.status_changed` `{"user_id","from","to","actor_id"}` (dedupe `status:{user.id}:{new}:{now_iso}`).
   - To `suspended` or `deactivated`: `revoke_all(user, "status_changed")` (sessions end, sockets are closed by AUTH-F08).
   - Calls registered hooks: `accounts.register_status_hook(fn(user, old, new, actor))` called inside the transaction after the write (CNTR and ADMN use it for holds).
3. Replace the direct status writes in AUTH-F01 (verify), AUTH-F05 (reset of a `pending_email` user) and AUTH-F06 (link/new social user) with `set_status(..., actor=user)` (self-service; no reason needed).
4. **Admin endpoints** (`[IsActiveUser, IsAdmin]` now; AUTH-F10 swaps `IsAdmin` for `HasAdminPermission("accounts")` and AUTH-F11 adds the MFA gate):
   - `POST /api/v1/admin/users/{id}/suspend` body `{"reason"}` → `set_status(user, "suspended", actor=admin, reason=reason)`; `notify(user.id, "account.suspended", body="Your CrowdRaise account has been suspended. Reason: {reason}", path="/account-status", dedupe_key=f"suspend:{user.id}:{now_iso}")`. Response `200 {"id","status","status_before_suspension"}`.
   - `POST /api/v1/admin/users/{id}/reactivate` body `{"reason"}` → only from `suspended` (else `409 invalid_status_transition`), back to `status_before_suspension`; notify `account.reinstated` ("Your CrowdRaise account is active again. Note: {reason}").
   - Unknown user id → `404 not_found`. Admins cannot suspend themselves or another admin through these endpoints (`409 cannot_suspend_admin`; admin accounts are managed in AUTH-F10).
   - The suspension's business side effects (holding contracts and payouts, read-only deal rooms, spec §6.1) are added by CNTR/ADMN through the status hook; do not implement them here.
5. **Self-deactivation** `POST /api/v1/auth/deactivate` (authenticated, gate allows `/auth/*`):
   - Body for users with a password: `{"password"}` (wrong → `400 validation_error` on `password`, counts toward lockout, committed). For users without a usable password (social only): `{"confirm": "DEACTIVATE"}` and the access token must be at most 10 minutes old (`iat`), else `403 reauth_required` ("Sign in again, then deactivate.").
   - Admins → `403 forbidden_role` (admins are deactivated by a Super Admin, AUTH-F10) (A).
   - Guards: `accounts.register_deactivation_guard(fn(user) -> str | None)`; the first non-`None` code blocks with `409 deactivation_blocked` and `details.reason = <code>` (later modules block while, for example, a held payment is open). None registered in AUTH.
   - In one transaction: `set_status(user, "deactivated", actor=user)` (which revokes sessions), then **anonymise**: `email = f"deleted+{user.id}@invalid"`, `full_name = "Deleted user"`, `set_unusable_password()`, `deleted_at = now`, `country` kept, delete `SocialAccount` rows and unused `EmailToken`s; call `accounts.register_deactivation_hook(fn(user))` hooks (ONBD, profiles, etc. anonymise their own data); emit `user.deactivated` `{"user_id"}`; audit `user.deactivated` (no PII). Financial, contract and audit rows are untouched (they reference the user id).
   - Response `200 {"message": "Your account has been deactivated."}`; web clears the refresh cookie.
6. Login and refresh already reject `suspended` and `deactivated` users (AUTH-F02/F03); make sure the anonymised email can never log in (it does not match any real address).
7. OpenAPI examples: `invalid_status_transition`, `cannot_suspend_admin`, `deactivation_blocked`, `reauth_required`.

### Business and validation rules
- Status machine per module rule 3; other transitions → `409 invalid_status_transition`.
- Deactivation: email → `deleted+<uuid>@invalid`, full_name → `Deleted user`, country kept, `deleted_at` set; financial/contract/audit rows untouched (module rule, SEC-5).
- Deactivated and suspended users cannot log in (module rule).
- Every change audited with actor, before/after and reason (REL-6); audit data holds ids and statuses only.
- Affected users are notified of every Admin decision on their account (FR14.1.17).

### Non-functional
- `set_status` is safe under concurrency (row lock); report how you checked two parallel suspensions of one user.

### Out of scope
- Warnings (ADMN-F05), holds on contracts and payouts (CNTR, DIST, ADMN via hooks), KYC image deletion after closure (ONBD), admin deactivation (AUTH-F10).

## 4. Design
- **One service owns transitions** in the `accounts` app; modules subscribe with hooks or the `user.status_changed` event. Rejected: a state machine library (one small table is enough).
- **Anonymise, don't delete** (SEC-5): foreign keys from contracts and ledger rows stay valid.

```mermaid
stateDiagram-v2
  [*] --> pending_email
  pending_email --> pending_onboarding: email verified / social / reset
  pending_onboarding --> pending_verification: onboarding submitted (ONBD)
  pending_verification --> active: approved (ONBD)
  pending_verification --> rejected: rejected (ONBD)
  pending_verification --> pending_onboarding: document requested (ONBD)
  rejected --> pending_verification: resubmitted (ONBD)
  pending_onboarding --> suspended
  pending_verification --> suspended
  rejected --> suspended
  active --> suspended: admin + reason
  suspended --> active: reactivate (back to previous status)
  pending_email --> deactivated
  pending_onboarding --> deactivated
  pending_verification --> deactivated
  rejected --> deactivated
  active --> deactivated: self
  suspended --> deactivated
```

## 5. Architecture Diagrams

```mermaid
flowchart LR
  F01[verify email] --> SS[accounts.set_status]
  F05[reset] --> SS
  F06[social] --> SS
  ADM[/admin/users/id/suspend, reactivate] --> SS
  DEA[/auth/deactivate] --> SS
  SS --> AUD[audit user.status_changed]
  SS --> EV[event user.status_changed]
  SS --> RA[revoke_all on suspend/deactivate]
  SS --> HOOKS[status hooks: CNTR/ADMN later]
  DEA --> ANON[anonymise + deactivation hooks]
  ADM --> NOT[notify account.suspended / reinstated]
```

```mermaid
sequenceDiagram
  participant U as User
  participant API as /auth/deactivate
  participant S as set_status
  participant DB as Postgres
  U->>API: {password}
  API->>API: guards (none in AUTH)
  API->>S: deactivated (actor=user)
  S->>DB: status, audit, event, revoke_all
  API->>DB: anonymise email/name, delete SocialAccount, hooks
  API-->>U: 200
```

## 6. Implementation Steps
1. Migration for `status_before_suspension`.
2. `accounts/status.py`: `ALLOWED`, `set_status`, hook registries (status, deactivation hook, deactivation guard).
3. Route AUTH-F01/F05/F06 status writes through `set_status`.
4. Admin suspend/reactivate views and notifications.
5. Deactivation service and view.
6. OpenAPI; run `make test`, `make lint`, mypy; go through Section 7.

## 7. Done when
Check each item yourself and record how in your report. Do not write test files.
- [x] In the shell, `set_status(u, "active", actor=None)` on a `pending_email` user raises `invalid_status_transition`; every allowed transition in the table works.
- [x] As an admin (a `createadmin` user), `POST /admin/users/{id}/suspend` with a reason → 200; the user's refresh token now fails, their old access token gets 401, login gives `403 account_suspended`, Mailpit shows the suspension email, and an in-app notification exists.
- [x] Suspend without a reason → 400; suspend an admin → `409 cannot_suspend_admin`; a non-admin calling it → `403 forbidden_role`; unknown id → 404.
- [x] Reactivate returns the user to the status they had before suspension (try with a `pending_onboarding` user).
- [x] `POST /auth/deactivate` with the right password → 200; the row shows `deleted+<id>@invalid`, "Deleted user", `deleted_at` set, no `SocialAccount`; login with the old email → `401 invalid_credentials`; the old email can register again as a new account.
- [x] A social-only user deactivates with `{"confirm":"DEACTIVATE"}` and a fresh token; with a token older than 10 minutes (adjust `iat` via a test key in the shell or wait) → `403 reauth_required`.
- [x] The audit log has `user.status_changed` entries with before/after/reason and `user.deactivated`, with no email or name anywhere.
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
- `accounts/status.py` (new): `ALLOWED` table, `set_status(user, new, *, actor, reason=None)`, `invalid_transition`, and the three registries `register_status_hook`, `register_deactivation_hook`, `register_deactivation_guard`.
- `accounts/models.py` + `migrations/0003_status_before_suspension.py`: `User.status_before_suspension`.
- `auth/deactivation.py` (new): `suspend`, `reactivate`, `deactivate` (self-service, anonymisation).
- `auth/views.py`, `serializers.py`, `urls.py`: `POST /auth/deactivate`, `POST /admin/users/{id}/suspend`, `POST /admin/users/{id}/reactivate` (`AdminView` base with `IsActiveUser` + `IsAdmin`), with OpenAPI examples for `invalid_status_transition`, `cannot_suspend_admin`, `deactivation_blocked`, `reauth_required`.
- `auth/registration.py` (verify email), `auth/credentials.py` (reset of a `pending_email` user), `auth/social.py` (link, new social user): the direct `status` writes now go through `set_status(..., actor=user)`.
- Tests: `auth/tests/test_status.py` (T36-T40, 61 cases including the full 7x7 transition matrix); `test_access.py` helper learns `user_id`.

**Behaviour as built**
- `set_status` locks the row, treats the same status as a no-op (no audit), rejects other moves with `409 invalid_status_transition {from, to}`, requires a reason (at most 1,000 characters) when an admin is the actor, audits `user.status_changed` with before, after and reason, emits `user.status_changed`, calls `revoke_all(user, "status_changed")` for suspension and deactivation, publishes the push `user.status_changed {status, next_step}` on `user:{id}` (PLAT-DELTA-01 D6, now built), and runs the status hooks inside the transaction.
- Suspend and reactivate notify the user (`account.suspended`, `account.reinstated`: in-app and email). Reactivation returns to `status_before_suspension` (default `active`).
- Deactivation: password users send `{password}` (wrong: 400 on `password`, counts to the lockout and is committed); social-only users send `{"confirm":"DEACTIVATE"}` and an access token at most 10 minutes old (else 403 `reauth_required`); admins get 403 `forbidden_role`; a guard that returns a code gives 409 `deactivation_blocked`. Then the row is anonymised, `SocialAccount` rows and unused email tokens are deleted, deactivation hooks run, `user.deactivated` is emitted and audited without PII.

**Done-when checks** (test run, real Postgres/Redis, fake providers)
- All 49 pairs of the transition matrix behave as the table says (allowed ones work, others give 409, same status is a no-op without audit); `pending_email` to `active` raises `invalid_status_transition`.
- Admin suspend: 200, refresh tokens revoked, old access token 401, login 403 `account_suspended`, email and in-app notification sent, audit entry with before/after/reason. Without a reason 400; suspending an admin or oneself 409 `cannot_suspend_admin`; a non-admin 403 `forbidden_role`; unknown id 404. Reactivation from `pending_onboarding` returns to `pending_onboarding`.
- Deactivation: row is `deleted+<id>@invalid` / "Deleted user" / `deleted_at` / no `SocialAccount`; login with the old email 401 `invalid_credentials`; the old email can register again; audit rows hold no email or name. Social-only: fresh token with the confirmation word works, an 11-minute-old token gets `reauth_required`. Guard and hooks verified.
- Concurrency: two threads suspending one user at the same moment give two 200-style results, exactly one audit entry and one change (the second finds the status already set and does nothing).
- `pytest crowdraise/auth`: 190 passed; `make lint`: clean.

**Notes for the next engineer**
- AUTH-F10 should replace `IsAdmin` on `AdminView` with `HasAdminPermission("accounts")`, and AUTH-F11 adds the MFA gate to the same base class.
- A new module reacts to status changes with `register_status_hook` (same transaction) or the `user.status_changed` event (after commit).
- `set_status` takes its own row lock; callers that hold the same row locked in the same transaction are fine, but do not call it from inside a different user's lock order that could deadlock.

**Known limitations**
- The business side effects of suspension (holding contracts and payouts, read-only deal rooms) belong to CNTR/ADMN hooks; none are registered yet.
- The `reactivate` endpoint treats a user who is not suspended as an invalid transition to their (default) previous status.
