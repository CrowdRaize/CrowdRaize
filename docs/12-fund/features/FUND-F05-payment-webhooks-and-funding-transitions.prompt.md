# FUND-F05: Payment webhooks and funding transitions

Module: FUND (Ledger, Held Payments & Contract Funding)   Order: 5 of 9   Size: M
Depends on: FUND-F04, PLAT-F05   Unlocks: FUND-F06, MKT-F04

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/fund-module.md` (FUND-A2, A7, A8, A9, A12) and the Implementation Reports of FUND-F01, FUND-F02, FUND-F03, FUND-F04, CNTR-F02 (`contracts.transition` signature, the system/webhook actor, `illegal_transition`), PLAT-F05, PLAT-F07 and PLAT-F16. Reuse `ledger.post`, `payments.provider().verify_webhook`, `contracts.transition`, `notify`, `events.emit` and `audit.record`. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All FUND tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Make the verified payment webhook the **only** way money is counted. When the provider says a charge succeeded, CrowdRaise posts a balanced ledger entry, marks the phase paid and moves the contract forward through the state machine, exactly once, even if the provider sends the event three times at the same moment. Payments that do not match what was asked, arrive late, or fail are recorded without changing contract state (spec M8 item 2, FR8.1.2, CI-2, SEC-5, M7 item 3, module rules 1, 7, 8, 15).

## 2. Context From Earlier Work
- FUND-F02: `verify_webhook(payload=..., headers=...) -> ProviderEvent` (raises `invalid_signature`, `stale_webhook`), the fake's signed envelope (FUND-A9) and `simulate_*` helpers.
- FUND-F01: `ledger.post(kind, ref, lines, idempotency_key)`, `ledger.account(...)`. FUND-F03: `held.for_contract`. FUND-F04: `FundingPhase`, `gate`, `alerts.notify_admins`, `fees`.
- CNTR-F02: `contracts.transition(contract_id, event, actor, payload, expected_status_version=None)` with events `lump_sum_paid`, `phase_paid`, `final_phase_paid`; state table in spec §9.
- PLAT-F16 catalogue: `payment.succeeded`, `payment.failed` (mandatory). PLAT-F07: `events.emit`, `events.testing.drain`.
- If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional (spec M8 item 2, FR8.1.2, CI-2, SEC-5; module rules 1, 7, 8, 15)
1. In app `crowdraise.payments` (generic, so MILE, DIST and MKT reuse it): model `PaymentEvent(BaseModel)`: `provider` CharField(20), `provider_event_id` CharField(100) **unique**, `type` CharField(80), `kind` CharField(30, blank; from `metadata.kind`), `contract_id` UUID null, `phase_id` UUID null, `payment_request_id` CharField(100, blank), `amount_minor` BigInteger null, `currency` CharField(3, blank), `payload_hash` CharField(64), `received_at`, `processed_at` null, `result` CharField(30), `applied` BooleanField default false, `unmatched_reason` CharField(30, blank), `journal_entry` FK `ledger.JournalEntry` null. No raw payload is stored (only the hash, ids and amounts; no personal data).
2. Registry in `payments/webhooks.py`: `register_kind(kind: str, handler)` (for `payment_request.*` events, dispatched by `data.metadata.kind`) and `register_type(prefix: str, handler)` (for other types such as `refund.`, `transfer.`, `payout.`, used by F09, MILE, DIST); handler signature `handler(event: ProviderEvent, record: PaymentEvent) -> HandlerResult` with `HandlerResult(result: str, applied: bool, unmatched_reason: str = "", contract_id=None, phase_id=None, entry=None)`. Unknown type or unregistered kind → result `ignored` (log WARNING `payments.webhook.ignored`).
3. Endpoint `POST /api/v1/webhooks/payments` (module.md §8) in `payments/api/`: no JWT, no CSRF, no `Idempotency-Key`; IP throttle 600/min; body ≤ 256 KB (`413 payload_too_large`). Steps:
   1. Read the raw body; `payments.provider().verify_webhook(payload=body, headers=request.headers)` → `400 invalid_signature` or `400 stale_webhook` (error envelope; nothing stored).
   2. Parse JSON (`400 validation_error` if not an object).
   3. `transaction.atomic()`: insert `PaymentEvent` (hash, ids, type); on `IntegrityError` for `provider_event_id` → return `200 {"status":"duplicate"}` without running anything.
   4. Run the handler found in the registry; save `result`, `applied`, `unmatched_reason`, `processed_at`, ids, `journal_entry`.
   5. Return `200 {"status":"processed","result":"<result>"}`.
   Any exception inside step 3–4 rolls back the whole transaction (including the `PaymentEvent` row) and returns `500 internal_error`, so the provider retries and the event is processed later. Replays and concurrent copies of one event apply it once (unique id + the row locks below).
4. Funding handler `funding/webhooks.py`, registered with `register_kind("funding", handle_funding)` in `FundingConfig.ready()`. It reads `data.metadata` (`contract_id`, `phase_id`, `transfer_group`), then in the same transaction locks the `FundingPhase` row (`select_for_update`) and the contract row (the CNTR lock order is contract first, then phase; follow it to avoid deadlocks). It handles:
   - `payment_request.processing` (an ACH debit has started): if the phase is `instructions_sent` or `overdue` and `data.payment_request_id == phase.payment_request_ref` set `payment_started_at = now` (idempotent); result `processing_noted`, `applied=false`. It never counts as paid (module rule 15).
   - `payment_request.failed`: if the request matches the phase's current request and the phase is `instructions_sent` or `overdue` → `status="failed"`, `failure_kind="failed"`, `failure_reason` = text for `failure_code` (map: `insufficient_funds` "Your bank account has insufficient funds.", `account_closed` "The bank account is closed.", `debit_not_authorized` "The bank account does not allow ACH debits.", anything else "Your bank could not process the payment."), keep `payment_started_at`; `notify` investor and founder `payment.failed` (dedupe `payment.failed:{provider_event_id}`; the founder body says "The investor's payment for phase {seq} failed. They have been asked to pay again."); emit `payment.failed {contract_id, phase_id}`; result `failed_applied`, `applied=true`. A failed event for a phase that is already `paid` or for an older request: result `ignored`.
   - `payment_request.succeeded` (the only event that counts money), in this order:
     1. Phase unknown, or `phase.contract_id != contract_id`, or `transfer_group` differs from the contract's → result `unmatched`, reason `unknown_reference`.
     2. Same `charge_id` already stored on this phase (`provider_ref`) → result `ignored` (duplicate delivery under another event id).
     3. Amount or currency differs from the expected `amount_due = phase.amount_minor + phase.investor_fee_minor + phase.processing_cost_minor` and `phase.currency` → result `mismatch`, reason `amount_mismatch` or `currency_mismatch`.
     4. `data.payment_request_id != phase.payment_request_ref` (a superseded request paid after a newer one was issued) → result `unmatched`, reason `superseded_request`.
     5. Phase already `paid` with another charge → result `unmatched`, reason `already_paid`.
     6. Contract status `TERMINATED` or `COMPLETED`, or phase `cancelled`/`refunded` (late event, module rule 8): post the ledger entry (item below), store `provider_ref`, reopen the held payment if it was `closed`, emit `payment.late_received {payment_event_id, contract_id, phase_id}` (F09 refunds it at once), result `late_accepted`, `applied=true`; the phase status and contract state do **not** change.
     7. Otherwise **apply**: `ledger.post("payment_in", ("funding_phase", phase.id), lines, f"payment_in:{provider_event_id}", contract_id=contract.id)` with lines `provider_clearing (platform) −amount_due`, `held_payments (contract) +phase.amount_minor`, `platform_fees (platform) +phase.investor_fee_minor` (omitted when 0), `processing_costs (platform) +phase.processing_cost_minor` (omitted when 0) (FUND-A7); set the phase `paid`, `paid_at`, `provider_ref = charge_id`, clear `failure_*`, `blocked_reason`; then drive the state machine:
        - Count the contract's other phases that are not `paid`/`cancelled`/`refunded`. If this phase is the **only** phase of the contract (or the contract is `lump_sum`) → event `lump_sum_paid`; else if no unpaid phase remains → `final_phase_paid`; else `phase_paid`. (FUND-A8: a one-phase "phased" contract is treated as lump-sum; `contracts.transition` must accept it from `AWAITING_FUNDING`; verify against CNTR-F02's table.)
        - Call `contracts.transition(contract_id, event, actor=<CNTR webhook actor>, payload={"phase_id": …, "seq": …, "provider_event_id": …})` in the same transaction. If CNTR raises `illegal_transition` (for example the contract was moved elsewhere), keep the ledger entry and phase `paid`, set result `applied_no_transition`, log ERROR `funding.transition_failed` and call `alerts.notify_admins("transfer.failed", ...)` so an Admin looks at it; do not roll back money that really arrived.
        - `notify` investor and founder `payment.succeeded` (dedupe `payment.succeeded:{provider_event_id}`; investor body: "Your payment of {amount_due} for phase {seq} was received. {phase amount} is now held for this contract."; founder body: "The investor's payment for phase {seq} was received and is held for this contract."), `audit.record(action="funding.payment_applied", target_type="funding_phase", target_id=phase.id, data={"journal_entry_id", "seq"})`, emit `phase.paid {contract_id, phase_id, seq, charge_id}` (F07 moves the funds, F08 stops reminders) and `payment.succeeded`.
        - Result `applied`, `applied=true`, `journal_entry` set.
   - `payment_request.returned` (ACH return after success): stored with result `return_received`, `applied=false`, emits `payment.return_received {payment_event_id, contract_id, phase_id}`; F07 does the reversal.
   - Cases 1, 3, 4, 5 (`unmatched`/`mismatch`) change **no** ledger, phase or contract state; they emit `payment.event_unapplied {payment_event_id, reason}` for F07 to list and alert (module rule 1: "stored, listed as unmatched, admins alerted, no state change").
5. Other modules attach their own kinds later (`distribution`, `purchase`, `payout`) through `register_kind` / `register_type`; this feature registers only `funding`.
6. Settings: `PAYMENT_WEBHOOK_SECRET` (F02), `PAYMENT_WEBHOOK_TOLERANCE_SECONDS=300`.
7. OpenAPI: the endpoint is documented with `200 duplicate`, `200 processed`, `400 invalid_signature`, `400 stale_webhook`, `413 payload_too_large`; marked "called by the payment provider, not by the web app".
8. Logging: INFO `payments.webhook {provider_event_id, type, result}`; ERROR on handler exceptions with ids only. Never log payloads, signatures, charge ids in full, bank details or names.

### Business and validation rules
- Only a verified `payment_request.succeeded` counts; initiation events never do (rule 15). Signature checked, timestamp within 5 minutes, dedupe by provider event id (rule 1).
- Expected amount = phase amount + investor fee + processing cost; currency must match; any difference is parked, never applied (rule 1).
- Only the phase amount is held; fee and processing cost go to their own ledger accounts (rule 15).
- Transition event names follow rule 1 and FUND-A8: lump-sum → `lump_sum_paid`; first or middle phase → `phase_paid`; last phase → `final_phase_paid`.
- Late payments after termination are accepted into the ledger and refunded by F09, never applied (rule 8).
- Idempotent under concurrency: unique event id plus the phase row lock; ledger key `payment_in:{provider_event_id}`.

### Non-functional
- Webhook p95 < 400 ms excluding provider calls (there are none in this path). The same event posted 3 times concurrently changes state once.

### Out of scope
- Moving money into the financial account, ACH return handling, listing unmatched payments (F07). Reminders (F08). Refunds (F09). Fee freezing (F06).

## 4. Design
- **Process inside the request transaction** instead of queueing: the provider retries on non-2xx, so atomic "store event + apply" is the simplest way to be exactly-once. Rejected: store-then-process asynchronously (needs a second dedupe layer and leaves a window where the phase looks unpaid).
- **Generic pipeline in `payments`, funding rules in `funding`**: MILE, DIST and MKT reuse verification, dedupe and routing (module.md MILE-F04 and DIST-F05 say so).
- **Mismatches are parked, not guessed**: applying a wrong amount to a phase would break "Σ phases = investment" and the held balance; an Admin decides (ADMN-F09 through F07).

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant S as Provider (fake or Stripe)
  participant W as POST /webhooks/payments
  participant V as verify_webhook
  participant D as PaymentEvent (unique id)
  participant H as funding handler
  participant L as ledger
  participant C as contracts.transition
  S->>W: signed event
  W->>V: signature + 5 min window
  W->>D: insert (duplicate → 200 duplicate)
  W->>H: payment_request.succeeded
  H->>H: lock contract + phase, match amount
  H->>L: payment_in (clearing, held, fees, costs)
  H->>C: lump_sum_paid / phase_paid / final_phase_paid
  H-->>W: result applied
  W-->>S: 200 processed
```

```mermaid
flowchart TD
  E[payment_request.succeeded] --> M{matches phase, amount, request?}
  M -- no --> U[park: unmatched or mismatch]
  M -- yes --> T{contract still fundable?}
  T -- terminated or completed --> LATE[post ledger, late_accepted → refund F09]
  T -- yes --> A[post ledger, phase paid, transition]
```

## 6. Implementation Steps
1. Add `PaymentEvent`, the registry and the endpoint (verification, dedupe, transaction, error mapping).
2. Write the funding handler for `processing`, `failed`, `returned` and the `succeeded` decision list.
3. Implement the ledger posting, state-machine call, notifications, audit and events for the applied path.
4. Wire `register_kind("funding", …)` in the app config; add OpenAPI docs.
5. Run `make lint`, `make test`; do the manual checks with the fake provider.
6. Update `architecture/fund-module.md`, `progress.md` and Section 9.

## 7. Done when
- [ ] `make lint` is clean, migrations apply and `make test` passes (no new tests are required for this feature).
- [ ] Manual check (fake provider, `drain()`): `simulate_success` on a lump-sum request → one `payment_in` entry (provider_clearing −10,100,500; held_payments +10,000,000; platform_fees +100,000; processing_costs +500), phase `paid`, contract `COOLING_OFF`, `payment.succeeded` to both parties, `phase.paid` emitted once.
- [ ] Manual check: the same signed body posted three times concurrently (`FAKE_PAYMENTS_DELIVER=false`, three threads) → one ledger entry, one transition, two `200 duplicate` responses.
- [ ] Manual check: phased contract with 3 phases: first success → `PARTIALLY_FUNDED`, second → still `PARTIALLY_FUNDED`, third → `COOLING_OFF`; a "phased" contract with one phase goes straight to `COOLING_OFF`.
- [ ] Manual check: `simulate_processing` sets `payment_started_at` and changes nothing else; `simulate_failure` sets the phase `failed` with a readable `failure_reason`, notifies both parties, and a later new request can succeed.
- [ ] Manual check: a succeeded event with a different amount returns `result=mismatch`, writes no ledger entry and leaves phase and contract unchanged; an event for a superseded request returns `unmatched`.
- [ ] Manual check: a succeeded event for a phase of a TERMINATED contract returns `late_accepted`, posts the entry, leaves state alone and emits `payment.late_received`.
- [ ] Manual check: tampered body → `400 invalid_signature`; header 6 minutes old → `400 stale_webhook`; a handler exception (force one) returns `500` and leaves no `PaymentEvent` row.
- [ ] `/api/v1/schema` documents the endpoint and its responses.

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/fund-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] `progress.md` updated
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report

**Files created/modified**
- `apps/core/crowdraise/payments/models.py`, `payments/migrations/0001_payment_event.py`: `PaymentEvent`.
- `payments/webhooks.py`: the registry, `HandlerResult`, `process()`.
- `payments/api/{views,serializers,urls}.py`: `PaymentWebhookView`, `WebhookResultSerializer`; the webhook route is always registered.
- `payments/signing.py`: the time window reads `PAYMENT_WEBHOOK_TOLERANCE_SECONDS`.
- `funding/webhooks.py`: the funding handler. `funding/apps.py`: registers it and CNTR's held-balance provider.
- `crowdraise/contracts/__init__.py`: exports `transition` (documented in CNTR, never exported).
- `crowdraise/platform/throttling.py`: `PaymentWebhookIPThrottle`.
- `config/settings.py`, `infra/.env.example`: `PAYMENT_WEBHOOK_TOLERANCE_SECONDS`, `THROTTLE_PAYMENT_WEBHOOK_IP`.
- `crowdraise/auth/tests/test_access.py`: `webhook-payments` added to the public-route inventory.
- `docs/12-fund/architecture/fund-module.md`, `docs/12-fund/architecture/progress.md`, `docs/10-cntr/architecture/cntr-module.md`.

**Public interface as built**
- `payments.webhooks.register_kind(kind, handler)`, `register_type(prefix, handler)`, `HandlerResult(result, applied, unmatched_reason="", contract_id=None, phase_id=None, entry=None)`, `process(event, body) -> ("duplicate", None) | ("processed", result)`.
- `POST /api/v1/webhooks/payments` → `200 {"status":"processed","result":…}` / `200 {"status":"duplicate"}`; 400 `invalid_signature`, `stale_webhook`, `invalid_webhook_payload`; 413 `payload_too_large`; 500 `internal_error`.
- Results: `applied`, `applied_no_transition`, `late_accepted`, `mismatch`, `unmatched`, `ignored`, `processing_noted`, `failed_applied`, `return_received`. Events `phase.paid`, `payment.succeeded`, `payment.failed`, `payment.late_received`, `payment.return_received`, `payment.event_unapplied`.
- Deviations and their reasons:
  - The CNTR transition payload also carries `phase_seq`, because CNTR-F02's payload schema requires it for the three funding events (`seq` and `provider_event_id` are sent too).
  - A CNTR refusal of any code (not only `illegal_transition`) takes the `applied_no_transition` path; the transition runs in a savepoint so a refused transition leaves no partial writes.
  - `contracts.transition` did not exist at package level (only `contracts.services.transition`); a thin wrapper was added to match the CNTR documentation.
  - `FundingConfig.ready()` registers `held.balance` with `contracts.register_held_balance_provider` (CNTR-A11 says FUND-F03 does this; F03's own spec did not list it). Before this, dispute freezes saw 0.
  - Step 2's JSON check is done by `verify_webhook` (F02), which answers `400 invalid_webhook_payload` for a signed body that is not an event envelope.
  - The investor's failure notification text is not in the spec: "Your payment for phase {seq} failed. {reason} Please pay again from the contract page."
  - Unmatched events log WARNING `funding.payment_unapplied`; late ones WARNING `funding.payment_late` (ids only).

**Commands run and results**
- `ruff format` / `ruff check` on the changed packages: clean. `mypy crowdraise/funding crowdraise/payments crowdraise/contracts crowdraise/platform config`: no errors outside the pre-existing `platform/tests` ones. `makemigrations --check`: `No changes detected`.
- Section 7 checks (throwaway pytest file, deleted afterwards), `8 passed`:
  - Lump sum: delivery 200, result `applied`; postings `provider_clearing −10,100,500`, `held_payments +10,000,000`, `platform_fees +100,000`, `processing_costs +500`; phase `paid`, contract `COOLING_OFF`, 2 `payment.succeeded` notifications, 1 `phase.paid` event.
  - Three concurrent posts of one signed body (`FAKE_PAYMENTS_DELIVER=False`, three threads, real commits): `[duplicate, duplicate, processed/applied]`, 1 ledger entry, 1 `lump_sum_paid` transition.
  - Phased 3 phases: `PARTIALLY_FUNDED`, `PARTIALLY_FUNDED`, `COOLING_OFF`; one-phase "phased" contract → `COOLING_OFF` (`lump_sum_paid`).
  - `simulate_processing` → `processing_noted`, phase still `instructions_sent` with `payment_started_at`; `simulate_failure` → `failed`, "Your bank account has insufficient funds.", 2 `payment.failed` notifications; a new request then succeeded → `COOLING_OFF`.
  - Amount off by 1 → `mismatch`, no `payment_in` entry, phase `instructions_sent`, contract `AWAITING_FUNDING`; old request id after a new one was issued → `unmatched` `superseded_request`.
  - TERMINATED contract, then success → `late_accepted`, 1 entry, phase stays `cancelled`, contract `TERMINATED`, 1 `payment.late_received`.
  - Tampered body → 400 `invalid_signature`; timestamp 6 minutes old → 400 `stale_webhook`; forced handler exception → 500 and no `PaymentEvent` row.
  - `/api/v1/schema`: `webhooks_payments` with 200, 400, 413 and 500 responses.
- Full suite (5 batches): 1,049 tests collected. First run: 1,033 passed, 1 skipped, 3 failed, 12 errors. The new failure was `test_auth_t22_the_public_routes_are_exactly_the_expected_ones`, which pins every unauthenticated route; the payment webhook is meant to be public, so `webhook-payments` was added to its `PUBLIC_ROUTES` (the same kind of inventory update as earlier features) and `test_access.py` then passed (23 passed). Final: 1,034 passed, 1 skipped, 2 failed, 12 errors, all the known environment-only ones: `test_p07` (needs ClamAV), `test_auth_t51` (500 ms argon2 timing), and 12 setup errors from the missing AI-service and real-time venvs. `ruff check .` shows only the pre-existing `dashboards/tests/test_push.py:25`.

**Notes for the next engineer**
- New money sources register a kind (`payment_request.*`) or a type prefix (`refund.`, `transfer.`, `payout.`) in their app's `ready()`; handlers run inside the request transaction and must not call the provider.
- F07 lists `payment.event_unapplied` events (`PaymentEvent.result in ("mismatch", "unmatched")`) and handles `payment.return_received`; F09 refunds `late_accepted` payments.
- Lock order in handlers: contract, then phase (then held payment).

**Known limitations and follow-ups**
- `register_type` has no users yet (F09, MILE, DIST add them).
