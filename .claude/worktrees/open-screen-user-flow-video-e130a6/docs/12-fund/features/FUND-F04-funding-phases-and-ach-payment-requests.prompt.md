# FUND-F04: Funding phases and ACH payment requests

Module: FUND (Ledger, Held Payments & Contract Funding)   Order: 4 of 9   Size: M
Depends on: FUND-F02, FUND-F03, ONBD-F08, ONBD-F13   Unlocks: FUND-F05

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/fund-module.md` (FUND-A2, A3, A4, A8, A10, A11) and the Implementation Reports of FUND-F02, FUND-F03, ONBD-F08 (`eligibility.require_financial_eligibility`, `assert_financial_eligible`), ONBD-F13 (`eligibility.require_accreditation`, `accreditation.assert_current`), CNTR-F01/F02 (`terms_snapshot` shape, `on_hold`), PLAT-F05 (`@idempotent`), PLAT-F16 (`notify`) and PLAT-F20 (`platform_settings.get`). Reuse them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All FUND tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Turn the signed contract's funding terms into dated payment phases, and give the investor exact ACH funding instructions for each phase: the phase amount, the 1% platform fee on top, the processing cost, one hosted checkout link and an expiry (spec M7 item 3 / FR7.1.2, M8 item 11, D-37). Investments are paid by ACH Direct Debit only; cards and PayPal are refused. The phase only becomes paid when the verified webhook says so (F05), never because the investor clicked something.

## 2. Context From Earlier Work
- FUND-F02: `payments.provider().create_payment_request(...)`, `estimate_processing_cost(...)`; FUND-F03: `held.require(contract)`, `held.transfer_group(contract)`, event `held_payment.created`.
- CNTR-F01/F02: `Contract` fields `status`, `funding_mode`, `currency`, `investor`, `founder`, `on_hold`, `terms_snapshot` with `investment_amount` (minor units), `funding_phases[{seq, amount, due_date}]` (amount in minor units, `due_date` as `YYYY-MM-DD`), `title`; `contracts.for_participant(user, id)`; event `contract.state_changed`.
- ONBD-F08 and ONBD-F13: `eligibility.require_financial_eligibility` (403 `country_required|country_not_supported|state_required`), `eligibility.require_accreditation` (403 `accreditation_required`), `accreditation.assert_current(user)`.
- PLAT-F20: `platform_settings.get("HELD_PAYMENTS_ENABLED")`, `get("platform_fee_investor_pct")`; PLAT-F09: `providers.modes()`.
- PLAT-F05: `@idempotent()`; PLAT-F16: `notify(user_id, event_type, *, body, payload, path, dedupe_key)` with the catalogue entry `phase.funding_instructions` (mandatory).
- If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional (spec M7 item 3, FR7.1.2, M8 items 2 and 11, module rules 5, 6, 14, 18)
1. Models in `crowdraise/funding/models.py`:
   - `FundingPhase(BaseModel)`: `contract` FK (PROTECT), `seq` PositiveSmallInteger, `amount_minor` BigInteger (> 0), `investor_fee_minor` BigInteger (≥ 0), `processing_cost_minor` BigInteger default 0, `currency`, `due_at`, `opens_at`, `status` (`scheduled, instructions_sent, paid, overdue, failed, cancelled, refunded`), `payment_request_ref` CharField(100, blank; the current provider payment request id), `provider_ref` CharField(100, blank; the charge id, set in F05), `checkout_url` CharField(500, blank), `request_expires_at` null, `request_count` PositiveSmallInteger default 0, `payment_started_at` null, `paid_at` null, `failure_reason` CharField(200, blank), `failure_kind` (`failed`|`returned`, null), `blocked_reason` CharField(40, blank), `reminders_sent` JSONField (list, default `[]`), `timer_resume_at` null, `refunded_minor` BigInteger default 0, `fee_refunded_minor` BigInteger default 0. Unique `(contract, seq)`. Check constraints: `amount_minor > 0`, `refunded_minor <= amount_minor`.
2. `funding/gate.py` (FUND-A2): `enabled() -> bool` = `platform_settings.get("HELD_PAYMENTS_ENABLED")` **or** payments provider mode is `fake`; `assert_enabled()` raises `DomainError("held_payments_disabled", "Payments aren't switched on yet.", status=409)`. This is the single place the switch is read for funding.
3. `funding/fees.py` (first part; F06 extends it): `FeeRates(investor_pct: Decimal, founder_pct: Decimal, frozen: bool)`, `rates_for(contract) -> FeeRates` reading the live settings `platform_fee_investor_pct` and `platform_fee_founder_pct` with `frozen=False` (F06 replaces the source with the per-contract frozen row), `investor_fee(amount_minor: int, contract) -> int` = `money.percent_of(amount_minor, rates.investor_pct)` (half up) and `founder_fee(amount_minor: int, contract) -> int` likewise with the founder rate.
4. Phase creation: `@events.subscribe("contract.state_changed")` with `to == "AWAITING_FUNDING"` enqueues task `funding.create_phases(contract_id)`. The task (idempotent: if phases exist, return) builds rows in one transaction:
   - `lump_sum` (or phased with exactly one phase): one phase, `seq=1`, `amount = terms_snapshot.investment_amount`, `due_at = entered_awaiting_funding_at + 14 days` (module rule 5; the transition time from the event), `opens_at = now`.
   - `phased`: rows from `terms_snapshot.funding_phases` ordered by `seq`; `due_at = due_date 23:59:59 UTC`; `opens_at = now` for seq 1 and `max(now, due_at − 7 days)` for seq n > 1 (module rule 14).
   - `investor_fee_minor = fees.investor_fee(amount, contract)` per phase (half up per payment). `status="scheduled"`.
   - Validate Σ phase amounts == `investment_amount` and every `due_at` in the future and increasing; on failure create **no** rows, call `contracts.set_hold(contract, source="admin", reason="funding_terms_mismatch", actor=None)`, `audit.record(action="funding.phases_invalid", ...)` and notify admins (item 11). The contract then waits for an Admin (module rule 5).
   - Emit `funding.phases_created {contract_id}` and enqueue `open_due_phases`.
5. Opening and issuing, in `funding/services.py`:
   - `issue_instructions(phase_id, *, actor_user=None, automatic: bool) -> FundingPhase` (one transaction around the DB part, `select_for_update` on the phase; the provider call is made after the lock is taken and its idempotency key makes a repeat safe):
     1. `gate.assert_enabled()`.
     2. Contract `status` must be `AWAITING_FUNDING` or `PARTIALLY_FUNDED` (else `409 invalid_status_transition`, `details.status`); `contract.on_hold` → `409 contract_on_hold`; `held.require(contract)` → `409 held_payment_missing`.
     3. Phase status must be `scheduled` (only when `opens_at <= now`, else `409 phase_not_open` with `details.opens_at`), `instructions_sent` (reuse the live request if `request_expires_at > now + 5 min`, otherwise create a new one), `failed`, or `overdue`; `paid`, `cancelled`, `refunded` → `409 invalid_status_transition`.
     4. Eligibility: `eligibility.assert_financial_eligible(contract.investor)` and `accreditation.assert_current(contract.investor)`. For `automatic=True` a failure does **not** raise: set `phase.blocked_reason` to `country_not_supported|state_required|country_required|accreditation_required`, leave the phase `scheduled`, log INFO `funding.instructions_blocked`, return. For `automatic=False` the 403 propagates.
     5. `processing_cost_minor = provider.estimate_processing_cost(amount_minor=amount+fee, currency, method="ach_debit")` if `settings.FUND_PASS_THROUGH_PROCESSING_COSTS` (env, default `true`, FUND-A3), else 0.
     6. `amount_due = amount_minor + investor_fee_minor + processing_cost_minor`; `request = provider.create_payment_request(amount_minor=amount_due, currency, method="ach_debit", metadata={"kind":"funding","contract_id":…,"phase_id":…,"seq":"1","transfer_group":…,"investor_id":…,"amount_minor":…,"fee_minor":…,"cost_minor":…}, success_url=f"{WEB_ORIGIN}/contracts/{id}/payment-return?phase={seq}&result=success", cancel_url=f"…&result=cancel", idempotency_key=f"phase:{phase.id}:req:{phase.request_count + 1}")`.
     7. Save `payment_request_ref`, `checkout_url`, `request_expires_at`, `processing_cost_minor`, `request_count += 1`, `status="instructions_sent"`, clear `failure_reason`, `failure_kind`, `payment_started_at`, `blocked_reason`.
     8. `audit.record(actor=actor_user, action="funding.instructions_issued", target_type="funding_phase", target_id=phase.id, data={"seq", "request_count"})`; `events.emit("phase.instructions_sent", {...}, dedupe_key=f"phase.instructions_sent:{phase.id}:{phase.request_count}")`; `notify(contract.investor_id, "phase.funding_instructions", body=…, payload={"contract_id","phase_id","seq"}, path=f"/contracts/{contract.id}#payments", dedupe_key=f"phase.funding_instructions:{phase.id}:{phase.request_count}")`. Body: "Funding instructions for phase {seq} are ready. Pay {amount_due formatted} by {due date}. Only {phase amount} is held for this contract." (no recommendation or "escrow" wording).
   - Task `funding.open_due_phases` (Celery beat every 10 minutes **and** enqueued by events `held_payment.created`, `funding.phases_created`, `accreditation.verified`, and `settings.changed` when the changed key is `HELD_PAYMENTS_ENABLED`): for every phase `scheduled` with `opens_at <= now` on a contract in `AWAITING_FUNDING|PARTIALLY_FUNDED` not on hold, call `issue_instructions(..., automatic=True)`; one phase failing must not stop the others (catch, log, continue).
   - Cancelling: `@events.subscribe("contract.state_changed")` with `to == "TERMINATED"` sets every phase in `scheduled, instructions_sent, overdue, failed` to `cancelled` (paid phases are left for F09).
6. Endpoints in `funding/api/` (FE contract FUND-S01, FUND-S08; FUND-A10, FUND-A11):
   - `GET /api/v1/contracts/{id}/phases` → `200 {"results": [Phase…], "next_cursor": null}` (the PLAT list envelope; at most a dozen rows). `Phase` = `{seq, amount_minor, investor_fee_minor, processing_cost_minor, total_charged_minor, amount_due_minor, currency, due_at, opens_at, grace_ends_at, status, payment_started_at, paid_at, failure_reason, failure_kind, blocked_reason, refunded_minor}` where `total_charged_minor = amount + investor_fee`, `amount_due_minor = total_charged + processing_cost` and `grace_ends_at = due_at + FUNDING_GRACE_DAYS`. Visible to the contract's two parties and to an admin with `contracts`/`monitoring`; others `404`. `blocked_reason` is shown only to the investor.
   - `GET /api/v1/contracts/{id}/phases/{seq}/funding-instructions` → `200`:
     ```json
     {"phase_seq":1,"phase_amount_minor":10000000,"platform_fee_minor":100000,"processing_cost_minor":500,
      "total_charged_minor":10100000,"amount_due_minor":10100500,"platform_fee_investor_pct":"1.00",
      "currency":"USD","due_at":"2027-03-15T23:59:59Z","checkout_url":"https://…","expires_at":"2027-03-02T10:00:00Z",
      "payment_methods":["us_bank_account"],"status":"instructions_sent"}
     ```
     No side effects. `checkout_url` and `expires_at` are `null` when no live request exists. Permission chain: `IsActiveUser`, `require_financial_eligibility`, `require_accreditation`, then a party check: the contract's investor only (the founder gets `403 forbidden_role`; a non-participant `404 not_found`). Phase `scheduled` returns `200` with `status="scheduled"` and null link. Unknown `seq` → `404`.
   - `POST /api/v1/contracts/{id}/phases/{seq}/funding-instructions` with `@idempotent()` (`Idempotency-Key` required → `400 idempotency_key_required`), optional body `{"method": "ach_debit"}` (any other value → `422 method_not_allowed`: "Investments can only be paid by ACH bank debit."), same permission chain; calls `issue_instructions(automatic=False)` and returns the same shape as the GET with `200`. The old plan name `…/payment-link` is **not** built (OQ-FE-81 default).
   - Error codes used (exact): `held_payments_disabled` 409, `contract_on_hold` 409, `held_payment_missing` 409, `phase_not_open` 409, `invalid_status_transition` 409, `method_not_allowed` 422, plus ONBD's `country_*`/`state_required` and `accreditation_required` 403. OpenAPI examples for each.
7. Settings (env, documented in `infra/.env.example`): `FUNDING_GRACE_DAYS=7` (used by F08, read here for `grace_ends_at`), `FUND_PASS_THROUGH_PROCESSING_COSTS=true`, `WEB_ORIGIN`, `PAYMENT_REQUEST_TTL_HOURS` (F02).
8. Admin alert helper `funding/alerts.py`: `notify_admins(event_type, *, body, payload, area="monitoring", dedupe_key)` sends the notification to every active admin holding `area` (and every Super Admin) using AUTH-F10's permission lookup; used here and by F05, F07, F08, F09. Notification types come from the PLAT catalogue (F07 and F09 add the missing ones, FUND-A6).
9. Logging: INFO `funding.phase.issued {contract_id, seq, request_count}`; never log `checkout_url`, amounts of other users, or emails.

### Business and validation rules
- Phase 1 is issued immediately on AWAITING_FUNDING; phase n > 1 at `due_at − 7 days` (rule 14). Lump-sum due is 14 days after entering AWAITING_FUNDING (rule 5).
- Funding is allowed only for a US-eligible investor with a current accreditation (rules 6 and 18).
- Amount due = phase amount + investor fee (+ pass-through processing cost, FUND-A3); the investor fee is the contract's investor percentage of **that phase amount**, rounded half up per payment (rule 16); only the phase amount is held (rule 15).
- Cards, PayPal and every method except ACH are refused (rule 14, D-37).
- Money-changing POST requires an `Idempotency-Key`; a double click creates one request (rule 11).

### Non-functional
- `GET phases` ≤ 4 queries; `issue_instructions` excluding the provider call < 100 ms; `open_due_phases` handles 1,000 phases in < 60 s.

### Out of scope
- Receiving payments (F05), reminders and default (F08), refunds (F09), fee freezing (F06), the FE panel (F10).

## 4. Design
- **Rows created at AWAITING_FUNDING, instructions opened by time**: phases exist (and are visible as `scheduled`) from the start, so the frontend shows the whole schedule.
- **Automatic issue never raises**: an investor whose accreditation lapsed must not make a worker fail; the phase waits with a `blocked_reason` and the investor sees why.
- **`amount_due` vs `total_charged`**: `total_charged` is what the contract and fee screens show (phase + CrowdRaise fee, rule 16); `amount_due` adds the processing cost so the webhook amount check is exact (FUND-A3).

## 5. Architecture Diagrams

```mermaid
stateDiagram-v2
  [*] --> scheduled: phases created on AWAITING_FUNDING
  scheduled --> instructions_sent: opens_at reached, request issued
  instructions_sent --> instructions_sent: new request after expiry
  instructions_sent --> paid: succeeded webhook (F05)
  instructions_sent --> failed: failed webhook (F05)
  failed --> instructions_sent: investor requests again
  instructions_sent --> overdue: due_at passed (F08)
  overdue --> instructions_sent: new request
  paid --> failed: ACH return (F07)
  scheduled --> cancelled: contract TERMINATED
  instructions_sent --> cancelled: contract TERMINATED
  paid --> refunded: refund (F09)
```

```mermaid
sequenceDiagram
  participant I as Investor (web)
  participant A as POST funding-instructions
  participant S as issue_instructions
  participant P as payments.provider
  participant N as notify
  I->>A: Idempotency-Key
  A->>A: eligibility + accreditation + party check
  A->>S: phase, automatic=false
  S->>S: gate, status, hold, held payment
  S->>P: create_payment_request(ach_debit, amount_due)
  P-->>S: checkout_url + expires_at
  S->>N: phase.funding_instructions
  A-->>I: 200 instructions
```

## 6. Implementation Steps
1. Add `FundingPhase`, migration, `gate.py`, `fees.py` (live-rate version) and `alerts.py`.
2. Write `create_phases` task and handler, including validation and the hold on mismatch.
3. Write `issue_instructions`, `open_due_phases` (beat entry in `config/celery.py`) and the cancel handler.
4. Write the three endpoints with the permission chain, serializers, error codes and OpenAPI examples.
5. Run `make lint`, `make test`; do the manual checks.
6. Update `architecture/fund-module.md`, `progress.md` and Section 9.

## 7. Done when
- [ ] `make lint` is clean, migrations apply and `make test` passes (no new tests are required for this feature).
- [ ] Manual check (fake provider): a lump-sum contract of 100,000.00 USD moved to AWAITING_FUNDING gets one phase `instructions_sent` with `amount_minor=10000000`, `investor_fee_minor=100000`, `processing_cost_minor=500`, `amount_due_minor=10100500`, and the investor has one `phase.funding_instructions` notification.
- [ ] Manual check: a phased contract with three phases creates three rows (`scheduled`, phase 1 opened, phases 2–3 with `opens_at` seven days before their due date); phases that do not sum to the investment amount create no rows and put the contract on hold.
- [ ] Manual check: `GET …/funding-instructions` as the investor returns the shape above and creates nothing (repeat shows the same `checkout_url`); as the founder `403 forbidden_role`; as a stranger `404`; for an investor with an expired accreditation `403 accreditation_required`.
- [ ] Manual check: `POST …/funding-instructions` twice with the same `Idempotency-Key` creates one provider request; without the header `400 idempotency_key_required`; with body `{"method":"card"}` `422 method_not_allowed`.
- [ ] Manual check: `HELD_PAYMENTS_ENABLED=false` with the fake provider still issues instructions; with `PROVIDER_PAYMENTS` mocked as non-fake the POST returns `409 held_payments_disabled`. A contract with `on_hold=true` returns `409 contract_on_hold`.
- [ ] Manual check: terminating the contract sets unpaid phases `cancelled`; with `FUND_PASS_THROUGH_PROCESSING_COSTS=false` the processing cost is 0.
- [ ] `/api/v1/schema` lists the three operations with examples for every error code above.

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/fund-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] `progress.md` updated
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report

**Files created/modified**
- `apps/core/crowdraise/funding/models.py`, `funding/migrations/0002_funding_phase.py`: `FundingPhase`.
- `funding/constants.py`: phase statuses, issuable/cancellable sets, failure kinds, blocked reasons, timing constants, `HOLD_SOURCE`.
- `funding/gate.py`: the funding switch. `funding/fees.py`: live-rate fee arithmetic. `funding/alerts.py`: admin recipients and `notify_admins`.
- `funding/phases.py`: phase planning, `create_phases`, the invalid-terms hold, `cancel_unpaid`.
- `funding/services.py`: `issue_instructions`, `open_due_phases` (next to the F03 held-payment services).
- `funding/tasks.py`: `funding.create_phases`, `funding.open_due_phases`. `funding/events.py`: the trigger and cancel handlers.
- `funding/api/{serializers,views,urls}.py`: the three endpoints, error responses per status (F03's endpoint moved to the same style).
- `funding/__init__.py`: lazy `held` now uses `importlib.import_module` (the earlier `from crowdraise.funding import held` inside `__getattr__` recursed once another module imported `held` that way).
- `apps/core/crowdraise/contracts/constants.py`, `contracts/migrations/0006_funding_hold_source.py`: new hold source `funding`.
- `apps/core/config/celery.py`: beat entry `funding-open-due-phases` (600 s). `config/settings.py`: `FUNDING_GRACE_DAYS`, `FUND_PASS_THROUGH_PROCESSING_COSTS`. `infra/.env.example`: both documented.
- `crowdraise/events/tests/test_events.py`: the beat-schedule inventory now includes `funding.open_due_phases`.
- `docs/12-fund/architecture/fund-module.md`, `docs/12-fund/architecture/progress.md`, `docs/10-cntr/architecture/cntr-module.md`.

**Public interface as built**
- `gate.enabled() -> bool`, `gate.assert_enabled()`; `fees.FeeRates`, `fees.rates_for(contract)`, `fees.investor_fee(amount_minor, contract)`, `fees.founder_fee(amount_minor, contract)`; `alerts.admin_ids(area="monitoring")`, `alerts.notify_admins(event_type, *, body, payload, area="monitoring", dedupe_key, path="") -> int`.
- `phases.plan(contract, now)`, `phases.create_phases(contract_id) -> int`, `phases.cancel_unpaid(contract_id) -> int`.
- `services.issue_instructions(phase_id, *, actor_user=None, automatic) -> FundingPhase`, `services.open_due_phases() -> int`.
- `GET /api/v1/contracts/{id}/phases`, `GET|POST /api/v1/contracts/{id}/phases/{seq}/funding-instructions` with the Section 3 shapes; events `funding.phases_created {contract_id}`, `phase.instructions_sent {contract_id, phase_id, seq, request_count}`; audit `funding.phases_created`, `funding.phases_invalid`, `funding.phases_cancelled`, `funding.instructions_issued`.
- Deviations and their reasons:
  - **Hold source (decided by the project owner):** CNTR-F09's `set_hold` lets only an admin actor use the `admin` source, so `set_hold(source="admin", actor=None)` cannot work. CNTR gained a hold source `funding` (migration `contracts/0006`), which the system sets with `Actor.system("funding")` and only an Admin clears.
  - Admin alert for invalid terms uses the existing catalogue type `contract.held` (no funding alert type exists yet; FUND-A6 has F07/F09 add `payment.*`/`refund.*`). Recipients: admins with `monitoring` plus Super Admins.
  - Return URLs use the existing `FRONTEND_BASE_URL`; the spec's `WEB_ORIGIN` does not exist (same situation as `API_ORIGIN` in F02).
  - The spec's eligibility names are DRF permission classes in ONBD (`require_financial_eligibility`, `require_accreditation`); the service layer calls their functions `assert_financial_eligible` and `accreditation.assert_current`.
  - The lump-sum due date uses the `ContractTransition` row that entered AWAITING_FUNDING (the event payload has no timestamp); a "phased" contract with one phase is treated as a lump sum as the spec says, but its single amount must still equal `investment_amount`.
  - Additional validation on phased terms: phase numbers must be 1..n and every amount a positive integer (otherwise `InvalidPhases`, same hold path).
  - `open_due_phases` returns immediately when the gate is closed, so a disabled switch does not log one error per phase.
  - Audit `funding.phases_created` and `funding.phases_cancelled` are written in addition to the listed ones.
  - The read endpoint returns `checkout_url`/`expires_at` only while the request is live (`instructions_sent` and not expired).
  - Unknown `seq` is checked after the party check, so a stranger gets 404 and the founder 403 for any `seq`.

**Commands run and results**
- `ruff format` / `ruff check` on the changed packages: clean. `mypy crowdraise/funding crowdraise/contracts config`: `Success: no issues found in 59 source files`. `makemigrations --check`: `No changes detected`.
- Section 7 checks (throwaway pytest file, deleted afterwards), `8 passed` (after fixing the schema error responses, the mypy types in `phases.py` and two mistakes in the script itself):
  - Lump sum 10,000,000: one phase `instructions_sent`, amount 10,000,000, fee 100,000, cost 500, amount due 10,100,500, due exactly 14 days after the transition; one `phase.funding_instructions` notification: "Funding instructions for phase 1 are ready. Pay USD 101,005.00 by 2026-12-22. Only USD 100,000.00 is held for this contract."
  - Phased 3,000,000 + 3,000,000 + 4,000,000: three rows, phase 1 `instructions_sent`, phases 2–3 `scheduled` with `opens_at` exactly 7 days before due. 3 × 3,000,000 (≠ 10,000,000): 0 rows, contract `on_hold=True`, `hold_source="funding"`.
  - GET as investor: the Section 3 shape, two calls identical, `request_count` still 1. Founder → 403 `forbidden_role`; accredited stranger → 404; `seq=9` → 404; expired accreditation → 403 `accreditation_required`.
  - POST twice with key `k1` on a failed phase → both 200, identical bodies, `request_count` 2 (one new request). No key → 400 `idempotency_key_required`; `{"method":"card"}` → 422 `method_not_allowed`. `FUND_PASS_THROUGH_PROCESSING_COSTS=False` → cost 0, amount due 10,100,000.
  - `HELD_PAYMENTS_ENABLED` false (the default) with the fake provider: instructions issued. Provider modes patched to `real` → 409 `held_payments_disabled`. `on_hold=True` → 409 `contract_on_hold`.
  - `terminated_admin` → all three phases `cancelled`.
  - `GET …/phases` as investor: 200, 3 rows, `next_cursor` null, 2 queries; founder sees `blocked_reason` null; stranger 404.
  - `/api/v1/schema`: the three operations with examples for `held_payments_disabled`, `contract_on_hold`, `held_payment_missing`, `phase_not_open`, `invalid_status_transition`, `method_not_allowed`, `accreditation_required`, `country_required`, `country_not_supported`, `state_required`, `forbidden_role`, `not_found`, `idempotency_key_required`.
- Full suite (5 batches): 1,049 tests collected: 1,034 passed, 1 skipped, 2 failed, 12 errors. The failures and errors are the known environment-only ones: `test_p07` (needs ClamAV), `test_auth_t51` (500 ms argon2 timing), and 12 setup errors from the missing AI-service and real-time venvs. `ruff check .` shows only the pre-existing `dashboards/tests/test_push.py:25`.

**Notes for the next engineer**
- F05 matches webhooks on `metadata.phase_id` and `amount_due_minor` (= the request amount); set `provider_ref`, `paid_at`, `payment_started_at`, `failure_*` there.
- Always go through `issue_instructions` to create a request (it owns the idempotency key numbering `phase:{id}:req:{n}`).
- F06 replaces `fees.rates_for` with the frozen per-contract rates; `investor_fee` keeps its signature.
- F08 reads `FUNDING_GRACE_DAYS`, `reminders_sent`, `timer_resume_at`.

**Known limitations and follow-ups**
- A contract held for `funding_terms_mismatch` gets no phases. Its terms are immutable, so the Admin resolves it outside FUND (for example by terminating it); clearing the hold alone does not create phases. An Admin flow for this belongs to ADMN.
- A phase blocked by eligibility is retried every 10 minutes by the beat; there is no back-off.
