# Module 12 FUND: Ledger, Held Payments & Contract Funding

Build order: **12** of 19  ·  Code: `FUND`  ·  Features: 10  ·  Spec source: M8 part 1 + M7 funding (FR7.1.2, FR8.1.1–8.1.2, M8.1–8.4, M8.11; LI-5, LI-6, LI-9; D-3, D-35, D-37, D-38, D-39 [US] [PAY]; REL-7 [ADM])

Status: prompts generated 2026-12-03 (9 backend feature prompt files, architecture, progress, test README, module prompt). FUND-F10 is built by the frontend engineer from the frontend spec and has no Implementer prompt file; the backend features provide every API it needs. Module-local assumptions are FUND-A1 … FUND-A12 in `architecture/fund-module.md` (they refine this file where they differ).

## 1. Purpose

Own money in: the double-entry ledger, the `PaymentProvider` interface (Stripe Connect plus a Stripe Treasury financial account per contract; fake now), one held payment per contract, funding phases paid by ACH Direct Debit, verified payment webhooks that drive the funding transitions, the investment platform fee, refunds, and unmatched or returned payments. CrowdRaise operates no bank or custody account; funds stay in the processor until a milestone release.

## 2. Scope

- Append-only double-entry ledger with balanced journal entries and derived balances (§5.2 rule 5).
- `PaymentProvider` interface + `FakePaymentProvider` (payment requests, checkout events, refunds, connected accounts, transfers, signed webhooks). Stripe adapter slot left empty (AD-4).
- Funding phases from the terms snapshot; payment-link issuance and schedule (FR7.1.2).
- Payment webhooks: verify, dedupe, post to ledger, mark paid, drive transitions (FR8.1.2, CI-2).
- Reminders −3/−1/0 days, overdue after due + 7 days grace, default → TERMINATED (D-9).
- Refunds on termination / confirmed cooling-off cancellation / failed funding, partial refunds (§8 M8.4).
- Web phases panel with pay buttons and funding progress.
- Held payment per contract: Stripe Treasury financial account (`financial_account_id`) and one `transfer_group`, created on AWAITING_FUNDING (D-3, D-38); fake provider keeps a per-contract ledger account with the same interface.
- Phase payment requests (Checkout Session or PaymentIntent) for ACH Direct Debit only; cards and PayPal refused for investments; investor bears processing costs (D-37).
- Investment platform fee: 1% added to each investor payment, 1% deducted from each milestone release (MILE), rates fixed per contract at signing (D-35, D-39).
- Unmatched or returned ACH payments and failed treasury moves go to Admin monitoring.

### Not in scope

- Releases and founder payouts (MILE).
- Distributions (DIST).
- Real Stripe Treasury/Connect (later).
- Reconciliation (DIST-F07).

## 3. Dependencies

| Module | What this module uses from it |
|---|---|
| 01 PLAT (Platform Foundation) | idempotency, outbox, audit, providers, notifications |
| 02 AUTH (Authentication & Authorization) | permissions |
| 03 ONBD (Profile Onboarding & User Verification) | financial eligibility |
| 10 CNTR (Contract Core & State Machine) | transitions, contract events |

Used by: MILE, DIST, DASH, MKT, ADMN, MOB

## 4. User stories

- As an investor, I receive ACH funding instructions (amount plus the 1% platform fee) for a lump-sum contract or for each phase, with reminders before it is due.
- As both parties, the contract moves to partially funded, then cooling-off, as soon as the payment provider confirms each payment.
- As an investor, my money sits in a held payment that belongs to this contract only, and I get it back if the contract terminates before release.
- As both parties, an unpaid phase past its grace period terminates the contract and refunds what was paid.

## 5. Features

Ordered so each feature depends only on earlier features (in this module or in earlier modules).

| # | ID | Feature | Size | Depends on | Spec |
|---|---|---|---|---|---|
| 1 | FUND-F01 | Double-entry ledger core | M | PLAT-F04, PLAT-F06 | §5.2 rule 5, §7 Ledger |
| 2 | FUND-F02 | Payment provider interface and fake | M | PLAT-F09 | §4 Payments (AD-4) |
| 3 | FUND-F03 | Per-contract held payment | S | FUND-F01, CNTR-F02 | FR8.1.1, §1.10 #7 |
| 4 | FUND-F04 | Funding phases and ACH payment requests | M | FUND-F02, FUND-F03, ONBD-F08, ONBD-F13 | FR7.1.2, FE-1 (M7) |
| 5 | FUND-F05 | Payment webhooks and funding transitions | M | FUND-F04, PLAT-F05 | FR8.1.2, CI-2, SEC-5 |
| 6 | FUND-F06 | Investment platform fee | M | FUND-F05 | §8 M8.11, D-35, D-39 |
| 7 | FUND-F07 | Treasury moves, ACH returns and unmatched payments | M | FUND-F06 | §8 M8.1–8.2, §5.2 rule 8 |
| 8 | FUND-F08 | Phase reminders and overdue default | M | FUND-F07 | FR7.1.2, D-9 |
| 9 | FUND-F09 | Refunds | M | FUND-F08 | §8 M8.4 |
| 10 | FUND-F10 | Web funding panel (FE) | S | FUND-F09, CNTR-F08, ONBD-F14 | §12 Contract detail |

### FUND-F01: Double-entry ledger core  (M)

- **Description:** Ledger accounts, journal entries and postings with balance enforcement, append-only triggers, idempotent posting and derived balances.
- **Inputs:** `ledger.post(...)`.
- **Outputs:** Entries/postings; `ledger.balance(account)`.
- **Key rules:**
  - Rules 2–4 of section 7.
  - Every post writes an audit entry `ledger.posted`.
  - Hypothesis property test: random valid entries keep Σ all postings = 0.
- **Depends on:** PLAT-F04, PLAT-F06  ·  **Unlocks:** FUND-F03, DIST-F02
- **Spec:** §5.2 rule 5, §7 Ledger
- **Prompt file (Phase 2):** `features/FUND-F01-double-entry-ledger-core.prompt.md`

### FUND-F02: Payment provider interface and fake  (M)

- **Description:** `PaymentProvider` interface (create_held_payment, create_payment_request for ACH, move_to_financial_account, transfer_to_connected_account, create_payout (manual), refund, connected accounts, signed webhooks) and a full `FakePaymentProvider`; the Stripe Connect + Treasury adapter slot stays empty (AD-4).
- **Inputs:** Provider calls.
- **Outputs:** `payments.provider()`; fake simulation helpers.
- **Key rules:**
  - All methods take an idempotency key.
  - Fake persists its state in Redis (dev) or memory (tests) and emits webhooks to `/webhooks/payments` when simulated.
  - Interface documented so the Stripe adapter can be added without changing callers.
- **Depends on:** PLAT-F09  ·  **Unlocks:** FUND-F04, MILE-F04
- **Spec:** §4 Payments (AD-4)
- **Prompt file (Phase 2):** `features/FUND-F02-payment-provider-interface-and-fake.prompt.md`

### FUND-F03: Per-contract held payment  (S)

- **Description:** Create the contract's held payment (financial account + transfer_group) and its ledger account on AWAITING_FUNDING, and the held-balance endpoint.
- **Inputs:** `contract.state_changed` → AWAITING_FUNDING.
- **Outputs:** `HeldPayment`; `GET /contracts/{id}/held-payment`.
- **Key rules:**
  - Exactly once per contract (unique constraint + idempotent handler).
  - Participants and admins only; other users get `404 not_found`.
- **Depends on:** FUND-F01, CNTR-F02  ·  **Unlocks:** FUND-F04, MILE-F01
- **Spec:** FR8.1.1, §1.10 #7
- **Prompt file (Phase 2):** `features/FUND-F03-per-contract-held-payment.prompt.md`

### FUND-F04: Funding phases and ACH payment requests  (M)

- **Description:** Phase rows from the terms snapshot, funding instructions with ACH payment requests (phase amount + investor fee), opening schedule and the funding-instructions endpoint.
- **Inputs:** AWAITING_FUNDING event; beat task; `GET|POST /contracts/{id}/phases/{seq}/funding-instructions`.
- **Outputs:** Phases with `payment_request_ref`, status `instructions_sent`; notification `phase.funding_instructions` (mandatory).
- **Key rules:**
  - Rules 5, 6, 14 and 18 of section 7; only the contract's investor can request instructions; US eligibility guard.
  - ACH only; requires current accreditation.
- **Depends on:** FUND-F02, FUND-F03, ONBD-F08, ONBD-F13  ·  **Unlocks:** FUND-F05
- **Spec:** FR7.1.2, FE-1 (M7)
- **Prompt file (Phase 2):** `features/FUND-F04-funding-phases-and-ach-payment-requests.prompt.md`

### FUND-F05: Payment webhooks and funding transitions  (M)

- **Description:** `POST /webhooks/payments` with verification, replay window and dedupe; ledger posting; phase updates; state-machine events for lump-sum and phased flows; failure and late-event handling.
- **Inputs:** Provider webhook.
- **Outputs:** Ledger entry, phase `paid`/`failed`, transitions; notifications `payment.succeeded/failed` (mandatory) to both.
- **Key rules:**
  - Rules 1, 7, 8 and 15 of section 7.
  - Processing is idempotent under concurrency (unique event id + row lock on phase).
  - Counts only the succeeded charge; handles ACH returns and unmatched amounts per rules 1 and 15 of section 7.
- **Depends on:** FUND-F04, PLAT-F05  ·  **Unlocks:** FUND-F06, MKT-F04
- **Spec:** FR8.1.2, CI-2, SEC-5
- **Prompt file (Phase 2):** `features/FUND-F05-payment-webhooks-and-funding-transitions.prompt.md`

### FUND-F06: Investment platform fee  (M)

- **Description:** Fee rates copied into the terms snapshot at signing, the fee calculators, fee postings on payments in, the fee breakdown endpoint, and fee refunds on refunds.
- **Inputs:** Contract signing; payments; refunds.
- **Outputs:** `terms_snapshot.fees`; `platform_fees` postings; `GET /contracts/{id}/fees`.
- **Key rules:**
  - Rule 16 of section 7; the $100,000.00 example and rounding half up per payment are checked in the test README.
  - `fees.founder_fee` is used by MILE-F05 and ADMN-directed releases.
- **Depends on:** FUND-F05  ·  **Unlocks:** FUND-F07, MILE-F05, DIST-F05
- **Spec:** §8 M8.11, D-35, D-39
- **Prompt file (Phase 2):** `features/FUND-F06-investment-platform-fee.prompt.md`

### FUND-F07: Treasury moves, ACH returns and unmatched payments  (M)

- **Description:** Move each paid phase amount into the contract's financial account, handle failed moves with one retry and a `MoneyRetryRequest`, process ACH returns after success, and park unmatched payments for Admin review.
- **Inputs:** Payment webhooks; move results.
- **Outputs:** Financial-account moves mirrored in the ledger; events `payment.returned`, `payment.unmatched`; `held.unmatched()` list for ADMN-F14.
- **Key rules:**
  - Rules 1 and 15 of section 7; every move carries the contract's `transfer_group`.
  - Unmatched payments never change contract state.
- **Depends on:** FUND-F06  ·  **Unlocks:** FUND-F08, ADMN-F09
- **Spec:** §8 M8.1–8.2, §5.2 rule 8
- **Prompt file (Phase 2):** `features/FUND-F07-treasury-moves-ach-returns-and-unmatched-payments.prompt.md`

### FUND-F08: Phase reminders and overdue default  (M)

- **Description:** Beat tasks for reminders (−3, −1, 0 days), overdue marking after grace, and `funding_defaulted` transition.
- **Inputs:** Time.
- **Outputs:** Notifications `phase.due_reminder`, `phase.overdue`; transition to TERMINATED.
- **Key rules:**
  - Each reminder sent once (tracked in `reminders_sent`).
  - Grace `FUNDING_GRACE_DAYS=7`.
- **Depends on:** FUND-F07  ·  **Unlocks:** FUND-F09
- **Spec:** FR7.1.2, D-9
- **Prompt file (Phase 2):** `features/FUND-F08-phase-reminders-and-overdue-default.prompt.md`

### FUND-F09: Refunds  (M)

- **Description:** Refund held balances on termination, confirmed cooling-off cancellation and funding default, with partial refunds, investor fee refunds, ledger postings and provider refunds funded from the financial account.
- **Inputs:** `contract.state_changed` → TERMINATED with refund payload.
- **Outputs:** `Refund` rows; phases `refunded`; `refund.completed` notification.
- **Key rules:**
  - Rules 10, 12 and 17 of section 7; one automatic retry then `MoneyRetryRequest` (D-17).
  - Never refunds more than the held payment balance.
- **Depends on:** FUND-F08  ·  **Unlocks:** FUND-F10, MOB-F06
- **Spec:** §8 M8.4
- **Prompt file (Phase 2):** `features/FUND-F09-refunds.prompt.md`

### FUND-F10: Web funding panel (FE)  (S)

- **Description:** Phases with ACH funding instructions (amount, investor fee, processing-cost note), payment status including pending ACH and returns, held balance and funding progress; accreditation-required banner when needed.
- **Inputs:** Phases, held payment, refunds APIs.
- **Outputs:** Section in `/contracts/:id`.
- **Key rules:**
  - Simulate button rendered only when `/api/v1/config` reports `payment_provider=fake`.
- **Depends on:** FUND-F09, CNTR-F08, ONBD-F14  ·  **Unlocks:** MILE-F09
- **Spec:** §12 Contract detail
- **Owner:** frontend engineer (frontend spec). No Implementer prompt file.

## 6. Data entities

| Entity | Fields | Notes |
|---|---|---|
| LedgerAccount | id, kind {investor_clearing, held_payments, founder_payable, investor_payable, platform_fees, provider_clearing, distribution_clearing, marketplace_payable, user_credits}, owner_type, owner_id, currency, created_at | Unique (kind, owner_type, owner_id, currency). |
| JournalEntry | id, kind (e.g. payment_in, release, refund, fee, payout, distribution_in, transfer_out), ref_type, ref_id, currency, idempotency_key (unique), created_at, created_by | Append-only. |
| Posting | id, entry, account, amount_minor (signed: + debit, − credit), currency | Σ amount per entry = 0. |
| HeldPayment | id, contract (1:1), provider {stripe_treasury, fake}, financial_account_id, transfer_group, ledger_account, currency (USD), status {open, closed} | §7 [PAY] (was EscrowAccount). |
| FundingPhase | id, contract, seq, amount_minor, investor_fee_minor, currency, due_at, opens_at, payment_request_ref, provider_ref, status {scheduled, instructions_sent, paid, overdue, failed, cancelled, refunded}, paid_at, reminders_sent[] | §7 [PAY] |
| PaymentEvent | id, provider, provider_event_id (unique), type, contract_id, phase_id, amount_minor, currency, payload_hash, received_at, processed_at, result, applied:bool, unmatched_reason nullable | Dedupe store (CI-2). |
| Refund | id, contract, phase nullable, amount_minor, currency, reason {termination, cooling_off_cancellation, failed_funding, dispute_decision, admin}, provider_ref, status {pending, succeeded, failed}, attempts | §8 M8.4 |

### Relationships

```mermaid
erDiagram
  LEDGER_ACCOUNT ||--o{ POSTING : "has"
  JOURNAL_ENTRY ||--|{ POSTING : "balanced set"
  CONTRACT ||--|| HELD_PAYMENT : "isolates"
  HELD_PAYMENT ||--|| LEDGER_ACCOUNT : "ledger view"
  CONTRACT ||--o{ FUNDING_PHASE : "paid in"
  FUNDING_PHASE ||--o{ PAYMENT_EVENT : "confirms"
  CONTRACT ||--o{ REFUND : "returns"
```

## 7. Business rules

1. Webhooks: verify signature (HMAC header `CR-Signature: t=<ts>,v1=<hex>` for the fake; provider-specific for real), timestamp within 5 min, dedupe by `provider_event_id`; amount and currency must equal phase amount + investor fee, else the event is stored with `result=mismatch`, listed as unmatched and admins alerted, no state change. On success the phase → `paid`, then transition: lump-sum → `lump_sum_paid`; phased first paid → `phase_paid`; more remain → `phase_paid` (self); last → `final_phase_paid`.
2. All amounts are integers in minor units; every posting in an entry has the contract's currency; Σ postings per entry = 0, else `LedgerImbalance` and rollback.
3. Ledger rows are append-only (DB trigger). Corrections are new reversing entries. Balances are always computed from postings (`balance(account) = Σ amount_minor`), never stored.
4. Every journal entry has a unique `idempotency_key` derived from its cause (e.g. `payment_in:{provider_event_id}`); re-posting the same key is a no-op returning the existing entry.
5. Phases: lump_sum → one phase (seq 1, full amount, due = signature date + 14 days); phased → rows from `terms_snapshot.funding_phases`. Σ phase amounts = investment_amount (re-checked; mismatch → contract flagged and admin alerted).
6. Financial actions require a US resident with a current accreditation (ONBD-F08, ONBD-F13).
7. `payment.failed` → phase `failed`, investor notified (mandatory); new funding instructions can be requested (`POST /contracts/{id}/phases/{seq}/funding-instructions`), which moves the phase back to `instructions_sent`.
8. Late events: a payment for a phase on a TERMINATED contract is accepted into the ledger and immediately refunded.
9. Reminders at due −3 d, −1 d and 0 d (each once). Overdue when now > due_at + 7 d grace → phase `overdue`, notify investor + founder, then transition `funding_defaulted` → TERMINATED (D-9).
10. Refunds: on `contract.state_changed` to TERMINATED with payload `refund` ∈ {full, remaining} or from funding default: refund the held payment balance (all of it for `full`; held payment balance minus nothing for `remaining`, because released amounts already left held_payments) per paid phase in reverse order; post `held_payments −x / provider_clearing +x`; phases → `refunded`.
11. Mutating money endpoints require `Idempotency-Key`.
12. Money retries (D-17): a failed refund is retried automatically once after 5 minutes; a second failure creates a `MoneyRetryRequest` for Admin confirmation (ADMN-F14) and alerts admins.
13. Held payment created exactly once per contract on `contract.state_changed` to AWAITING_FUNDING: `PaymentProvider.create_held_payment(contract)` → financial account id + `transfer_group`; every movement for the contract carries the `transfer_group` and is mirrored by ledger postings.
14. Funding instructions: phase 1 immediately on AWAITING_FUNDING, phase n>1 at `opens_at = due_at − 7 days`; `PaymentProvider.create_payment_request(amount = phase amount + investor fee, currency, method='ach_debit', metadata{contract_id, phase_id, transfer_group})`; `GET /contracts/{id}/phases/{seq}/funding-instructions`. Card or PayPal → `422 method_not_allowed`. The investor pays processing costs (shown, not CrowdRaise revenue).
15. Payments in: only the verified webhook for the succeeded charge counts (for ACH, success, not initiation); post `provider_clearing −(amount+fee) / held_payments +amount / platform_fees +fee`; mark the phase paid and transition; then move the phase amount into the financial account (failure → `MoneyRetryRequest` and monitoring). A payment that does not match the phase amount is held unapplied and listed for Admins. An ACH return after success reverses the postings, marks the phase `failed` and notifies investor, founder and admins.
16. Platform fee (D-35): rates `platform_fee_investor_pct` and `platform_fee_founder_pct` (default 1.00 each) are copied into `terms_snapshot.fees` at signing; later setting changes affect only new contracts; amounts rounded half up per payment or release; fees shown before signing (summary, contract, funding instructions, statement). `fees.investor_fee(amount)`, `fees.founder_fee(amount, contract)`.
17. Refunds: refund the held balance to the original payment method (a Stripe refund funded from the contract's financial account); the investor's fee on the refunded amount is refunded too; no founder fee on refunded money (D-39); released money is never pulled back automatically.
18. Investors can only fund with a current accreditation (`403 accreditation_required`) and as US residents.

## 8. Draft public interface

Routes are under `/api/v1` unless they start with `/health`, `/internal`, `/ws` or `/v1` (AI service). Conventions are in `02-implementer-instructions.md`.

- `GET /contracts/{id}/phases`, `GET /contracts/{id}/phases/{seq}/funding-instructions`
- `POST /webhooks/payments`
- `GET /contracts/{id}/held-payment` (balance derived), `GET /contracts/{id}/refunds`
- Python: `ledger.post(kind, ref, lines[(account, amount)], idempotency_key)`, `ledger.balance(account)`, `ledger.account(kind, owner, currency)`, `held.for_contract(contract)`, `payments.provider()`
- Fake provider test helpers: `fake_payments.simulate_success(payment_request_id)`, `simulate_failure(payment_request_id)`, `simulate_ach_return(payment_request_id)`, `signed_webhook(event)`
- Events: `phase.funding_instructions`, `phase.due_reminder`, `phase.overdue`, `payment.succeeded`, `payment.failed`, `refund.completed`
- `GET /contracts/{id}/held-payment` (balance derived), `GET /contracts/{id}/fees`
- Python: `fees.investor_fee`, `fees.founder_fee`, `fees.rates_for(contract)`, `held.for_contract(contract)`, `held.unmatched()`
- Events: `phase.funding_instructions`, `payment.returned`, `payment.unmatched`

## 9. Acceptance criteria

- [ ] Duplicate webhooks and double clicks never double-charge or double-post (tests send the same event 3× concurrently).
- [ ] Every balance shown is derivable from postings (property test).
- [ ] Lump-sum and phased contracts reach COOLING_OFF only via verified webhooks.
- [ ] Failed payment, mismatched amount, late event after termination, overdue default and refunds are each covered by tests.
- [ ] Timers pause while a confirmation is pending (time-machine test).
- [ ] A $100,000.00 contract charges the investor $101,000.00 plus the separately shown ACH processing cost (FUND-A3) and holds exactly $100,000.00; fees appear before signing.
- [ ] A card payment method for an investment is refused.
- [ ] An ACH return after success reverses the postings and fails the phase.

## 10. Assumptions that apply

See `00-overview.md` §3: A-02, A-03, A-05, A-09, A-12, A-15, A-19, A-23, A-28; and FUND-A1 … FUND-A12 in `architecture/fund-module.md`. Rules in this file marked "(A)" are module-level assumptions filling a gap in the spec.
