# FUND-F07: Treasury moves, ACH returns and unmatched payments

Module: FUND (Ledger, Held Payments & Contract Funding)   Order: 7 of 9   Size: M
Depends on: FUND-F06   Unlocks: FUND-F08, ADMN-F09

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/fund-module.md` (FUND-A5, A6, A7, A12) and the Implementation Reports of FUND-F01 … FUND-F06, CNTR-F02 (`contracts.set_hold`), PLAT-F16 (catalogue and its pinning test) and AUTH-F10. Reuse `ledger.post`, `payments.provider()`, `alerts.notify_admins`, `contracts.set_hold`, `notify`, `events`. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All FUND tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Finish the money-in path so that what the ledger says is also true at the payment processor, and so that the bad days are handled safely: after a phase is paid, move its amount into the contract's Stripe Treasury financial account (retrying once, then asking an Admin); if the investor's bank returns an ACH payment after it looked successful, reverse everything and tell everyone; and when a payment cannot be matched to a phase, park it for Admin review without ever touching contract state (spec M8 items 2, 4 and 9, §5.2 rule 8, D-17, REL-7, module rules 1, 12, 15).

## 2. Context From Earlier Work
- FUND-F05: events `phase.paid`, `payment.return_received`, `payment.event_unapplied`, `payment.late_received`; `PaymentEvent`; the apply routine for a succeeded charge (inline in `funding/webhooks.py`).
- FUND-F03: `held.require/balance/transfer_group`; FUND-F02: `move_to_financial_account`, `move_from_financial_account`, `fail_next`.
- FUND-F04: `alerts.notify_admins(event_type, body=…, payload=…, area=…, dedupe_key=…)`, `FundingPhase`.
- CNTR-F02/F09: `contracts.set_hold(contract, source, reason, actor)`; hold sources `ai_review, admin, suspension, payout_challenge`.
- PLAT-F16: the notification catalogue is pinned by a test that lists the exact event types; adding entries means updating that expected list (allowed: the pinned rule changes, not weakened).
- If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional
1. Models in `funding/models.py`:
   - `TreasuryMove(BaseModel)`: `contract` FK, `phase` FK, `direction` (`in` | `out_reversal`), `amount_minor`, `currency`, `status` (`pending, succeeded, failed, cancelled`), `provider_ref` blank, `attempts` PositiveSmallInteger default 0, `last_error` CharField(200, blank; error code only), `journal_entry` FK `ledger.JournalEntry` null (the entry this move belongs to), `idempotency_key` unique. Unique `(phase, direction)`.
   - `MoneyRetryRequest(BaseModel)` (FUND-A5; ADMN-F14 lists and confirms it): `kind` (`refund, payout, transfer, dispute_apply`), `ref_type` CharField(40), `ref_id` UUID, `contract_id` UUID null, `error` CharField(500; codes and short reasons only, no personal data), `auto_retried` Boolean, `status` (`awaiting_confirmation, retried, cancelled`), `confirmed_by` UUID null, `confirmed_at` null, `confirm_reason` CharField(2000, blank). One open row per `(kind, ref_id)` (partial unique index on `status="awaiting_confirmation"`).
   - `UnmatchedPayment(BaseModel)`: `payment_event` OneToOne `payments.PaymentEvent`, `reason` (`unknown_reference, amount_mismatch, currency_mismatch, superseded_request, already_paid`), `amount_minor`, `currency`, `contract_id` null, `phase_id` null, `status` (`open, applied, refunded, dismissed`), `resolved_by` UUID null, `resolved_at` null, `resolution_note` CharField(500, blank, no personal data).
2. Retry service `funding/retries.py` (shared by FUND, MILE, DIST, MKT, ADMN):
   - `request_retry(kind, ref_type, ref_id, *, contract_id, error, auto_retried=True) -> MoneyRetryRequest` (idempotent while one is open; audit `money_retry.requested`; `alerts.notify_admins("transfer.failed", …)`).
   - `register_executor(kind, fn)` where `fn(request) -> bool`; `confirm(request, *, actor, reason) -> MoneyRetryRequest`: requires status `awaiting_confirmation` and `len(reason)` 10–2,000; runs the executor **once**; on success status `retried`; on failure status `retried` and a **new** request for the same ref is opened (so each confirmation is one attempt, REL-7); audit `money_retry.confirmed` with before/after. FUND registers executors for `transfer` (rerun the treasury move) and `refund` (F09 provides `funding.refunds.retry_refund`; register it there).
3. Treasury move, `funding/treasury.py`:
   - `@events.subscribe("phase.paid")` → enqueue task `funding.move_to_financial_account(phase_id)`.
   - The task creates/locks the `TreasuryMove(direction="in", amount=phase.amount_minor)` (journal entry = the phase's `payment_in` entry) and calls `payments.provider().move_to_financial_account(financial_account_id=…, amount_minor=phase.amount_minor, currency=…, transfer_group=held.transfer_group(contract), source_ref=phase.provider_ref, idempotency_key=f"move:{phase.id}")`. Only the **phase amount** moves; the fee and processing cost stay in the platform balance.
   - Success → `succeeded`, `provider_ref`, audit `funding.move_succeeded`. A `ProviderError` or a `failed` result: increment `attempts`, store the error code, and schedule **one** automatic retry after `MONEY_RETRY_DELAY_SECONDS` (env, default 300; module rule 12); the second failure sets `failed`, calls `retries.request_retry("transfer", "treasury_move", move.id, contract_id=…, error=code)` and alerts admins. The phase stays `paid` and the contract state is untouched.
   - `held.moved_minor(contract) -> int` (Σ succeeded `in` moves − Σ succeeded `out_reversal` moves), `held.unmoved_minor(contract) -> int` (Σ `pending|failed` `in` moves) and `held.releasable_minor(contract) = max(0, held.balance(contract) − held.unmoved_minor(contract))` for MILE-F05 and F09 (money not yet in the financial account cannot be released or refunded from it).
   - Command `manage.py retry_treasury_moves` enqueues every `pending` or `failed` move older than 10 minutes (safety net; also a beat entry every 30 minutes).
4. ACH returns (module rule 15): `@events.subscribe("payment.return_received")` → in one transaction lock contract then phase:
   - If the phase is not `paid` with the same `provider_ref` → mark the `PaymentEvent` result `return_ignored`; stop.
   - Post `ledger.post("return_reversal", ("funding_phase", phase.id), <the negated lines of the phase's payment_in entry>, f"return:{provider_event_id}", contract_id=…, reverses=<that entry>)`.
   - Phase → `failed`, `failure_kind="returned"`, `failure_reason` = "Your bank returned this payment after it cleared." (text for `return_code`: `R01` insufficient funds, `R02` account closed, `R03` no account, `R10` not authorized, other: "Your bank returned this payment."), `paid_at=None`; keep `provider_ref`.
   - Treasury: a `succeeded` move gets a reversing `TreasuryMove(direction="out_reversal")` executed with `move_from_financial_account(..., idempotency_key=f"unmove:{phase.id}")` under the same one-retry rule; a `pending` move becomes `cancelled`.
   - Safety: if the contract is no longer `AWAITING_FUNDING` or `PARTIALLY_FUNDED` (it already reached COOLING_OFF or later), or `held.balance(contract) < 0` after the reversal, call `contracts.set_hold(contract, source="admin", reason="ach_return_after_funding", actor=None)` and alert admins; no state transition is attempted (the state machine has no way back; an Admin decides).
   - Notify investor and founder `payment.returned` (mandatory) and admins; `audit.record(action="funding.payment_returned", …)`; emit `payment.returned {contract_id, phase_id}`.
5. Unmatched payments: `@events.subscribe("payment.event_unapplied")` creates the `UnmatchedPayment` (idempotent on `payment_event`), alerts admins with `payment.unmatched` (area `monitoring`), emits `payment.unmatched {payment_event_id, reason}`. Unmatched payments **never** change contract, phase or ledger state (rule 1).
   - `held.unmatched(status="open") -> QuerySet[UnmatchedPayment]` (newest first) for ADMN-F09/F14.
   - `funding/unmatched.py`: `apply_to_phase(item, phase, *, actor, reason)` (allowed only when `item.amount_minor/currency` equal the phase's `amount_due` and the phase is payable; reuses the F05 apply routine — if F05 inlined it, extract it into `funding/applying.py` `apply_succeeded(phase, payment_event, charge_id)` without changing behaviour and report it); marks `applied`; `dismiss(item, *, actor, reason)` (status `dismissed`; only when the event carried no money, i.e. `amount_minor` is 0 or null). A refund of an unmatched payment is added in FUND-F09 (`refund_unmatched`). Every action needs a reason of 10–2,000 characters, writes audit with before/after ids, and is idempotent.
6. PLAT catalogue additions (FUND-A6), with the pinned test updated: `payment.returned` (in_app, email, push, mandatory, "Payment returned by your bank") and `payment.unmatched` (in_app, email, not mandatory, "Unmatched payment needs review"). Add both to the PLAT-F16 catalogue constant and to its test's expected list and say so in the report.
7. Logging: INFO `funding.move {phase_id, status, attempts}`, WARNING `funding.return {phase_id, code}`; never log amounts per user, bank details or names.

### Business and validation rules
- Only the phase amount enters the financial account; fees and costs stay on the platform balance (rule 15, D-35).
- Every move carries the contract's `transfer_group` and is tied to its ledger entry (rules 13, 15).
- Failed money moves retry once automatically after 5 minutes, then wait for an Admin (rule 12, D-17).
- An ACH return after success reverses the postings exactly, fails the phase and notifies investor, founder and admins (rule 15, acceptance). Held amounts already released or refunded cannot be pulled back: the contract is put on hold for an Admin (spec M8 item 4: released money is not pulled back automatically).
- Unmatched payments are parked and listed; they never change contract state (rule 1).

### Non-functional
- A move task runs in < 1 s excluding the provider; `held.unmatched()` ≤ 2 queries.

### Out of scope
- Admin endpoints and screens (ADMN-F09, ADMN-F14). Reminders (F08). Refund execution (F09). Reconciliation (DIST-F07).

## 4. Design
- **Money-moves are separate rows**, not fields on the phase: a phase can be paid, its move can fail and be retried, and an ACH return can reverse it, all independently auditable.
- **Return handling never changes contract status**: CNTR's table has no backwards edge; a hold plus Admin decision keeps the state machine honest.
- **`MoneyRetryRequest` created here** because FUND is the first module that needs it (FUND-A5); ADMN-F14 adds the monitoring endpoint and calls `retries.confirm`.

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant E as phase.paid event
  participant T as move task
  participant P as provider
  participant R as retries
  participant A as Admin
  E->>T: phase_id
  T->>P: move_to_financial_account (key move:phase)
  alt success
    P-->>T: succeeded
  else failure
    T->>T: one retry after 5 min
    T->>R: second failure → MoneyRetryRequest
    R->>A: transfer.failed alert
    A->>R: confirm (one attempt)
  end
```

```mermaid
flowchart TD
  RET[payment.return_received] --> OK{phase paid with same charge?}
  OK -- no --> IGN[return_ignored]
  OK -- yes --> REV[post return_reversal, phase failed returned]
  REV --> MV[reverse treasury move]
  REV --> ST{contract past funding or balance below 0?}
  ST -- yes --> HOLD[contract hold, Admin decides]
  REV --> NTF[notify investor, founder, admins]
```

## 6. Implementation Steps
1. Add the three models, migrations and the retry service.
2. Implement the move task, retry timing, `held.moved_minor/unmoved_minor/releasable_minor` and the beat safety net.
3. Implement the ACH return handler with ledger reversal, move reversal, hold and notifications.
4. Implement the unmatched handler, `held.unmatched`, `apply_to_phase`, `dismiss` (extracting the F05 apply routine if needed).
5. Add the two catalogue entries and update the PLAT-F16 expected list.
6. Run `make lint`, `make test`; do the manual checks; update `architecture/fund-module.md`, `progress.md` and Section 9.

## 7. Done when
- [ ] `make lint` is clean, migrations apply and `make test` passes (the PLAT-F16 catalogue test updated for the two new types).
- [ ] Manual check: after `simulate_success`, one `TreasuryMove(in)` is `succeeded` and the fake financial account balance equals the phase amount (not the fee); `held.releasable_minor == held.balance`.
- [ ] Manual check: `fail_next("move_to_financial_account", times=1)` → first attempt fails, second succeeds after the retry delay (`MONEY_RETRY_DELAY_SECONDS=1`); `times=2` → move `failed`, one open `MoneyRetryRequest(kind=transfer)`, an admin notification; `retries.confirm` runs one attempt and the move becomes `succeeded`.
- [ ] Manual check: `simulate_ach_return` after success → a `return_reversal` entry whose lines negate the `payment_in` entry (held balance back to 0), phase `failed` with `failure_kind=returned`, fake financial account debited, `payment.returned` to investor, founder and admins; a contract already in COOLING_OFF is put on hold.
- [ ] Manual check: a succeeded event with a wrong amount creates one `UnmatchedPayment(open)`, one admin `payment.unmatched` notification, no ledger entry and no state change; `held.unmatched()` lists it; `apply_to_phase` with a non-matching amount raises `422 cannot_apply`.
- [ ] Manual check: replaying `payment.return_received` or `payment.event_unapplied` creates no second reversal or second unmatched row.
- [ ] `manage.py retry_treasury_moves` reports `enqueued=<n>`; the PLAT-F16 catalogue test passes with `payment.returned` and `payment.unmatched`.

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/fund-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] `progress.md` updated
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report

**Files created/modified**
- `apps/core/crowdraise/funding/models.py`, `funding/constants.py`, `funding/migrations/0005_treasury_retries_unmatched.py`: `TreasuryMove`, `MoneyRetryRequest`, `UnmatchedPayment` and their constants.
- `funding/retries.py`: the shared retry service (FUND-A5).
- `funding/treasury.py`: moves into and out of the contract's financial account, the one automatic retry, the safety net.
- `funding/returns.py`: the ACH return handler.
- `funding/unmatched.py`: parking, `apply_to_phase`, `dismiss`.
- `funding/applying.py`: the F05 apply routine, moved out of `funding/webhooks.py` (see deviations).
- `funding/webhooks.py`: calls `applying.apply_succeeded`; adds `charge_id` to `payment.event_unapplied` and `charge_id`, `return_code` to `payment.return_received`.
- `funding/held.py`: `moved_minor`, `unmoved_minor`, `releasable_minor`, `unmatched`.
- `funding/events.py`: handlers for `phase.paid`, `payment.return_received`, `payment.event_unapplied`. `funding/tasks.py`: `funding.move_to_financial_account`, `funding.execute_treasury_move`, `funding.retry_treasury_moves`. `funding/apps.py`: registers the `transfer` executor. `funding/management/commands/retry_treasury_moves.py`.
- `config/celery.py`: beat entry `funding-retry-treasury-moves` (1,800 s). `config/settings.py`, `infra/.env.example`: `MONEY_RETRY_DELAY_SECONDS` (300).
- `crowdraise/notifications/catalog.py`: `payment.returned`, `payment.unmatched`; `notifications/tests/test_notifications.py`: both added to `EXPECTED_TYPES`, `payment.returned` to `MANDATORY` (pinned list updated, PLAT-F16).
- `crowdraise/events/tests/test_events.py`: `funding.retry_treasury_moves` added to the pinned beat schedule.
- `docs/12-fund/architecture/fund-module.md`, `docs/12-fund/architecture/progress.md`, `docs/10-cntr/architecture/cntr-module.md`.

**Public interface as built**
- `retries.request_retry(kind, ref_type, ref_id, *, contract_id, error, auto_retried=True)`, `retries.register_executor(kind, fn)`, `retries.confirm(request, *, actor, reason)` (400 `validation_error` for a reason outside 10–2,000; 409 `retry_not_open`; 409 `retry_not_supported` without an executor), `retries.cancel_open(kind, ref_id)`, `retries.open_request(kind, ref_id)`, `retries.open_ids(kind)`.
- `treasury.ensure_in_move(phase_id)`, `treasury.execute(move_id, *, automatic=True) -> bool`, `treasury.payment_in_entry(phase)`, `treasury.retry_stuck() -> int`, `treasury.retry_executor(request)`.
- `held.moved_minor(contract)`, `held.unmoved_minor(contract)`, `held.releasable_minor(contract)`, `held.unmatched(status="open")` (newest first, one query).
- `returns.handle_return(payload) -> "return_applied" | "return_ignored"`.
- `unmatched.park(payload)`, `unmatched.apply_to_phase(item, phase, *, actor, reason)` (422 `cannot_apply`, 409 `unmatched_not_open`), `unmatched.dismiss(item, *, actor, reason)` (422 `cannot_dismiss`), `applying.apply_succeeded(phase, payment_event, charge_id)`.
- Events `payment.returned {contract_id, phase_id}`, `payment.unmatched {payment_event_id, reason}`. `manage.py retry_treasury_moves` → `enqueued=<n>`.
- Deviations and their reasons:
  - **Uniqueness of moves:** `(journal_entry, direction)` instead of `(phase, direction)`, and `journal_entry` is required. After an ACH return the investor can pay the same phase again, and that payment must also move; one move per payment and one reversal per return keep the same guarantee. Keys: first move `move:<phase>` / `unmove:<phase>` as specified, later ones `move:<phase>:<n>`.
  - **`phase.paid` deduplication** changed from `phase.paid:<phase>` to `phase.paid:<phase>:<provider_event_id>` for the same reason; without it a phase paid again after a return never moved its money (found by the Section 7 checks).
  - **Idempotency keys on retry:** a transport error keeps the key (the outcome is unknown, so a retry cannot move twice); a definite `failed` answer switches to `<key>#r<attempt>`, because the processor would otherwise replay the stored failure forever.
  - **Hold source:** the spec says `set_hold(source="admin", actor=None)`, which CNTR refuses (`admin` needs an admin actor). The `funding` source with `Actor.system("funding")` is used, as decided for F04; reason `ach_return_after_funding`. A terminal contract cannot be held: the refusal is logged and the admin alert still goes out.
  - **Safety net:** it re-enqueues `pending` moves untouched for 10 minutes, but a `failed` move only when it has no open retry request, and then only re-opens the request. Re-running failed moves automatically every 30 minutes would break "retry once, then wait for an Admin" (module rule 12).
  - **Extra data on events:** `payment.return_received` carries `charge_id` and `return_code`, and `payment.event_unapplied` carries `charge_id` (codes and ids only). `PaymentEvent` stores neither, and the handlers need them. `UnmatchedPayment` gains a `charge_id` field so an applied payment can be matched to a later ACH return.
  - **Extraction:** the F05 apply routine was inline; it moved to `funding/applying.py` unchanged (same ledger key, notifications, events and transition actor `webhook:payments`).
  - Return texts: R01 "…insufficient funds.", R02 "…the account is closed.", R03 "…no account was found.", R10 "…the debit was not authorized.", each after "Your bank returned this payment after it cleared:"; other codes "Your bank returned this payment."
  - `retries.confirm` also opens the follow-up request when the attempt fails (`auto_retried=False`), and `MoneyRetryRequest` requests of a move cancelled by a return are closed as `cancelled`.

**Commands run and results**
- `makemigrations funding` created `0005_treasury_retries_unmatched`; `makemigrations --check`: `No changes detected`. `ruff format` / `ruff check` on funding, notifications, events and config: `All checks passed!`. `mypy crowdraise/funding crowdraise/notifications crowdraise/payments config`: `Success: no issues found in 75 source files`.
- Section 7 checks (throwaway pytest file, deleted afterwards), `5 passed`:
  - After `simulate_success`: one `TreasuryMove(in)` `succeeded`, 1 attempt, key `move:<phase>`, tied to the `payment_in` entry; fake financial account 10,000,000 (the phase amount; the payment was 10,100,500 with fee and cost); `held.releasable_minor == held.balance == 10,000,000`.
  - `fail_next(times=1)`, `MONEY_RETRY_DELAY_SECONDS=1`: `succeeded` after 2 attempts. `times=2`: move `failed`, one open `MoneyRetryRequest(transfer, provider_error)`, one admin `transfer.failed`, phase still `paid`, `releasable_minor` 0; a 5-character reason → `validation_error`; `confirm` → request `retried`, move `succeeded`, account 10,000,000; confirming again → `retry_not_open`. `times=3`: the confirmed attempt fails → rows `[retried (auto), awaiting_confirmation (not auto)]`.
  - `simulate_ach_return(R02)` after a lump sum (contract `COOLING_OFF`): `return_reversal` lines equal the negated `payment_in` lines and `reverses` it; held balance 0; phase `failed`/`returned`, `paid_at` cleared; moves `[in succeeded, out_reversal succeeded]`, account 0; `payment.returned` to investor 1, founder 1, admin 1; contract on hold (admin `contract.held` 1), status unchanged; event `return_applied`. Replaying the handler: still 1 reversal. Phased contract, phase 1 returned in `PARTIALLY_FUNDED`: no hold, phase `failed`; paying again → phase `paid`, second `in` move `move:<phase>:2`, account and held balance 3,000,000.
  - Wrong amount (−1): `mismatch`, one `UnmatchedPayment(open, amount_mismatch)`, one admin `payment.unmatched`, no ledger entry, phase `instructions_sent`, contract `AWAITING_FUNDING`; `held.unmatched()` lists it in 1 query; `apply_to_phase` → 422 `cannot_apply`; `dismiss` → 422 `cannot_dismiss`; replaying `park` → still 1 row. Right amount on an old request id → `superseded_request`; `apply_to_phase` → item `applied`, phase `paid`, contract `COOLING_OFF`, account 10,000,000, event `applied_by_admin`; applying again returns it unchanged. A zero-amount event → dismissed.
  - `retry_treasury_moves` with a move stuck `pending` 30 minutes → `enqueued=1`, move `succeeded`, account still 10,000,000 (same key, nothing moved twice); then `enqueued=0`.
- Full suite (5 batches): 1,049 tests collected, 1,032 passed, 1 skipped, 4 failed, 12 errors. `test_p07` (needs ClamAV) and `test_auth_t51` (500 ms argon2 timing) failed, and the 12 errors are the known setup errors (missing AI-service and real-time venvs). The other two (`test_onbd_t68_concurrent_duplicate_webhooks`, `test_pitch_t54_gaps_are_not_invented`) failed only under the long batch run; rerun on their own three times: `2 passed` each time. The updated catalogue and beat tests pass.

**Notes for the next engineer**
- MILE-F05 and F09 must release or refund at most `held.releasable_minor(contract)`: money whose move is pending or failed is not in the financial account yet.
- F09 registers `retries.register_executor("refund", refunds.retry_refund)` and adds `refund_unmatched` (status `refunded`).
- ADMN-F09/F14 call `held.unmatched()`, `unmatched.apply_to_phase/dismiss` and `retries.confirm` with the Admin user as `actor`; the reason is checked here (10–2,000).
- Lock order: payment event, then contract, then phase, then held payment and moves. Processor calls are never made under a lock.

**Known limitations and follow-ups**
- The safety net cannot tell a lost worker from a slow processor; it relies on the idempotency key (same key after a transport error), which the Stripe adapter must honour.
- A return after part of the phase was released or refunded leaves the held balance negative and the reversal move may fail for lack of funds; both raise the contract hold and an Admin alert, and the failed reversal waits in `MoneyRetryRequest`.
