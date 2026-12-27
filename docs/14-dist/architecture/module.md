# Module 14 DIST: P&L Reporting & Investor Distributions

Build order: **14** of 19  ·  Code: `DIST`  ·  Features: 8  ·  Spec source: M8 part 2 (FR8.1.3–8.1.4; REL-2; §8 M8.5–8.9; UIFR1.4 equity calculator; D-11); FR14.1.13 payout holds [ADM]; M8.6 one formula per instrument [US]

Status: Phase 1 (decomposition, rebuilt from spec v1.5). Feature prompt files are written on `Generate module: DIST`. 1 feature(s) marked (FE) are built by the frontend engineer from the frontend spec and get no Implementer prompt file; the backend features provide every API they need.

## 1. Purpose

Let founders report periodic P&L for startups with active contracts, compute each investor's distribution with an exact, auditable calculator, collect the distribution funds from the founder, pay all allocated investors in one idempotent batch, push the result to contracts and dashboards, reconcile the ledger daily, and expose the equity calculator used in negotiation.

## 2. Scope

- P&L report submission, listing, investor view, optional admin review, reminders (FR8.1.3).
- Equity calculator: priced round, SAFE conversion, cap table, distribution allocation; `POST /ledger/equity/{mode}` (UIFR1.4).
- Distribution computation with loss carry-forward and largest-remainder rounding (D-11 default, A-13).
- Distribution approval and founder funding via ACH payment request.
- Batch transfers to investors, retries, `partially_failed`, `distribution.completed` → ACTIVE self-transition and dashboard push (FR8.1.4, REL-2).
- Daily reconciliation job and admin view (§8 M8.9).
- Web P&L, distributions and equity calculator screens.
- P&L consistency checks, investor challenges and `PayoutHold`s (FR14.1.13, UC-A9).

### Not in scope

- Tax computation.
- Real Stripe transfers (fake now).

## 3. Dependencies

| Module | What this module uses from it |
|---|---|
| 01 PLAT (Platform Foundation) | files, outbox, jobs, audit |
| 02 AUTH (Authentication & Authorization) | permissions |
| 03 ONBD (Profile Onboarding & User Verification) | eligibility |
| 09 NEGO (Assisted Chat Mode / Negotiation) | deal room link to the equity calculator |
| 10 CNTR (Contract Core & State Machine) | transitions |
| 12 FUND (Ledger, Held Payments & Contract Funding) | ledger, provider |
| 13 MILE (Milestones, Releases & Founder Payouts) | payout accounts, statement |

Used by: DASH, ASST, ADMN

## 4. User stories

- As a founder, I submit P&L for each period my contracts require and get reminders before each period ends.
- As an investor, I see the P&L reports for startups I've invested in.
- As a founder, I approve and fund the computed distribution.
- As investors, we are all paid together, and our dashboards update when the distribution completes.
- As either party in negotiation, I use the equity calculator to model valuations, SAFE conversion and the cap table.
- As an admin, I see daily reconciliation mismatches between the ledger and the provider.

## 5. Features

Ordered so each feature depends only on earlier features (in this module or in earlier modules).

| # | ID | Feature | Size | Depends on | Spec |
|---|---|---|---|---|---|
| 1 | DIST-F01 | P&L report submission and reminders | M | MILE-F08, PLAT-F12 | FR8.1.3, §8 M8.5 |
| 2 | DIST-F02 | Equity and distribution calculator | M | FUND-F01 | §8 M8.6, UIFR1.4 |
| 3 | DIST-F03 | Distribution computation | M | DIST-F01, DIST-F02 | FR8.1.3, D-11 |
| 4 | DIST-F04 | P&L consistency checks, challenges and payout holds | M | DIST-F03, CNTR-F05 | FR14.1.13, UC-A9 |
| 5 | DIST-F05 | Distribution approval and founder funding | M | DIST-F04, FUND-F06 | §8 M8.7 |
| 6 | DIST-F06 | Batch transfers and completion | M | DIST-F05, MILE-F04 | FR8.1.4, REL-2 |
| 7 | DIST-F07 | Daily reconciliation | S | DIST-F06 | §8 M8.9 |
| 8 | DIST-F08 | Web P&L, distributions and equity calculator (FE) | M | DIST-F07, MILE-F09, NEGO-F14 | §12 P&L / distributions, UIFR1.4 |

### DIST-F01: P&L report submission and reminders  (M)

- **Description:** Founder P&L submission with period validation, listing for founder and investors with contracts, optional admin review, and reminder tasks.
- **Inputs:** `POST /startups/{id}/pnl {period_start, period_end, currency, revenue_minor, expenses_minor, attachment_id?, notes?}`.
- **Outputs:** `PnLReport`; `pnl.submitted` notification to investors.
- **Key rules:**
  - Rules per module rules.
  - Investors see reports only for startups where they hold a non-terminal contract.
- **Depends on:** MILE-F08, PLAT-F12  ·  **Unlocks:** DIST-F03, ASST-F01
- **Spec:** FR8.1.3, §8 M8.5
- **Prompt file (Phase 2):** `features/DIST-F01-p-l-report-submission-and-reminders.prompt.md`

### DIST-F02: Equity and distribution calculator  (M)

- **Description:** Pure Decimal calculator for priced round, SAFE conversion, cap table and distribution allocation (largest remainder), exposed at `POST /ledger/equity/{mode}`.
- **Inputs:** Mode-specific JSON.
- **Outputs:** Mode-specific results with all intermediate values.
- **Key rules:**
  - Modes per module rules; invalid input → `400 validation_error`.
  - Authenticated active users only; no DB writes.
- **Depends on:** FUND-F01  ·  **Unlocks:** DIST-F03
- **Spec:** §8 M8.6, UIFR1.4
- **Prompt file (Phase 2):** `features/DIST-F02-equity-and-distribution-calculator.prompt.md`

### DIST-F03: Distribution computation  (M)

- **Description:** On accepted P&L, compute the distribution and per-contract allocations with loss carry-forward and exact rounding.
- **Inputs:** `pnl.accepted` (or `pnl.submitted` when auto-accepted).
- **Outputs:** `Distribution` `computed` + allocations; notification to founder.
- **Key rules:**
  - Rules per module rules; idempotent per report.
  - Zero distributable → no Distribution row, carry-forward updated.
- **Depends on:** DIST-F01, DIST-F02  ·  **Unlocks:** DIST-F04
- **Spec:** FR8.1.3, D-11
- **Prompt file (Phase 2):** `features/DIST-F03-distribution-computation.prompt.md`

### DIST-F04: P&L consistency checks, challenges and payout holds  (M)

- **Description:** Run consistency checks on submitted reports, create `PayoutHold`s for flags and investor challenges, register the `payout` dispute subject, and provide hold release/correction services for ADMN.
- **Inputs:** P&L submission; challenge endpoint.
- **Outputs:** `PayoutHold` rows; allocations `held`; events `payout.held`.
- **Key rules:**
  - Rules per module rules; correction recomputes with the calculator and a reason.
  - Notifications `payout.held` to founder and affected investor (mandatory).
- **Depends on:** DIST-F03, CNTR-F05  ·  **Unlocks:** DIST-F05, ADMN-F08, ADMN-F11
- **Spec:** FR14.1.13, UC-A9
- **Prompt file (Phase 2):** `features/DIST-F04-p-l-consistency-checks-challenges-and-payout-holds.prompt.md`

### DIST-F05: Distribution approval and founder funding  (M)

- **Description:** Founder approves the distribution, gets an ACH payment request for the total, and the verified payment moves it to `executing`.
- **Inputs:** `POST /distributions/{id}/approve` (Idempotency-Key).
- **Outputs:** Funding link; ledger posting on payment; status `executing`.
- **Key rules:**
  - Founder only; reuses FUND webhook pipeline with metadata `{distribution_id}`.
  - Unpaid after 14 days → reminder; after 30 → admin alert.
- **Depends on:** DIST-F04, FUND-F06  ·  **Unlocks:** DIST-F06
- **Spec:** §8 M8.7
- **Prompt file (Phase 2):** `features/DIST-F05-distribution-approval-and-founder-funding.prompt.md`

### DIST-F06: Batch transfers and completion  (M)

- **Description:** Execute all allocation transfers in one batch with idempotency keys, retries and failure states; on completion transition each contract and push dashboards.
- **Inputs:** Distribution `executing`.
- **Outputs:** Allocations `sent`; distribution `completed` or `partially_failed`; `distribution_completed` transitions.
- **Key rules:**
  - Rules per module rules.
  - Investor payout onboarding reuses MILE-F04 endpoint (role investor allowed).
- **Depends on:** DIST-F05, MILE-F04  ·  **Unlocks:** DIST-F07, DASH-F01
- **Spec:** FR8.1.4, REL-2
- **Prompt file (Phase 2):** `features/DIST-F06-batch-transfers-and-completion.prompt.md`

### DIST-F07: Daily reconciliation  (S)

- **Description:** Daily job comparing ledger balances with provider balances, storing runs and alerting on mismatches; admin endpoint.
- **Inputs:** Beat task 02:00 UTC.
- **Outputs:** `ReconciliationRun`; `GET /admin/reconciliation`.
- **Key rules:**
  - Rules per module rules.
- **Depends on:** DIST-F06  ·  **Unlocks:** DIST-F08
- **Spec:** §8 M8.9
- **Prompt file (Phase 2):** `features/DIST-F07-daily-reconciliation.prompt.md`

### DIST-F08: Web P&L, distributions and equity calculator (FE)  (M)

- **Description:** Founder P&L form and history, distribution detail with allocations and approve/pay, investor distributions list, equity calculator page (also linked from the deal room), admin reconciliation page.
- **Inputs:** P&L, distribution, calculator, reconciliation APIs.
- **Outputs:** Routes `/startups/:id/pnl`, `/distributions`, `/distributions/:id`, `/tools/equity-calculator`, `/admin/reconciliation`.
- **Key rules:**
  - Calculator shows every intermediate value.
  - Enable the landing page "equity calculator" tile.
- **Depends on:** DIST-F07, MILE-F09, NEGO-F14  ·  **Unlocks:** —
- **Spec:** §12 P&L / distributions, UIFR1.4
- **Owner:** frontend engineer (frontend spec). No Implementer prompt file.

## 6. Data entities

| Entity | Fields | Notes |
|---|---|---|
| PnLReport | id, startup, period_start, period_end, currency, revenue_minor, expenses_minor, net_profit_minor (= revenue − expenses, computed), attachment (Document), notes (≤2000), status {submitted, accepted, rejected}, reviewer, review_reason, submitted_by | Unique (startup, period_start, period_end, currency). |
| LossCarryForward | id, startup, currency, balance_minor (≥0), updated_by_report | Running loss to offset future profit. |
| Distribution | id, startup, pnl_report, currency, distributable_minor, status {computed, approved, funding, executing, completed, partially_failed, cancelled}, funding_link_url, funding_provider_ref, approved_at, completed_at | §7 |
| DistributionAllocation | id, distribution, contract, investor, share (Decimal 28,10), amount_minor, transfer_ref, status {pending, held, sent, failed}, attempts, last_error | §7 |
| InvestorPayoutAccount | reuses MILE `PayoutAccount` for investors | Investors onboard to receive transfers. |
| ReconciliationRun | id, run_date, status {ok, mismatches}, mismatches[{account, ledger_minor, provider_minor}], created_at | §8 M8.9 |
| PayoutHold | id, scope {distribution_allocation, release_payout, seller_payout, user}, target_id, reason, source {pnl_flag, investor_challenge, dispute, suspension, admin}, status {active, released, corrected}, corrected_amount_minor nullable, decided_by, decided_at | §7; reviewed in ADMN-F11. |

### Relationships

```mermaid
erDiagram
  STARTUP ||--o{ PNL_REPORT : "reports"
  PNL_REPORT ||--o| DISTRIBUTION : "computes"
  DISTRIBUTION ||--o{ DISTRIBUTION_ALLOCATION : "allocates"
  CONTRACT ||--o{ DISTRIBUTION_ALLOCATION : "entitles"
  STARTUP ||--o| LOSS_CARRY_FORWARD : "tracks"
```

## 7. Business rules

1. P&L submission: startup owner only; requires ≥1 ACTIVE contract on the startup with a distribution term; period length must match the contract `distribution_frequency` (monthly = calendar month, quarterly = calendar quarter, annually = calendar year); periods cannot overlap or be in the future; currency = contracts' currency; attachment optional, ≤10 MB clean.
2. Reports are `accepted` automatically unless `PNL_ADMIN_REVIEW=true` (default false), in which case an admin accepts/rejects (A).
3. Reminders: `pnl.due_reminder` 7 days and 1 day before each period end + 15 days grace, to the founder.
4. Approval: founder approves → `approved` and an ACH payment request for the total is created via `PaymentProvider`; payment webhook → post `provider_clearing −total / distribution_clearing +total` → `executing`.
5. Batch transfers: one Celery batch per distribution; each allocation transfer uses idempotency key `dist:{distribution_id}:{allocation_id}`; success posts `distribution_clearing −x / provider_clearing +x`; failure is retried automatically once after 5 minutes; a second failure → allocation `failed` and a `MoneyRetryRequest` for Admin confirmation (D-17), distribution, distribution `partially_failed`, admin alert `transfer.failed` (mandatory).
6. Investors need an active payout account; allocations for investors without one stay `pending` and are retried daily (notify investor).
7. On completion (every allocation `sent`, `confirmed` or `held`): distribution `completed`, `contracts.transition(contract, 'distribution_completed')` for each contract (ACTIVE self), and `distribution.completed` notifications (mandatory) + dashboard push — done in one transaction w.r.t. the ledger state (REL-2).
8. Calculator modes: `priced_round {pre_money_valuation, investment_amount}` → post-money, investor_pct, price per share if `shares_outstanding` given; `safe_conversion {investment_amount, valuation_cap?, discount_pct?, next_round_pre_money, next_round_price}` → conversion price (min of cap price and discounted price), shares; `cap_table {holders[{name, shares}], new_issuance?}` → percentages; `distribution {net_profit, carry_forward, ratio_pct, holders[{id, pct}]}` → allocations. All Decimal, deterministic, no DB writes.
9. Reconciliation: daily at 02:00 UTC compare each held_payments/clearing ledger balance with the provider's reported balance (fake provider returns ledger-consistent values; mismatch injection helper for tests); mismatches stored and admins alerted.
10. P&L consistency checks (on submission): reported net ≠ revenue − expenses (when the founder enters a net figure), revenue or net changes >50 % from the previous period without notes, or no attachment above `PNL_ATTACHMENT_REQUIRED_ABOVE_MINOR`. A flag holds every allocation of that report's distribution (`source=pnl_flag`) (A-26).
11. Investor challenge: `POST /distributions/{id}/allocations/{aid}/challenge {reason}` within 14 days of computation holds only that allocation (`source=investor_challenge`); DIST also registers dispute subject `payout` with the same window. Held allocations are skipped; the rest of the batch runs on time; a released hold is paid in the next daily run.
12. One formula per instrument (spec M8.6): equity → `distributable = max(0, net_profit − carried_losses) × distribution_ratio_pct`, each investor gets `distributable × equity_pct` of their own contract, losses carry forward; revenue share → `revenue × profit_share_pct` (no ratio); SAFE and convertible note → no distributions before conversion.
13. Rounding: Decimal, then cents by largest remainder, so Σ allocations equals the computed distribution total exactly (not the funded total).
14. Funding the distribution: the founder pays the total through Stripe (ACH Direct Debit) or from a connected balance before transfers execute.

## 8. Draft public interface

Routes are under `/api/v1` unless they start with `/health`, `/internal`, `/ws` or `/v1` (AI service). Conventions are in `02-implementer-instructions.md`.

- `POST /startups/{id}/pnl`, `GET /startups/{id}/pnl?cursor=`, `GET /pnl/{id}`, `POST /admin/pnl/{id}/decision`
- `GET /distributions?startup_id=&role=`, `GET /distributions/{id}`, `POST /distributions/{id}/approve`
- `POST /ledger/equity/{mode}` (mode ∈ priced_round, safe_conversion, cap_table, distribution)
- `GET /admin/reconciliation?date=`
- Python: `calculator.allocate(total_minor, weights) -> list[int]` (largest remainder), `distributions.compute(pnl_report)`
- Events: `pnl.submitted`, `pnl.due_reminder`, `distribution.computed`, `distribution.completed`, `transfer.failed`, `reconciliation.mismatch`
- `POST /distributions/{id}/allocations/{aid}/challenge {reason}`
- Python: `payout_holds.create(...)`, `payout_holds.release(...)`, `payout_holds.correct(...)`

## 9. Acceptance criteria

- [ ] A two-investor distribution sums exactly to the total (and a 3-investor 1/3 split test).
- [ ] Replaying the batch or duplicate webhooks never transfers twice.
- [ ] A loss period carries forward and offsets the next profit.
- [ ] A transfer failure ends in `partially_failed` with an admin alert; a later retry completes it.
- [ ] Contracts receive `distribution_completed` and both dashboards update.
- [ ] A challenged allocation is held while the rest of the batch is paid.

## 10. Assumptions that apply

See `00-overview.md` §3: A-13, A-15, A-23, A-26. Rules in this file marked "(A)" are module-level assumptions filling a gap in the spec.
