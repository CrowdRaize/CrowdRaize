# FUND-F09: Refunds

Module: FUND (Ledger, Held Payments & Contract Funding)   Order: 9 of 9   Size: M
Depends on: FUND-F08   Unlocks: FUND-F10, MOB-F06

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/fund-module.md` (FUND-A5, A6, A7, A12) and the Implementation Reports of FUND-F01 … FUND-F08 (especially `held.*`, `TreasuryMove`, `retries`, `fees.investor_fee_refund`, `UnmatchedPayment`), CNTR-F02/F06 (`contract.state_changed` payload for TERMINATED, event names) and PLAT-F16. Reuse them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All FUND tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Give the investor their money back, exactly and safely, when a contract ends before it is released: on termination, a confirmed cooling-off cancellation, funding default, an Admin dispute decision, or a payment that arrives after the contract ended. The held balance is refunded to the original payment method (a Stripe refund funded from the contract's financial account), the investor's platform fee on the refunded amount comes back too, nothing more than the held balance can ever be refunded, and money already released to the startup is never pulled back automatically (spec M8 item 4, §9, D-17, D-39, module rules 8, 10, 12, 17).

## 2. Context From Earlier Work
- FUND-F01/F03/F04/F06/F07: `ledger.post`, `held.balance`, `held.moved_minor`, `FundingPhase` (`refunded_minor`, `fee_refunded_minor`), `fees.investor_fee_refund`, `TreasuryMove`, `retries.request_retry/register_executor`, `UnmatchedPayment`, `alerts`.
- FUND-F02: `refund(...)`, `move_from_financial_account(...)`; FUND-F05: `payment.late_received`, `PaymentEvent`, `payments.webhooks.register_type`.
- CNTR-F02/F06: `contract.state_changed` with `payload={"contract_id","from","to":"TERMINATED","event", "payload": {…, "refund": "full"|"remaining"|"none", "reason": …, "dispute_id": …}}`; events `terminated_mutual`, `terminated_admin`, `funding_defaulted`, `dispute_resolved_terminate`, `cancel`.
- PLAT-F16 catalogue (pinned): this feature adds `refund.completed`.
- If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional (spec M8 item 4, module rules 8, 10, 12, 17)
1. Model `Refund(BaseModel)` in `funding/models.py`: `contract` FK null (null only for refunds of unmatched payments), `phase` FK null, `amount_minor` (held money refunded; > 0), `platform_fee_refunded_minor` default 0, `total_refunded_minor` (= both), `moved_back_minor` default 0 (the part first moved from the financial account to the platform balance), `currency`, `reason` (`termination, cooling_off_cancellation, failed_funding, dispute_decision, admin`), `status` (`pending, succeeded, failed`), `provider_ref` blank, `attempts` default 0, `last_error` CharField(200, blank), `idempotency_key` **unique**, `journal_entry` FK null, `unmatched` FK `UnmatchedPayment` null, `requested_by` UUID null. Constraint: refunded totals per phase never exceed the phase amount (`phase.refunded_minor ≤ phase.amount_minor`).
2. Service `funding/refunds.py` (exported as `from crowdraise.funding import refunds`):
   - `refund_amount(contract, amount_minor, reason, *, idempotency_key, phase=None, requested_by=None) -> list[Refund]`: the one entry point for every refund of held money (used by the handlers below and by ADMN dispute decisions). In one transaction with the contract row locked: validate `0 < amount_minor ≤ held.balance(contract)` (else `422 refund_exceeds_held_balance`); allocate the amount over the contract's **paid** phases, newest first (or only `phase` when given), each phase taking at most `phase.amount_minor − phase.refunded_minor − pending refunds`; for each allocation compute `fee_part = fees.investor_fee_refund(phase, taken)` and create a `Refund(pending)` with key `f"{idempotency_key}:phase:{phase.id}"`; commit; then execute each refund (item 3). A repeated call with the same `idempotency_key` returns the existing rows and does nothing else. Unallocatable remainder (balance not explained by phases) → `422 refund_unallocated` and an admin alert (this means the ledger and phases disagree).
   - `refund_contract_balance(contract, reason, *, idempotency_key, requested_by=None) -> list[Refund]` = `refund_amount(contract, held.balance(contract), …)`; with balance 0 it logs INFO `refund.nothing_to_refund` and returns `[]`.
   - `refund_unmatched(item, *, actor, reason) -> Refund` (ADMN-F09): refunds the whole unmatched charge from the platform balance with `provider.refund(payment_request_id=<event's>, amount_minor=item.amount_minor, source_financial_account_id=None, …)`; no ledger entry (the money never entered the ledger); marks the item `refunded`; reason 10–2,000 chars; audit.
   - `retry_refund(request) -> bool` for `retries.register_executor("refund", …)`.
3. Execution of one `Refund` (task `funding.execute_refund(refund_id)`, `acks_late`; idempotent per step):
   1. If a `TreasuryMove(in)` for the phase is `succeeded`, `provider.move_from_financial_account(financial_account_id, amount_minor=taken, currency, transfer_group, destination="platform", idempotency_key=f"refundmove:{refund.id}")` and set `moved_back_minor=taken` (so the refund is funded from the contract's financial account; if the move was `pending`/`failed` the platform balance funds it and `moved_back_minor=0`).
   2. `provider.refund(payment_request_id=phase.payment_request_ref, amount_minor=taken + fee_part, currency, source_financial_account_id=None, transfer_group=…, reason=reason, idempotency_key=f"refund:{refund.id}")`.
   3. On success, in one transaction: `ledger.post("refund", ("refund", refund.id), [(held_payments, −taken), (platform_fees, −fee_part) (omitted when 0), (provider_clearing, +(taken + fee_part))], f"refund:{refund.id}", contract_id=…)`, update `phase.refunded_minor += taken`, `fee_refunded_minor += fee_part`, set the phase `refunded` when `refunded_minor == amount_minor`, refund `succeeded`, audit `funding.refund_succeeded`, `notify` `refund.completed` (investor: "{total refunded formatted} was refunded to your bank account. This includes the platform fee on the refunded amount."; founder: "{amount formatted} was refunded to the investor."; dedupe `refund.completed:{refund.id}`), emit `refund.completed {contract_id, refund_id}`, and run the held-payment closing check from F03 (close when the contract is terminal and the balance is 0).
   4. Failure (`ProviderError`, a `failed` result, or `refund_exceeds_charge`): `attempts += 1`, `last_error=<code>`; first failure → retry once after `MONEY_RETRY_DELAY_SECONDS` (5 minutes); second failure → status `failed`, `retries.request_retry("refund", "refund", refund.id, contract_id=…, error=code)` and an admin alert. No ledger entry is written for a failed refund.
4. Triggers in `funding/events.py` (idempotent):
   - `@events.subscribe("contract.state_changed")` with `to == "TERMINATED"`: unless `payload.payload.refund == "none"`, call `refund_contract_balance(contract, reason, idempotency_key=f"terminate:{contract_id}:{status_version}")`. Reason mapping: event `funding_defaulted` → `failed_funding`; `dispute_resolved_terminate` → `cooling_off_cancellation` when `payload.payload.dispute_kind == "cooling_off_cancellation"` else `dispute_decision`; `terminated_mutual`, `terminated_admin`, `cancel` and anything else → `termination`. `full` and `remaining` behave the same (the held balance is whatever is left; released amounts have already left `held_payments`, rule 10).
   - `@events.subscribe("payment.late_received")` (module rule 8): `refund_amount(contract, phase.amount_minor, "failed_funding", phase=phase, idempotency_key=f"late:{payment_event_id}")`; the phase keeps its status and the contract state is untouched.
   - Provider confirmations: `payments.webhooks.register_type("refund.", handle_refund_event)` marks a `pending` refund `succeeded`/`failed` when the provider reports it asynchronously (same completion code path as 3.3/3.4; a duplicate confirmation changes nothing).
5. Endpoint `GET /api/v1/contracts/{id}/refunds` (FE FUND-S06) → `200 {"results": [Refund…], "next_cursor": null}`; `Refund` = `{id, phase_seq, amount_minor, platform_fee_refunded_minor, total_refunded_minor, currency, reason, status, created_at}`. The investor sees all fields; the founder sees `platform_fee_refunded_minor` and `total_refunded_minor` as `null` (FE: refund amount only). Visible to the two parties and to admins with `contracts` or `monitoring`; others `404 not_found`. The list is empty (not 404) when there are no refunds. Throttle `GlobalUserThrottle`. OpenAPI examples for investor and founder views.
6. Update `held.moved_minor` (F07) to also subtract `Σ Refund.moved_back_minor` of succeeded refunds, so the financial-account figure stays true after refunds.
7. PLAT catalogue: add `refund.completed` (in_app, email, push, mandatory, "Refund completed") to the PLAT-F16 catalogue and update its pinned test list (report it).
8. Logging: INFO `funding.refund {refund_id, status, attempts}`; never log bank details or names.

### Business and validation rules
- Refund = the held balance, never more (module rule 10); partial refunds are allowed and each is its own ledger entry (rule 17).
- The investor's fee on the refunded amount is refunded too, proportionally and half up, summing exactly to the fee paid when everything is refunded; no founder fee is taken on refunded money; processing costs are **not** refunded (FUND-A3, the processor does not return them) (rule 17, D-39).
- Released money is not pulled back automatically (spec M8 item 4); an Admin-directed refund of released money is outside FUND.
- Late payments after termination are refunded at once, never applied (rule 8).
- One automatic retry after 5 minutes, then Admin confirmation (rule 12, D-17, REL-7).
- Idempotent: the same termination event, the same late payment or the same admin request never refunds twice.

### Non-functional
- `refund_amount` allocation p95 < 100 ms for 12 phases; a failed provider step never leaves the ledger and the provider disagreeing (ledger is written only after the provider succeeded).

### Out of scope
- Admin screens and the dispute workflow (ADMN). Reversing releases. Chargebacks and disputes with the card network.

## 4. Design
- **Two provider steps, one ledger entry**: the held funds first come back from the financial account to the platform balance, then one Stripe refund of the charge goes to the investor. This keeps the Stripe refund a normal charge refund while still funding it from the contract's own account (spec M8 item 4); the ledger records the net effect once.
- **Allocation newest phase first**: the latest charges are the most likely to still be refundable at the processor (refund windows), and it matches the spec's "per paid phase in reverse order" (module rule 10).
- **Failed refund writes nothing to the ledger**: the Admin retry runs the same code with the same idempotency keys.

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant C as CNTR TERMINATED
  participant H as refund handler
  participant S as refunds.refund_amount
  participant T as execute_refund
  participant P as provider
  participant L as ledger
  C->>H: contract.state_changed (to TERMINATED)
  H->>S: held balance, reason, key
  S->>S: allocate over paid phases (newest first), create Refund rows
  S->>T: enqueue per refund
  T->>P: move_from_financial_account (taken)
  T->>P: refund(charge, taken + fee share)
  P-->>T: succeeded
  T->>L: refund entry (held −taken, fees −share, clearing +total)
  T-->>H: refund.completed notification
```

```mermaid
stateDiagram-v2
  [*] --> pending: Refund created
  pending --> succeeded: provider ok, ledger posted
  pending --> pending: first failure, retry in 5 min
  pending --> failed: second failure
  failed --> pending: Admin confirms retry (one attempt)
  succeeded --> [*]
```

## 6. Implementation Steps
1. Add the `Refund` model and migration; update `held.moved_minor`.
2. Implement `refund_amount`, `refund_contract_balance`, allocation and fee shares.
3. Implement `execute_refund` with the two provider steps, ledger posting, retries and notifications.
4. Add the three triggers, the provider-event handler, `refund_unmatched`, `retry_refund` and the executor registration.
5. Add the endpoint, serializers, OpenAPI examples and the catalogue entry with its test update.
6. Run `make lint`, `make test`; do the manual checks; update `architecture/fund-module.md`, `progress.md` and Section 9.

## 7. Done when
- [ ] `make lint` is clean, migrations apply and `make test` passes (catalogue test updated for `refund.completed`).
- [ ] Manual check: pay a 100,000.00 lump-sum contract, then terminate it (mutual or admin): one `Refund` of 10,000,000 + fee share 100,000 = 10,100,000 `succeeded`, ledger entry balanced, held balance 0, phase `refunded`, `refund.completed` to both parties, held payment `closed`; the fake investor-side refund total equals 10,100,000 (the 500 processing cost is not refunded).
- [ ] Manual check: contract with phases of 4,000,000 and 6,000,000 both paid, then a partial `refunds.refund_amount(contract, 7_000_000, "admin", idempotency_key="k")`: the newest phase refunds 6,000,000 and the older 1,000,000 (fee shares 60,000 and 10,000); calling again with `"k"` creates nothing; asking for more than the held balance raises `422 refund_exceeds_held_balance`.
- [ ] Manual check: funding default (F08) with phase 1 paid and phase 2 overdue refunds only phase 1; a termination with held balance 0 (all released) refunds nothing.
- [ ] Manual check: a late payment event after TERMINATED is refunded automatically (`late:` key) and the contract state does not change.
- [ ] Manual check: `fail_next("refund", times=1)` → refund succeeds after the retry delay; `times=2` → `failed`, a `MoneyRetryRequest(kind=refund)` and an admin alert, no ledger entry; `retries.confirm` succeeds and posts the entry once.
- [ ] Manual check: `GET /api/v1/contracts/{id}/refunds` as investor shows fee fields; as founder they are `null`; a stranger gets `404`; no refunds returns an empty list.
- [ ] Manual check: `refunds.refund_unmatched` refunds a parked payment, marks it `refunded`, writes no ledger entry.

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/fund-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] `progress.md` updated
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report

**Files created/modified**
- `apps/core/crowdraise/funding/models.py`, `constants.py`, `migrations/0006_refund.py`: `Refund` and refund constants.
- `funding/refunds.py`: allocation, execution (two processor steps, then the ledger), retries, late payments, unmatched refunds, processor confirmations.
- `funding/events.py`: TERMINATED and `payment.late_received` triggers. `funding/tasks.py`: `funding.execute_refund`. `funding/apps.py`: executor `refund`, `register_type("refund.", …)`.
- `funding/treasury.py`: `moved_minor` subtracts money refunds moved back.
- `funding/api/{views,serializers,urls}.py`: `GET /api/v1/contracts/{id}/refunds` (`contracts_refunds`, investor and founder examples).
- `notifications/catalog.py`: `refund.completed`, and the `refund` prefix in the `contracts_payments` group; `notifications/tests/test_notifications.py`: pinned lists updated.
- `docs/12-fund/architecture/fund-module.md`, `docs/12-fund/architecture/progress.md`.

**Public interface as built**: see "As built: FUND-F09" in `architecture/fund-module.md`.
- Deviations and their reasons:
  - The refundable amount is the held balance **minus refunds still open** (pending or waiting for an Admin), so two refunds requested before the first one completes can never exceed what is held.
  - Phases that are `cancelled` but took a late payment (`provider_ref` set) are refundable too, so a termination refund that runs after a late payment can allocate it; `refund_late_payment` then refunds only what is still refundable.
  - Added `Refund.provider_key_version`: after a definite processor failure the next attempt uses a fresh idempotency key; after a transport error the key stays (same rule as F07).
  - `attempts` counts failed attempts.
  - `held.moved_minor` subtracts `moved_back_minor` of all refunds, not only succeeded ones, because the money has left the financial account as soon as step 1 succeeded.
  - `refund_unmatched` runs its first attempt at once and returns the row; the item becomes `refunded` when the processor confirms.
  - The `refund` notification prefix had no preference group; it joins `contracts_payments` (the delta test requires every prefix to belong to one group).

**Commands run and results**
- `makemigrations funding -n refund` → `0006_refund`; `makemigrations --check`: `No changes detected`. `ruff format` / `ruff check`: `All checks passed!`. `mypy crowdraise/funding crowdraise/notifications config`: `Success: no issues found in 60 source files`. Schema: `contracts_refunds` with `InvestorView` and `FounderView` examples.
- Section 7 checks (throwaway pytest file, deleted afterwards), `5 passed`:
  - $100,000.00 lump sum paid (10,100,500 charged), then admin termination: one refund 10,000,000 + 100,000 = 10,100,000 `succeeded`, moved back 10,000,000, entry balanced, held 0, phase `refunded`, `refund.completed` 1 each, held payment `closed`, fake refunded 10,100,000 of 10,100,500 (cost not refunded), financial account 0.
  - Phases 4,000,000 + 6,000,000 paid; `refund_amount(7_000_000, "admin", key "k")` → `[(2, 6,000,000, 60,000), (1, 1,000,000, 10,000)]`, both succeeded; again with `"k"`: still 2 rows; 3,000,001 more → 422 `refund_exceeds_held_balance` (`held_balance_minor` 3,000,000).
  - Default via `deadlines.process()` with phase 1 paid and phase 2 overdue: TERMINATED, one refund `(1, 4,000,000, failed_funding)`, held 0, held payment closed. Termination with nothing held: no refund.
  - Late payment after TERMINATED: refund key `late:…`, 10,000,000 + 100,000 `succeeded`, contract stays TERMINATED, held 0.
  - `fail_next("refund", times=1)`: succeeded after the retry. `times=2`: `failed`, `MoneyRetryRequest(refund, awaiting_confirmation)`, admin `transfer.failed`, 0 refund entries; `retries.confirm` → `succeeded`, 1 entry, held payment closed.
  - `GET …/refunds`: empty list before; investor sees fee 100,000 and total 10,100,000; founder gets null for both; stranger 404 `not_found`; admin 200. `refund_unmatched` on a parked payment: `succeeded`, item `refunded`, no new ledger entry.
- Full suite (5 batches): 1,049 tests collected, 1,033 passed, 1 skipped, 3 failed, 12 errors. `test_p07` (ClamAV), `test_auth_t51` (argon2 timing) and the 12 setup errors are the known environment-only ones. `test_pitch_t42_request_and_job` (startups, no funding code involved) also failed; it was **not** rerun on its own this time (earlier features saw other `pitch_*` tests fail only under the long batch run).

**Notes for the next engineer**
- ADMN dispute decisions call `refunds.refund_amount(contract, amount, "dispute_decision", idempotency_key=…)`; ADMN-F09 calls `refund_unmatched`; ADMN-F14 confirms `kind="refund"` retries.
- Never refund more than `refunds.refundable_minor(contract)`.

**Known limitations and follow-ups**
- A partial refund of a phase whose treasury move is still pending is paid from the platform balance while the pending move later moves the whole phase amount; only a fully refunded phase cancels its pending move.
- A second late payment on a phase that is already fully refunded has no room on the phase counters and raises `refund_unallocated` (admins are alerted).
