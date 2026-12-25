# Module: Ledger, Held Payments & Contract Funding (FUND)

## 0. Instructions to the Implementer
All features of this module are implemented and tested. Do not add features. Your job: run end-to-end pipeline checks across the features, finalise the architecture file, and write the module report.
Before starting, confirm every backend feature in `progress.md` is ✅ **and** the FUND test README row is ✅ with its gate met (FUND-T01 … FUND-T73 passing). FUND-F10 is the frontend engineer's and is not checked. If anything is missing, stop and report.
The module's tests live in `tests/README.md` (A-33). This file adds only the cross-feature pipeline checks in Section 4.

## 1. Module Overview
FUND records every cent in an append-only double-entry ledger and takes the investor's money in: a `PaymentProvider` interface (fake now, Stripe Connect + a Treasury financial account per contract later), one held payment per contract, funding phases paid by ACH only, verified webhooks as the only way a payment counts, the 1% investor / 1% founder platform fee, treasury moves, ACH returns and unmatched payments, reminders and default, and refunds. CrowdRaise operates no bank or custody account.

### Final public interface
- **HTTP (`/api/v1`)**: `GET /contracts/{id}/held-payment`, `GET /contracts/{id}/phases`, `GET|POST /contracts/{id}/phases/{seq}/funding-instructions`, `GET /contracts/{id}/fees`, `GET /contracts/{id}/refunds`, `POST /webhooks/payments` (provider), `POST /dev/fake-payments/{id}/simulate` (fake mode only).
- **Python**: `ledger.*`, `payments.provider()`, `payments.webhooks.register_kind/register_type`, `held.*`, `fees.*`, `retries.*`, `unmatched.*`, `refunds.*`.
- **Beat**: `funding.open_due_phases` (10 min), `funding.process_phase_deadlines` (15 min), treasury move safety net (30 min). **Commands**: `ledger_check`, `backfill_held_payments`, `retry_treasury_moves`, `process_phase_deadlines`.
- **Events**: `held_payment.created`, `phase.instructions_sent`, `phase.paid`, `phase.overdue`, `payment.succeeded|failed|returned|unmatched|late_received`, `refund.completed`.

### How other modules consume it
MILE posts releases with `ledger.post(..., contract_id=...)`, `fees.founder_fee`, `held.releasable_minor` and the provider's transfer/payout calls; DIST, MKT and MILE register their webhook kinds and money-retry executors; ADMN lists `held.unmatched()` and calls `retries.confirm`, `unmatched.*`, `refunds.refund_amount`; NEGO may call `fees.preview`; DASH/MOB read phases, held balance, fees and refunds.

## 2. Feature Index

| Order | ID | Feature | Prompt file |
|---|---|---|---|
| 1 | FUND-F01 | Double-entry ledger core | [features/FUND-F01-double-entry-ledger-core.prompt.md](features/FUND-F01-double-entry-ledger-core.prompt.md) |
| 2 | FUND-F02 | Payment provider interface and fake | [features/FUND-F02-payment-provider-interface-and-fake.prompt.md](features/FUND-F02-payment-provider-interface-and-fake.prompt.md) |
| 3 | FUND-F03 | Per-contract held payment | [features/FUND-F03-per-contract-held-payment.prompt.md](features/FUND-F03-per-contract-held-payment.prompt.md) |
| 4 | FUND-F04 | Funding phases and ACH payment requests | [features/FUND-F04-funding-phases-and-ach-payment-requests.prompt.md](features/FUND-F04-funding-phases-and-ach-payment-requests.prompt.md) |
| 5 | FUND-F05 | Payment webhooks and funding transitions | [features/FUND-F05-payment-webhooks-and-funding-transitions.prompt.md](features/FUND-F05-payment-webhooks-and-funding-transitions.prompt.md) |
| 6 | FUND-F06 | Investment platform fee | [features/FUND-F06-investment-platform-fee.prompt.md](features/FUND-F06-investment-platform-fee.prompt.md) |
| 7 | FUND-F07 | Treasury moves, ACH returns and unmatched payments | [features/FUND-F07-treasury-moves-ach-returns-and-unmatched-payments.prompt.md](features/FUND-F07-treasury-moves-ach-returns-and-unmatched-payments.prompt.md) |
| 8 | FUND-F08 | Phase reminders and overdue default | [features/FUND-F08-phase-reminders-and-overdue-default.prompt.md](features/FUND-F08-phase-reminders-and-overdue-default.prompt.md) |
| 9 | FUND-F09 | Refunds | [features/FUND-F09-refunds.prompt.md](features/FUND-F09-refunds.prompt.md) |
| — | FUND-F10 | Web funding panel (FE) | frontend engineer |
| — | Tests | FUND test README | [tests/README.md](tests/README.md) |

## 3. Final Architecture
Update `architecture/fund-module.md` so every backend node is ✅ and matches the code, then copy its component and ER diagrams here. Major flows:

Component diagram (as built, copied from `architecture/fund-module.md`):

```mermaid
flowchart TB
  subgraph EARLIER["Built earlier"]
    PLAT[PLAT events, audit, settings, notify, providers]
    AUTH[AUTH permissions]
    ONBD[ONBD eligibility + accreditation]
    CNTR[CNTR state machine + holds]
  end
  subgraph FUND["ledger / payments / funding"]
    F01[F01 ledger ✅ built]
    F02[F02 PaymentProvider + fake ✅ built]
    F03[F03 HeldPayment ✅ built]
    F04[F04 phases + ACH requests ✅ built]
    F05[F05 webhooks + transitions ✅ built]
    F06[F06 platform fee ✅ built]
    F07[F07 moves, returns, unmatched ✅ built]
    F08[F08 reminders + default ✅ built]
    F09[F09 refunds ✅ built]
  end
  WEB[F10 web panel - frontend engineer]
  MILE[MILE releases]
  ADMN[ADMN queues + retries]
  PLAT --> F01
  F01 --> F03
  F02 --> F03
  CNTR -- contract.state_changed --> F03
  F03 --> F04
  ONBD --> F04
  F04 --> F05
  F05 --> F06
  F06 --> F07
  F07 --> F08
  F08 --> F09
  F05 -- transition events --> CNTR
  F08 -- funding_defaulted --> CNTR
  F09 --> F01
  WEB -.REST.-> F04
  WEB -.REST.-> F09
  F01 --> MILE
  F06 --> MILE
  F07 --> ADMN
```

Data model (as built, copied from `architecture/fund-module.md`):

```mermaid
erDiagram
  CONTRACT ||--|| HELD_PAYMENT : isolates
  CONTRACT ||--|| CONTRACT_FEE_TERMS : "fees fixed at PENDING_SIGNATURES"
  CONTRACT ||--o{ FUNDING_PHASE : "paid in"
  CONTRACT ||--o{ TREASURY_MOVE : "money into its account"
  FUNDING_PHASE ||--o{ TREASURY_MOVE : "one per payment (+ reversal)"
  FUNDING_PHASE ||--o{ REFUND : "refunded from"
  CONTRACT ||--o{ REFUND : returns
  PAYMENT_EVENT ||--o| UNMATCHED_PAYMENT : parks
  UNMATCHED_PAYMENT ||--o| REFUND : "given back"
  PAYMENT_EVENT }o--o| JOURNAL_ENTRY : "applied as"
  TREASURY_MOVE }o--|| JOURNAL_ENTRY : "for payment"
  REFUND }o--o| JOURNAL_ENTRY : "posted as"
  MONEY_RETRY_REQUEST }o--|| TREASURY_MOVE : "transfer (ref_id)"
  MONEY_RETRY_REQUEST }o--|| REFUND : "refund (ref_id)"
  LEDGER_ACCOUNT ||--o{ POSTING : has
  JOURNAL_ENTRY ||--|{ POSTING : "balances (sum 0)"
  JOURNAL_ENTRY |o--o| JOURNAL_ENTRY : reverses
  HELD_PAYMENT ||--|| LEDGER_ACCOUNT : "held_payments account"
  HELD_PAYMENT {
    uuid id PK
    string provider
    string financial_account_id
    string transfer_group
    string status "creating|open|closed"
  }
  FUNDING_PHASE {
    uuid id PK
    int seq
    bigint amount_minor
    bigint investor_fee_minor
    bigint processing_cost_minor
    string status "scheduled|instructions_sent|paid|overdue|failed|cancelled|refunded"
    datetime opens_at
    datetime due_at
    string payment_request_ref
    string provider_ref
    json reminders_sent
    bigint refunded_minor
    bigint fee_refunded_minor
  }
  PAYMENT_EVENT {
    uuid id PK
    string provider_event_id UK
    string type
    string result
    bool applied
  }
  TREASURY_MOVE {
    uuid id PK
    string direction "in|out_reversal"
    bigint amount_minor
    string status
    string idempotency_key UK
  }
  REFUND {
    uuid id PK
    bigint amount_minor
    bigint platform_fee_refunded_minor
    bigint total_refunded_minor
    bigint moved_back_minor
    string reason
    string status
    string idempotency_key UK
  }
  UNMATCHED_PAYMENT {
    uuid id PK
    string reason
    bigint amount_minor
    string status "open|applied|refunded|dismissed"
  }
  MONEY_RETRY_REQUEST {
    uuid id PK
    string kind "transfer|refund|payout|dispute_apply"
    uuid ref_id
    string status "awaiting_confirmation|retried|cancelled"
  }
  JOURNAL_ENTRY {
    uuid id PK
    string kind
    string idempotency_key UK
    uuid contract_id
  }
  POSTING {
    uuid id PK
    bigint amount_minor "debit + / credit -"
  }
```

```mermaid
sequenceDiagram
  title Flow A: sign → fund → cooling-off
  participant C as CNTR
  participant H as held payment
  participant P as phases
  participant I as Investor
  participant W as webhook
  participant L as ledger
  C->>H: AWAITING_FUNDING
  H->>P: held account ready, phases, instructions
  I->>P: ACH checkout (amount + 1% fee + cost)
  W->>L: payment_in (verified, deduped)
  W->>C: lump_sum_paid / phase_paid
  C-->>I: COOLING_OFF
```

```mermaid
sequenceDiagram
  title Flow B: default → refund
  participant T as deadlines beat
  participant C as CNTR
  participant R as refunds
  participant P as provider
  T->>C: funding_defaulted (after grace)
  C->>R: TERMINATED
  R->>P: move back, refund charge
  R->>R: ledger refund entry, notify
```

## 4. Full-Pipeline Checks
Write as `apps/core/crowdraise/funding/tests/test_fund_pipeline.py` (real Postgres, Redis, `drain()`, fake provider).

| ID | Journey | Expected |
|---|---|---|
| P01 | Sign → AWAITING_FUNDING → ACH success → COOLING_OFF → elapsed → ACTIVE | held balance = amount; fees posted; ledger Σ 0; every notification once |
| P02 | Phased 3 phases, third paid late within grace | states PARTIALLY_FUNDED ×2 then COOLING_OFF; reminders once each; overdue notice once |
| P03 | Phase 2 never paid | default after grace, TERMINATED, phase 1 refunded with fee share, held 0 |
| P04 | ACH return after success in COOLING_OFF | reversal, hold, notifications; repay then Admin clears the hold |
| P05 | Duplicate, reordered and replayed webhooks (success, failed, processing, return) | final state identical to the ordered run |
| P06 | Mismatched payment → Admin apply; another → refund | unmatched queue empties, ledger and provider agree |
| P07 | Move fails twice, Admin confirms | `MoneyRetryRequest` once, move succeeds once |
| P08 | $100,000.00 contract end to end with a simulated MILE release posted via `ledger.post` | investor charged 101,000.00 + cost, held 100,000.00, founder fee 1,000.00, held 0 after release, fees collected 2,000.00 |
| P09 | Wording and privacy sweep | no "escrow"/"custody" in responses, notifications, OpenAPI; no names, emails or bank data in audit rows, outbox payloads or logs |
| P10 | OpenAPI contract | schema validates; operations match the frontend spec's FUND API table (differences reported, FUND-A11) |
| P11 | Regression | `make test` passes for PLAT, AUTH, ONBD, PITCH, POC, MATCH and FUND |

## 5. Implementation Steps
1. Write the pipeline checks, reusing the README fixtures.
2. Run them. For each failure find the real defect, fix it in the owning feature in the smallest way, and add a regression test beside the README tests (ID `FUND-T7x`).
3. Re-run until the pipeline checks and the full suite are green; `manage.py ledger_check` exits 0.
4. Update `architecture/fund-module.md` (everything ✅), `progress.md` (module row ✅) and fill the report below.

## 6. Definition of Done
- [x] P01–P11 written and passing; full backend suite green apart from environment-only failures (§7)
- [x] `architecture/fund-module.md` all ✅ and matching the code
- [x] `progress.md`: every backend row, the test row and the module row ✅
- [x] FUND-A1 … FUND-A12 reviewed and still accurate (A2 gate and A3 processing costs flagged to the project owner)
- [x] No TODOs, hard-coded secrets or skipped tests left behind

## 7. Module Report (left blank; the Implementer fills this in)
- Final architecture and ER diagrams as built
- Commands run and real results (`make test`, `make lint`, `ledger_check`, pipeline file)
- Defects found and how they were fixed
- Deviations and open assumptions; notes for MILE, DIST, MKT, ADMN and the frontend engineer
- Known limitations and follow-ups

### Report (2026-12-09, branch `feature/12-fund`)

**Architecture as built.** The component and ER diagrams are in §3, copied from `architecture/fund-module.md`. All nine backend features F01–F09 are ✅. F10 (the web panel) belongs to the frontend engineer. The section "As built: module checks" records the one change this phase made.

**Commands and results**

| Command | Result |
|---|---|
| `pytest crowdraise/funding/tests/test_fund_pipeline.py` | P01–P10: 10 passed |
| `pytest crowdraise/ledger/tests crowdraise/payments/tests crowdraise/funding/tests` | 98 passed: 87 README tests, FUND-T74, P01–P10 |
| Whole backend suite (P11, run in five batches after merging `main`) | 1,186 passed; 2 failed and 14 errors, all environment-only (see below); 1 skipped, not in FUND |
| `ruff format` / `ruff check` | clean, except `poc/templates.py` from `main`, which `ruff format` would change: left as `main` has it |
| `mypy .` | 54 errors in 6 files: the base branch's baseline, all in non-FUND test files; none in FUND |
| `makemigrations --check --dry-run` | No changes detected |
| `ledger_check` | balanced after every FUND test: the `fund_env` fixture runs it at teardown |

**Merged with `main` (2026-12-09)**

- **What changed:** this branch had been cut from `claude/dashboard-platform-prereqs-e0a3ba`. That branch reached `main` with a rewritten CNTR-F05/F06/F07/F09, and was then deleted. The merge keeps `main`'s CNTR and disputes code exactly.
- **What FUND puts back on top of it:**
  - the `contracts.transition` package export;
  - the `funding` hold source, with migration `contracts/0006_funding_hold_source` (now based on `main`'s `0005_contracttransition_detail_contracthold`);
  - FUND's six contract-scoped operations, added to CNTR's pinned OpenAPI list in `test_cntr_p09_openapi_contract`.
- **FUND docs:** the filled-in versions of this branch are kept; `main` had only the blank templates.
- **Result:** every FUND test passes on `main`'s CNTR.

**Defect found and fixed**

- **P04: no way to pay again after an ACH return in COOLING_OFF.**
  - What happened: the return put the contract on hold, as F07 specifies. But `issue_instructions` refused every contract outside AWAITING_FUNDING / PARTIALLY_FUNDED, so the journey "repay, then the Admin clears the hold" was impossible.
  - Fix (the project owner chose to allow the repayment): `services.only_return_hold` checks that the contract is in COOLING_OFF and that its only active hold is FUND's return hold. When it is, the returned phase can get new instructions. Its payment is applied as `applied_repaid`: there is no CNTR transition and no false `transfer.failed` alert.
  - The Admin then clears the hold, and cooling-off continues. Any other hold still blocks the repayment.
  - Regression test: `FUND-T74`.
- **Test-only fixes**, not product defects:
  - `support.advance(open_all=True)` now runs the 10-minute `open_due_phases` beat, so later phases get their instructions, as in production.
  - T48 no longer opens every phase.
  - P01 moves the clock past the end of cooling-off, because CNTR's guard reads the real time.

**Deviations and open assumptions**

- **For the project owner:**
  - **FUND-A2, the funding gate.** Funding works when `HELD_PAYMENTS_ENABLED=true` or the provider is `fake`. PLAT-F20 and the frontend spec disagree on this. For the demo, set the switch to true. To change the rule, edit only `funding/gate.py`.
  - **FUND-A3, processing costs.** These are passed through to the investor (D-37). `amount_due = phase + 1% fee + ACH cost`, where the cost is 0.80% capped at $5.00, an estimate to confirm with Stripe. They are not refunded. `FUND_PASS_THROUGH_PROCESSING_COSTS=false` makes CrowdRaise absorb them.
  - The cap contradiction in T12 / F02: the spec example says 800 while the formula with the cap gives 500. The code keeps the formula.
  - **New P04 behaviour.** A returned payment in COOLING_OFF can be paid again while the return hold is the only hold. An Admin still has to clear the hold.
- **FUND-A1 … A12 reviewed; they still match the code.**
  - A12 now mentions the repayment.
  - A11 is checked by P10: there is no `payment-link` route; the list endpoints return `{results, next_cursor}`; the documented error codes are present.
  - The hold source is `funding`, not `admin` (the F04 decision).
- **For the frontend engineer:**
  - Funding instructions are `GET|POST /contracts/{id}/phases/{seq}/funding-instructions`; `payment-link` doesn't exist.
  - The list endpoints return the `{results, next_cursor: null}` envelope.
  - With the fake provider, use `POST /dev/fake-payments/{id}/simulate`.
  - After a return during cooling-off, show Pay again for that phase: its status is `failed` and `failure_kind` is `returned`.
- **For MILE:**
  - Post releases with `ledger.post(..., contract_id=...)`.
  - Use `fees.founder_fee` and `held.releasable_minor`.
  - P08 shows the expected entry: held −amount, founder_payable +(amount − fee), platform_fees +fee.
- **For DIST and MKT:** route webhooks with `payments.webhooks.register_kind(<kind>, handler)` and use the shared ledger.
- **For ADMN:**
  - List and confirm `MoneyRetryRequest` with `retries.confirm` (kinds `transfer` and `refund`).
  - Unmatched payments: `unmatched.apply_to_phase/dismiss` and `refunds.refund_unmatched`.
  - Clear holds with `contracts.clear_hold`.

**Known limitations and follow-ups**

- There is no real Stripe adapter yet. In `real` mode, the API answers `503 provider_not_configured`.
- The processing-cost estimate needs Stripe's real ACH pricing.
- A return after the contract reaches ACTIVE puts it on hold, and an Admin decides what happens. There is no investor repayment there; the repayment path covers COOLING_OFF only.
- Environment-only problems in the whole suite, none in FUND: `test_p07` (no ClamAV here) and `auth_t51` (argon2 timing) fail. 14 tests stop at setup because the AI service and the real-time gateway environments aren't installed here: the 12 earlier ones, plus `main`'s new CNTR pipeline tests `p01_p05_t40` and `p03_p08`. Some timing tests occasionally fail under load and pass when run alone: for example, FUND-T42 failed once in a combined run, then passed alone and in every later run.
