# FUND-F03: Per-contract held payment

Module: FUND (Ledger, Held Payments & Contract Funding)   Order: 3 of 9   Size: S
Depends on: FUND-F01, FUND-F02, CNTR-F02   Unlocks: FUND-F04, MILE-F01

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/fund-module.md` (FUND-A1, A7) and the Implementation Reports of FUND-F01, FUND-F02, CNTR-F02 (`contract.state_changed` payload, `contracts.for_participant`) and AUTH-F10 (admin permission helpers). Reuse `ledger.account`, `ledger.balance`, `payments.provider()`, `events.subscribe` and `audit.record`. Do not duplicate them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All FUND tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Every contract gets its own place where the investor's money sits until a milestone is released: a Stripe Treasury financial account (the fake mirrors it) plus one `transfer_group` that tags every movement for that contract, and a matching ledger account (spec M8 item 1, FR8.1.1, D-3, D-38, §1.10 #7). Money of one contract can never mix with another's. CrowdRaise itself operates no bank or custody account; this record only points at the processor's account and shows the balance derived from the ledger.

## 2. Context From Earlier Work
- FUND-F01: `ledger.account(kind, owner, currency)`, `ledger.balance(account)`.
- FUND-F02: `payments.provider().create_held_payment(contract_id=..., currency=..., idempotency_key=...) -> HeldPaymentRef`.
- CNTR-F02: event `contract.state_changed` with payload `{contract_id, from, to, event, status_version, payload}`; `contracts.for_participant(user, contract_id)` (raises/returns 404 for non-participants).
- PLAT-F07: `@events.subscribe("<type>")`, `events.emit`; PLAT-F06 `audit.record`.
- AUTH-F10: admin permission check (`HasAdminPermission(area)` and the underlying effective-permission helper).
- If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional (spec M8 item 1, FR8.1.1, §1.10 #7, §9 table row PENDING_SIGNATURES → AWAITING_FUNDING)
1. New Django app `crowdraise.funding` (FUND-A1; add to `INSTALLED_APPS`) with `models.py`, `held.py`, `events.py`, `tasks.py`, `api/`.
2. Model `HeldPayment(BaseModel)` in `funding/models.py`: `contract` OneToOne to the CNTR `Contract` (PROTECT), `provider` (`stripe_treasury` | `fake`; set from the provider mode), `financial_account_id` CharField(100, blank until created), `transfer_group` CharField(100, blank until created, unique when not blank), `ledger_account` FK `ledger.LedgerAccount` (null until created), `currency` CharField(3), `status` (`creating`, `open`, `closed`; the API shows `creating` as `open`), `closed_at` DateTimeField null.
3. Event handler in `funding/events.py` (idempotent; enqueues only): `@events.subscribe("contract.state_changed")` → when `payload["to"] == "AWAITING_FUNDING"` call `create_held_payment_task.delay(contract_id)`. Other transitions do nothing here except item 6.
4. Task `funding.create_held_payment(contract_id)` in `tasks.py` (`acks_late`, `autoretry_for=(ProviderError,)`, `retry_backoff=30`, `max_retries=5`):
   1. In one transaction `get_or_create` the `HeldPayment` row (`status="creating"`, `currency=contract.currency`, `provider` from the registry mode) with the contract row locked (`select_for_update`); unique constraint makes a second run reuse it.
   2. If `financial_account_id` is already set → stop (idempotent).
   3. Call `payments.provider().create_held_payment(contract_id=str(contract.id), currency=contract.currency, idempotency_key=f"held:{contract.id}")` **outside** the transaction.
   4. In a new transaction: save `financial_account_id`, `transfer_group`, `ledger_account = ledger.account("held_payments", ("contract", contract.id), currency)`, `status="open"`; `audit.record(actor=None, action="held_payment.created", target_type="contract", target_id=contract.id, data={"held_payment_id", "provider"})`; `events.emit("held_payment.created", {"contract_id": ..., "held_payment_id": ...}, dedupe_key=f"held_payment.created:{contract.id}")`.
   5. After the retries are exhausted log ERROR `held_payment.create_failed` with `contract_id`; the failed task shows in Admin monitoring (PLAT-F08/ADMN-F14) and `POST /api/v1/jobs/{id}/retry` can rerun it.
5. Module `funding/held.py` (exported as `from crowdraise.funding import held`):
   - `for_contract(contract) -> HeldPayment | None`
   - `require(contract) -> HeldPayment` raising `DomainError("held_payment_missing", "The held payment for this contract is not ready yet.", status=409)` when missing or `creating`
   - `balance(contract) -> int` = `ledger.balance(held.ledger_account)` (0 when the row or account is missing)
   - `transfer_group(contract) -> str`
6. Closing: `@events.subscribe("contract.state_changed")` for `to in {"COMPLETED","TERMINATED"}` marks the `HeldPayment` `closed` (`closed_at=now`) **only when** `balance == 0`; if the balance is not 0 it stays `open` and the handler logs WARNING `held_payment.close_blocked` (refunds in F09 and releases in MILE bring it to 0; a later `held_payment.balance_zero` check in F09 closes it).
7. Endpoint (module.md §8, FE contract `FUND-S01`): `GET /api/v1/contracts/{id}/held-payment` in `funding/api/` → `200`:
   ```json
   {"contract_id":"6f1c…","balance_minor":10000000,"currency":"USD","status":"open","ready":true}
   ```
   `ready=false`, `balance_minor=0` while the row is `creating` or missing (the contract is in AWAITING_FUNDING or later). A contract still in DRAFT or PENDING_SIGNATURES returns `ready=false`, `status="open"` as well. Permissions: `IsActiveUser`; contract founder or investor via `contracts.for_participant`; an admin with the `contracts` or `monitoring` permission; everyone else `404 not_found` (never 403). The response never includes `financial_account_id` or `transfer_group` (processor identifiers stay server-side). Throttle `GlobalUserThrottle`. OpenAPI example for the three shapes.
8. Management command `manage.py backfill_held_payments` creates missing held payments for contracts already in `AWAITING_FUNDING`, `PARTIALLY_FUNDED`, `COOLING_OFF`, `ACTIVE` or `DISPUTED` (idempotent; prints a count). Used if the worker was down.

### Business and validation rules
- Exactly one held payment per contract: unique constraint on `contract`, idempotent handler and task, provider call keyed `held:{contract_id}` (module rule 13).
- Every movement for the contract carries `held_payment.transfer_group`; the ledger account is `held_payments` owned by the contract (module rule 13).
- Only participants and permitted admins can read it; others get 404 (§5.2 object access rule).
- The wording is "held payment" everywhere; the words "escrow" and "custody" never appear in code strings, OpenAPI text or logs (spec v1.5 wording, FE P-09), except in a comment explaining the rename.

### Non-functional
- The endpoint does at most 3 queries (contract access, held row, one `SUM`) and p95 < 80 ms.

### Out of scope
- Phases and payment requests (F04). Moving money into the financial account (F07). Releases (MILE).

## 4. Design
- **Create on the transition event, not inside the state machine** (A-02): CNTR never calls payment code; FUND reacts to `contract.state_changed`.
- **Provider call outside the DB transaction** so a slow processor never holds a row lock; the `creating` row plus the idempotency key make repeats safe.
- **`ready` flag** instead of an error while the account is being created: the frontend shows the panel and refetches on `held_payment.created` push.

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant C as CNTR state machine
  participant E as Outbox
  participant H as funding handler
  participant T as create_held_payment task
  participant P as payments.provider
  participant L as ledger
  C->>E: contract.state_changed (to AWAITING_FUNDING)
  E->>H: dispatch
  H->>T: enqueue
  T->>T: get_or_create HeldPayment (creating)
  T->>P: create_held_payment(key held:contract_id)
  P-->>T: financial_account_id + transfer_group
  T->>L: account(held_payments, contract)
  T->>E: held_payment.created
```

```mermaid
erDiagram
  CONTRACT ||--|| HELD_PAYMENT : "isolates money of"
  HELD_PAYMENT ||--|| LEDGER_ACCOUNT : "balance view"
  HELD_PAYMENT {
    uuid id PK
    uuid contract_id UK
    string provider
    string financial_account_id
    string transfer_group
    string status
  }
```

## 6. Implementation Steps
1. Create the `funding` app and the `HeldPayment` model and migration.
2. Write the event handler and the task with retries and the audit/event step.
3. Write `held.py` helpers and the closing handler.
4. Add the endpoint with permissions, OpenAPI examples and the backfill command.
5. Run `make lint`, `make test`; do the manual checks.
6. Update `architecture/fund-module.md`, `progress.md` and Section 9.

## 7. Done when
- [ ] `make lint` is clean, migrations apply and `make test` passes (no new tests are required for this feature).
- [ ] Manual check (fake provider, worker running or `events.testing.drain()`): moving a seeded contract to AWAITING_FUNDING creates one `HeldPayment` (`status=open`, `financial_account_id` and `transfer_group` set) and one `held_payments` ledger account; replaying the event creates nothing new and `held_payment.created` is emitted once.
- [ ] Manual check: `fake_payments.fail_next("create_held_payment", times=2)` then the transition: the task retries and ends with an open held payment; with `times=6` the task ends failed and `held_payment.create_failed` is logged.
- [ ] Manual check: `GET /api/v1/contracts/{id}/held-payment` as the investor and as the founder returns `balance_minor` 0 and `ready=true`; as an unrelated user returns `404 not_found`; as an admin without `contracts` or `monitoring` returns `404`.
- [ ] Manual check: after posting a test `held_payments +100_000` entry through `ledger.post`, the endpoint shows `balance_minor=100000`.
- [ ] Manual check: terminating a contract with balance 0 sets the held payment `closed`; with balance 100,000 it stays `open` and `held_payment.close_blocked` is logged.
- [ ] `manage.py backfill_held_payments` on a database with one AWAITING_FUNDING contract and no row creates it, and a second run prints `created=0`.
- [ ] `/api/v1/schema` lists the endpoint with the three example shapes; the response has no `financial_account_id`.

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/fund-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] `progress.md` updated
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report

**Files created/modified**
- `apps/core/crowdraise/funding/__init__.py`: lazy export `held`.
- `funding/apps.py`: `FundingConfig` (label `funding`).
- `funding/constants.py`: held statuses, providers, the states that need a held payment, the closing states, the admin read areas.
- `funding/models.py`, `funding/migrations/0001_held_payment.py`: `HeldPayment` with the partial unique index on `transfer_group`.
- `funding/services.py`: `ensure_held_payment`, `close_if_empty`, `backfill`, `provider_name`.
- `funding/held.py`: `for_contract`, `require`, `balance`, `transfer_group`.
- `funding/events.py`: `open_held_payment` (enqueue on AWAITING_FUNDING) and `close_held_payment` (COMPLETED/TERMINATED).
- `funding/tasks.py`: Celery task `funding.create_held_payment` with retries and the final ERROR log.
- `funding/api/{serializers,views,urls}.py`: `GET /api/v1/contracts/{id}/held-payment`.
- `funding/management/commands/backfill_held_payments.py`: the backfill command.
- `apps/core/config/settings.py` (app registered), `apps/core/config/urls.py` (routes included before the contracts routes).
- `docs/12-fund/architecture/fund-module.md`, `docs/12-fund/architecture/progress.md`.

**Public interface as built**
- `from crowdraise.funding import held`: `held.for_contract(contract) -> HeldPayment | None`, `held.require(contract) -> HeldPayment` (409 `held_payment_missing`), `held.balance(contract) -> int`, `held.transfer_group(contract) -> str`.
- `funding.services.ensure_held_payment(contract_id) -> bool` (True when this call opened it), `close_if_empty(contract_id) -> bool`, `backfill() -> int`.
- Task `funding.create_held_payment(contract_id: str)`; event `held_payment.created {contract_id, held_payment_id}`; audit `held_payment.created` and `held_payment.closed`; logs `held_payment.created` (INFO), `held_payment.close_blocked` (WARNING), `held_payment.create_failed` (ERROR).
- `GET /api/v1/contracts/{contract_id}/held-payment` → `200 {contract_id, balance_minor, currency, status, ready}`, operation `contracts_held_payment`, OpenAPI examples `ready`, `not_ready`, `closed` (200) and `not_found` (404).
- Deviations and their reasons:
  - The task also retries `ProviderUnavailable` (503, raised by the circuit breaker once repeated `ProviderError`s open it). Without it, a run with more failures than the breaker threshold would stop retrying early.
  - The handler enqueues with `transaction.on_commit`, so the task never runs before the transition commits.
  - Admins: `contracts.for_participant(..., allow_admin=False)` decides party access; admin access is checked against `contracts` or `monitoring` (CNTR's own admin areas are `contracts` and `disputes`, which would have let a `disputes`-only admin in).
  - Audit `held_payment.closed` is written when the row closes (not named in the spec; it records who changed money-adjacent state).
  - The failed task cannot be rerun through `POST /api/v1/jobs/{id}/retry`: that endpoint covers `Job` rows owned by a user, and this system task has no owner. `manage.py backfill_held_payments` is the rerun path.
  - The `contract_id` in examples is a full UUID instead of `6f1c…`.

**Commands run and results**
- `ruff format`, `ruff check crowdraise/funding config`: clean. `ruff check .`: only the pre-existing `dashboards/tests/test_push.py:25` error. `mypy crowdraise/funding config`: no issues. `mypy .` on the whole tree reports 54 errors in 6 test files under `platform/tests` and `events/tests`; the same 54 errors appear on the commit before this feature, so they are not from F03. `makemigrations --check`: no changes.
- Section 7 checks (throwaway pytest file, deleted afterwards), `9 passed`:
  - PENDING_SIGNATURES → AWAITING_FUNDING (`envelope_completed`) plus `events.testing.drain()`: one `HeldPayment` (`open`, `fa_1`, `transfer_group=contract_<id>`, provider `fake`) and one `held_payments` ledger account. Re-dispatching the same `contract.state_changed` event: still 1 row, 1 account, 1 `held_payment.created` event.
  - `fail_next("create_held_payment", times=2)`: two retries logged, then `open`. `times=6`: the row stays `creating` and ERROR `held_payment.create_failed` is logged.
  - Endpoint: investor and founder → 200 `{"balance_minor": 0, "ready": true, "status": "open"}`, no processor ids; unrelated investor → 404 `not_found`; admin with only `audit` → 404; admin with `monitoring` → 200. A DRAFT contract → `ready=false`, `status="open"`, `balance_minor=0`.
  - After `ledger.post` of `held_payments +100,000`: `balance_minor=100000`, 3 queries (contract, held row + account, one `SUM`), 64 ms in the test client.
  - `terminated_admin` with balance 0 → `closed` with `closed_at`; with balance 100,000 → stays `open` and WARNING `held_payment.close_blocked` is logged. (The first run found a bug, `FOR UPDATE cannot be applied to the nullable side of an outer join`; fixed with `select_for_update(of=("self",))`.)
  - `backfill_held_payments` on one AWAITING_FUNDING contract with no row → `created=1`; second run → `created=0`.
  - `/api/v1/schema` lists the endpoint with the `Ready`, `NotReady`, `Closed` examples; the `HeldPayment` schema has no `financial_account_id`; the operation text has no "escrow" or "custody".
- Full suite (5 batches): 1,049 tests collected: 1,033 passed, 1 skipped, 3 failed, 12 errors. The failures are environment-only and also fail without this feature: `test_p07` (needs ClamAV), `test_auth_t51` (500 ms argon2 timing), `test_plat_f20_cached_read_is_fast` (timing under load). The 12 errors are the missing AI-service and real-time venvs (10 platform pipeline/gateway tests, 2 `auth_t60`). No funding, contracts or ledger test failed.

**Notes for the next engineer**
- F04/F07 must call `held.require(contract)` before any money movement and tag every processor call with `held.transfer_group(contract)`.
- Post held-payment money to `held.for_contract(c).ledger_account` (kind `held_payments`, owner `("contract", id)`); never create a second account.
- F09 should call `funding.services.close_if_empty(contract_id)` after a refund brings the balance to 0 on an ended contract.

**Known limitations and follow-ups**
- No automatic sweeper retries a held payment stuck in `creating` after the task gave up; run `manage.py backfill_held_payments` (or schedule it in Admin monitoring later).
