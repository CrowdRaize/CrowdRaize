# MKT-F09: Seller earnings and payouts

Module: MKT (Agentic Marketplace)   Order: 9 of 11   Size: M
Depends on: MKT-F08, MILE-F04   Unlocks: MKT-F10

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/mkt-module.md` (MKT-A23 to A26) and the Implementation Reports of MKT-F07, DIST-F05 (retry dispatch), DIST-F06 (`transfer_from_platform`, `Payout.source`) and MILE-F04. Reuse them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All MKT tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Show sellers what they earned and pay it to their bank once a week, minus the 10% platform fee (§8 M12.7, module rules 8 and 14).

## 2. Context From Earlier Work
Exists as built: `ledger.balance`, `ledger.sum_postings_grouped`; `payouts.start_onboarding`, `blockers`, `PayoutAccount`; connected account kind `seller`; `retries.request_retry`.

From earlier prompts:
- DIST-F06: provider `transfer_from_platform`; `payouts.ensure_for_source("seller_earning", ...)`, which posts nothing when paid; onboarding open to founders and investors.
- DIST-F05: `register_executor(kind, fn, ref_types=...)`. DIST-F04: `payout_holds.active_for(scope, target_id)`.
- MKT-F04 and F07: entries on `marketplace_payable(seller)`.

If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional
1. Open payout onboarding and the account view to engineers with kind `seller`; bank changes start the same 72-hour hold.
2. `GET /marketplace/seller/earnings` → per currency `{gross_minor, fees_minor, refunded_minor, net_minor, paid_out_minor, held_minor, pending_minor}`, a list per listing, and the next payout date. All figures come from postings.
3. Model `SellerPayout` (seller, period_start, amount, currency, status `pending|transferred|failed`, transfer_ref, attempts, key_version, last_error), unique on `(seller, currency, period_start)`.
4. Weekly beat `marketplace.pay_sellers` (Monday 07:00 UTC). For each seller: payable balance − held amounts ≥ `MKT_MIN_PAYOUT_MINOR` (1,000) → one `SellerPayout`.
5. Execution: `transfer_from_platform` with key `seller:{seller_payout_id}`. On success, in one transaction post kind `transfer_out`, key `seller-out:{id}`: `marketplace_payable(seller) −x`, `provider_clearing +x`; then create the bank payout with source `seller_earning`.
6. Failure: one automatic retry after `MONEY_RETRY_DELAY_SECONDS`, then `request_retry("transfer", "seller_payout", id, ...)`. Register the executor for that ref type.

### Business and validation rules
- No active payout account, a suspended seller, a bank-change hold, or an active `user` hold → no payout is created. The balance stays and is paid the next week. The seller is reminded once a month.
- `held_minor` is the sum of active `seller_payout` holds (F13).
- The amount is fixed when the row is created, under a row lock on `SellerAccount` (new, one per seller and currency, with no balance column).
- A negative balance (after a refund, F10) pays nothing until new earnings cover it.
- Charging off: no new earnings exist, but an old positive balance is still paid.

### Non-functional
- Rerunning the task in the same week pays nobody twice.

### Out of scope
- Tax forms, choosing a payout day, instant payouts.

## 4. Design
- **Same two steps as DIST-F06**, and the same provider method, retry dispatch and `Payout` table.
- `module.md` calls the source `marketplace`; the code uses `seller_earning`, as defined in DIST-A18.

## 5. Architecture Diagrams
```mermaid
flowchart LR
  B[Monday beat] --> S[payable − held ≥ 10.00]
  S -->|blocked| W[wait a week]
  S -->|clear| P[(SellerPayout)]
  P --> T[transfer_from_platform]
  T -->|ok| L[ledger transfer_out + bank payout]
  T -->|fails twice| M[MoneyRetryRequest]
```

## 6. Implementation Steps
1. Extend onboarding roles; run the MILE and DIST suites.
2. Add models, the weekly task (beat, pinned test) and the retry executor.
3. Write the earnings query and view.
4. Run the checks and update the documents.

## 7. Done when
- [ ] `make lint` is clean. The full suite is green with fakes forced (your `infra/.env` may select real providers): `PROVIDER_EMAIL=fake PROVIDER_PUSH=fake PROVIDER_LLM=fake PROVIDER_OAUTH_GOOGLE=fake PROVIDER_OAUTH_LINKEDIN=fake make test`.
- [ ] `python manage.py makemigrations --check` reports no changes.
- [ ] Shell: after sales of 4,900 and two runs of 100, earnings show gross 5,100, fees 510, net 4,590.
- [ ] The weekly task pays 4,590 once; running it again pays nothing; the payable balance is 0.
- [ ] A balance of 999 is not paid; a seller without an account is not paid and gets one reminder.
- [ ] Two failures create one `MoneyRetryRequest`; confirming it pays.
- [ ] `/api/v1/schema` lists `marketplace_seller_earnings`; `manage.py ledger_check` exits 0.

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/mkt-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] `progress.md` updated
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report

**Files:** `seller_payouts.py`, the Monday beat, `MKT_MIN_PAYOUT_MINOR`, `tests/test_seller_payouts.py`. In MILE: engineers may call `payouts_onboarding` and `payouts_account`; their account kind is `seller`; a bank change is told to them only.

**Interface:** `marketplace_seller_earnings`.

**Choices the feature file leaves open**
- A payout that failed stays one debt: its amount is left out of later weeks until an Admin sends it.
- A payout that is blocked between planning and sending stays `pending`, and the next weekly run tries it again.
- `held_minor` is the seller's share of disputed purchases, also when it was paid out before. `pending_minor` can be negative.
- One seller's error does not stop the others.

**Deviation:** the tests of this feature are written now, as for F01 and F02.

**Checks:** see "Checks of F03 to F13" in `architecture/mkt-module.md`. T-numbers of this feature: T67–T75.
