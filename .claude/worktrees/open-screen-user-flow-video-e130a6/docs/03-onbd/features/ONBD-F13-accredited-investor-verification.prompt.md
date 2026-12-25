# ONBD-F13: Accredited-investor verification

Module: ONBD (Profile Onboarding & User Verification)   Order: 10 of 10   Size: M
Depends on: ONBD-F08, PLAT-F09, PLAT-F20   Unlocks: LEGAL-F08, FUND-F04, ADMN-F09

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/onbd-module.md` and the Implementation Reports of ONBD-F01, ONBD-F08, PLAT-F05, PLAT-F07, PLAT-F09, PLAT-F12, PLAT-F16 and PLAT-F20. Reuse `@idempotent`, `providers.register/get`, `platform_settings.get`, `notify`, `audit.record`, `events.emit`, `storage` and `require_financial_eligibility`. Do not duplicate them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All ONBD tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Every raise on CrowdRaise is a private placement under SEC Rule 506(c), so every investor must be a verified accredited investor before they can sign a contract or fund. A third-party provider does the checking. This feature defines the provider interface (fake for now, D-36), the check lifecycle, the webhook that delivers the result, the 90-day validity with reminders, and the permission other modules use to block signing and funding. Self-certification is never accepted (spec M2 feature 9, LI-9, §1.4).

## 2. Context From Earlier Work
- PLAT-F09: provider registry and `GuardedProvider` (breaker, timeout), `ProviderError`, `ProviderNotConfigured`.
- PLAT-F20: `accreditation_valid_days` (int, default 90, 1–365). PLAT-F05: `@idempotent(required=True)` for `POST` money-like starts.
- PLAT-F16: catalogue already has `accreditation.verified`, `accreditation.rejected` (mandatory in_app+email) and `accreditation.expiring` (in_app+email). PLAT-F07: events and beat. PLAT-F12: `Document`, optional letter storage.
- ONBD-F01: investor profile. ONBD-F08: `eligibility.assert_financial_eligible`.
- AUTH: `HasRole("investor")`, `IsActiveUser`; the access gate allows `/onboarding/*` for non-active users. The webhook route is public (no JWT) and gate-exempt.
- If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional (spec M2 feature 9, LI-9, module rules 17–18)
1. Model `AccreditationCheck(BaseModel)`: `investor` FK User PROTECT, `provider` CharField(32), `method` choices `income, net_worth, professional_licence, entity, third_party_letter`, `status` choices `pending, verified, rejected, expired`, `provider_ref` CharField(128) (unique per provider), `redirect_url` CharField(1000) blank, `started_at`, `verified_at` null, `expires_at` null, `rejection_reason` CharField(300) blank, `letter_document` FK Document null, `expiry_reminder_sent_at` null. Partial unique constraint: at most one `pending` check per investor. Only the result, method, expiry, provider reference and optional letter are stored; no financial documents or figures (module data note).
2. Model `AccreditationWebhookEvent(BaseModel)`: `provider`, `event_id` CharField(128), `check` FK null, `received_at`, `outcome` CharField(32). Unique `(provider, event_id)` (dedupe).
3. Provider `accreditation` (`crowdraise/onboarding/accreditation/`), registered with `real=None` (provider open, D-36) and the fake:
   ```python
   class AccreditationProvider(Protocol):
       def start_check(self, *, investor_ref: str, method: str, return_url: str, callback_url: str) -> StartResult: ...   # StartResult(provider_ref, redirect_url)
       def verify_webhook(self, *, payload: bytes, signature: str, timestamp: str) -> WebhookEvent: ...   # raises WebhookSignatureError
       def methods(self) -> tuple[str, ...]: ...
   @dataclass
   class WebhookEvent: event_id: str; provider_ref: str; outcome: Literal["verified","rejected"]; reason: str | None; letter_ref: str | None
   ```
   `investor_ref` is a CrowdRaise-generated opaque id (a random UUID stored on the user's investor profile as `accreditation_ref`, add the field), never the email or name.
   `FakeAccreditationProvider`: `start_check` returns `provider_ref="fake_<uuid>"` and `redirect_url=f"{FRONTEND_BASE_URL}/fake-provider/accreditation?ref=..."`; signatures are HMAC-SHA256 over `f"{timestamp}.{payload}"` with `ACCREDITATION_WEBHOOK_SECRET` (env); the 5-minute window check is done by the shared verifier below; it supports three scripted results, `pass`, `fail`, `delayed` (no webhook until triggered), via `FakeAccreditationProvider.script(...)` and a dev-only helper `simulate_webhook(check, outcome)` returning a signed payload for local testing. Records `calls`.
4. Service `crowdraise/onboarding/accreditation/service.py` (imported as `accreditation`):
   - `start(user, method) -> AccreditationCheck`: investor only (`403 forbidden_role`); `eligibility.assert_financial_eligible(user)` first; method must be in the provider's `methods()` (`400 validation_error`); a `pending` check exists → `409 accreditation_pending`; a `verified` check that is more than 14 days from expiry → `409 accreditation_current` (renewal allowed only inside the 14-day window or after expiry/rejection); calls the provider with `return_url=f"{FRONTEND_BASE_URL}/onboarding/accreditation?return=1"` and `callback_url=f"{API_BASE_URL}/api/v1/webhooks/accreditation"`; creates the check `pending`; audit `accreditation.started` (ids and method only). Provider errors → `503 provider_unavailable` (registry behaviour).
   - `apply_webhook(event: WebhookEvent) -> str`: dedupe on `(provider, event_id)` (duplicate → outcome `duplicate`, no change); find the check by `provider_ref` (unknown → record outcome `unknown_ref`, return, no error to the provider); non-pending check → outcome `ignored`; `verified` → `status=verified`, `verified_at=now`, `expires_at = now + accreditation_valid_days` (setting read now), event `accreditation.verified` `{"check_id","investor_id","expires_at"}`, `notify(investor_id, "accreditation.verified", body="You're verified as an accredited investor.", path="/onboarding/accreditation", dedupe_key=f"accreditation.verified:{check.id}")`; `rejected` → `status=rejected`, `rejection_reason` (≤300, provider text), event `accreditation.rejected`, `notify(... "accreditation.rejected" ...)`. A letter reference, when the provider sends one, is stored as a `Document` of kind `other` owned by the investor via `storage.put_bytes` only if the adapter supplies bytes (fake: never). Audit `accreditation.result` (ids, method, outcome). All in one transaction.
   - `current(user) -> AccreditationCheck | None`: the latest `verified` check with `expires_at > now`, else `None`.
   - `assert_current(user) -> AccreditationCheck`: raises `403 accreditation_required` ("You need a current accredited-investor verification to sign or fund.") with `details = {"status": "none"|"pending"|"rejected"|"expired", "expires_at": iso|null}`.
   - `status_view(user) -> dict` for the endpoint (rule 6).
   - Admins can never mark anyone accredited: there is no admin write path in ONBD (state this in the report); any attempt by a future endpoint must go through `apply_webhook` only.
5. Permission `eligibility.require_accreditation` (in `eligibility.py`, a DRF permission class): `IsActiveUser` is assumed first; for users with role investor calls `accreditation.assert_current(user)`; other roles pass (founders do not need accreditation). Used by LEGAL send/sign and FUND funding (module rules 17–18). Because signing and funding also need US eligibility, they list both permissions.
6. Endpoints (investor role; non-active users allowed by the gate; `403 forbidden_role` for others):
   - `POST /api/v1/onboarding/accreditation` body `{"method"}` with `@idempotent(required=True)` → `201 {"id","status":"pending","method","redirect_url","started_at"}`.
   - `GET /api/v1/onboarding/accreditation` → `200 {"status": "none"|"pending"|"verified"|"rejected"|"expired", "method","started_at","verified_at","expires_at","reason","redirect_url","renewable":bool,"days_left":int|null,"methods":[...]}`. `status` is derived: latest check; `verified` with `expires_at <= now` shows `expired`. `renewable` is true when none/rejected/expired or `days_left ≤ 14`. `redirect_url` only while `pending`. `none` when there is no check (answers FE OQ-FE-87).
   - `POST /api/v1/webhooks/accreditation` (public, `authentication_classes=[]`, `AllowAny`, `gate_exempt=True`, throttled by IP, no CSRF): headers `X-Signature`, `X-Timestamp` (unix seconds). Verify with `provider.verify_webhook`; invalid signature → `401 invalid_signature`; timestamp older or newer than 300 s → `400 stale_webhook`; then `apply_webhook`; always `200 {"received": true}` for valid, even duplicates and unknown refs. Never log the payload; log `accreditation.webhook` with outcome and provider ref only.
7. Beat tasks (`onboarding.accreditation_expiry`, hourly):
   - Reminder: `verified` checks with `expires_at` within 14 days and `expiry_reminder_sent_at` null → `notify(investor_id, "accreditation.expiring", body="Your accredited-investor verification expires on <date>. Renew it so you can keep signing and funding.", path="/onboarding/accreditation", dedupe_key=f"accreditation.expiring:{check.id}")`, set `expiry_reminder_sent_at`, event `accreditation.expiring`.
   - Expiry: `verified` checks past `expires_at` → `status=expired`, event `accreditation.expired` `{"check_id","investor_id"}`, audit `accreditation.expired`. No notification beyond the earlier reminder (A).
8. `GET /api/v1/auth/me` gains `accreditation_status` for investors via AUTH's `register_me_extension` (`none|pending|verified|rejected|expired`) so guards and banners need no extra call. If that hook is missing, report instead of editing AUTH.
9. Config: add `ACCREDITATION_WEBHOOK_SECRET`, `API_BASE_URL`, `PROVIDER_ACCREDITATION` to `infra/.env.example`; add the fake to `GET /config` `provider_modes` automatically through the registry.
10. Seeder `onboarding.accreditation` (depends `onboarding.profiles`): demo investors get a `verified` check expiring in 60 days (investor1) and an `expired` one (investor2) for testing banners. Idempotent.

### Business and validation rules
- A check starts with one method; the result arrives only by the verified provider webhook (signature, 5-minute window, dedupe by event id).
- Valid for `accreditation_valid_days` (90) and must be current when signing and funding; reminder 14 days before expiry.
- Self-certification is never accepted; there is no endpoint that sets `verified` except the webhook path; admins cannot mark anyone accredited.
- `eligibility.require_accreditation` returns `403 accreditation_required` for an investor without a current verified check; an expired verification blocks new signatures until renewed.
- Investors must also be financially eligible (US) before starting a check.

### Non-functional
- Webhook handler responds within 1 s and is safe to receive twice concurrently (unique constraint + transaction).
- No personal data or financial figures are stored or logged.

### Out of scope
- A real provider adapter (D-36 open). Admin accreditation list (ADMN-F09). Applying the permission in LEGAL/FUND (those features do it). The web flow (ONBD-F14, frontend engineer).

## 4. Design
- **Webhook-only result** is the control that makes self-certification impossible: even a compromised admin account cannot flip a status.
- **Opaque `investor_ref`** keeps the investor's identity out of the provider interface until the provider's own flow collects it.
- **Derived `expired` in the read model** means expiry is correct even if the hourly task is late.
- Example webhook:
```
POST /api/v1/webhooks/accreditation
X-Timestamp: 1796230000
X-Signature: 9c1f...
{"event_id":"evt_123","provider_ref":"fake_6a2...","outcome":"verified"}
200 {"received":true}
```

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant I as Investor client
  participant API as Accreditation API
  participant P as accreditation provider
  participant W as Webhook endpoint
  I->>API: POST /onboarding/accreditation {method}
  API->>P: start_check(investor_ref, method, urls)
  P-->>API: provider_ref, redirect_url
  API-->>I: 201 redirect_url
  I->>P: complete check on provider site
  P->>W: POST webhook (signed)
  W->>W: verify signature, 5-min window, dedupe
  W->>API: apply_webhook → verified + expires_at
  API-->>I: notification accreditation.verified
```

```mermaid
stateDiagram-v2
  [*] --> pending: start
  pending --> verified: webhook verified
  pending --> rejected: webhook rejected
  verified --> expired: expires_at passed (hourly task)
  rejected --> pending: try again
  expired --> pending: renew
  verified --> pending: renew inside 14-day window
```

## 6. Implementation Steps
1. Add the models, the `accreditation_ref` field on `InvestorProfile` and migrations.
2. Write the provider interface, fake (with HMAC and `simulate_webhook`) and register `accreditation`.
3. Write the service functions and the `require_accreditation` permission.
4. Add the three endpoints with OpenAPI examples (`accreditation_pending`, `accreditation_current`, `accreditation_required`, `invalid_signature`, `stale_webhook`).
5. Add the beat task, the `/auth/me` extension and the seeder.
6. Update `.env.example`.
7. Run `make lint` and `make test`; do the manual checks.

## 7. Done when
- [ ] Migrations apply; `make lint` clean; `make test` passes.
- [ ] Manual check: an active US investor starts a check (`POST` with an `Idempotency-Key`), gets a `redirect_url`; `GET` shows `pending`; a second `POST` returns `409 accreditation_pending`.
- [ ] Manual check: posting the signed payload from `simulate_webhook(..., "verified")` moves the check to `verified` with `expires_at` 90 days out and creates in-app and email notifications; posting it again changes nothing; a bad signature gives `401`; a timestamp 10 minutes old gives `400 stale_webhook`.
- [ ] Manual check: a dummy view with `require_accreditation` returns `403 accreditation_required` (with `details.status`) for a new investor, 200 after verification, and again 403 after setting `expires_at` into the past.
- [ ] Manual check: a founder is not blocked by `require_accreditation`; `GET /onboarding/accreditation` as a founder returns `403 forbidden_role`.
- [ ] Manual check: running the beat task with a check 10 days from expiry sends exactly one `accreditation.expiring` notification; with a check past expiry it becomes `expired`.

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/onbd-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] `progress.md` updated
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report (left blank; the Implementer fills this in)
- Files created/modified (with one-line purpose each)
- Public interface as actually built (signatures/routes), including any deviations from Section 4 and why
- Commands run and real results (`make lint`, `make test` summary line, manual checks)
- Notes for the next engineer: how to call and extend this feature, pitfalls
- Known limitations and follow-ups
