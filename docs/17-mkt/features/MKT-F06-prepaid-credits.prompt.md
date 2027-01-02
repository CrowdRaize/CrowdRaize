# MKT-F06: Prepaid credits

Module: MKT (Agentic Marketplace)   Order: 6 of 11   Size: M
Depends on: MKT-F04, POC-F11   Unlocks: MKT-F07

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/mkt-module.md` (MKT-A13 to A16) and the Implementation Reports of MKT-F04, POC-F11 (credit spender slot) and FUND-F01. Reuse them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All MKT tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Let users keep a prepaid balance that pays for hosted runs and, when charging is on, for PoC generation. The balance always equals the ledger (FR12.1.4, D-12, module rules 6 and 12).

## 2. Context From Earlier Work
Exists as built:
- Ledger account kind `user_credits`; `ledger.balance`, `ledger.post`.
- `poc.quotas.register_credit_spender(fn(user, kind="poc_spec_generation"|"poc_ai_edit", ref=poc_id), refund=fn)`. POC calls it inside a transaction, only when `CHARGING_ENABLED`. One call is one PoC credit, not an amount of money.

From earlier prompts: MKT-F04 webhook pattern, processing-cost entry.

If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional
1. Model `CreditAccount` (user, currency, unique): a row to lock, with no balance column. Model `CreditTopUp` (user, amount, currency, status `pending|paid|failed|expired|reversed`, request ref, attempt).
2. `POST /marketplace/credits/top-up {amount_minor, currency}` (`Idempotency-Key`) → `{top_up_id, checkout_url}`.
3. Webhook kind `marketplace_credit`: post kind `credit_topup` (new entry kind), key `mkt-credit:{top_up_id}`: `provider_clearing −x`, `user_credits(user) +x`, plus the processing-cost entry as in F04.
4. `GET /marketplace/credits` → `{balances: [{currency, amount_minor, reserved_minor, available_minor}], charging_enabled}` and `GET /marketplace/credits/history?cursor=`.
5. `credits.py`:
   - `available(user, currency)` = ledger balance − reservations.
   - `reserve(user, currency, amount_minor, ref_type, ref_id)`, `capture(reservation, lines)`, `cancel(reservation)`, with a model `CreditReservation` (`held|captured|cancelled`, unique on the ref).
   - all lock the `CreditAccount` row first; `reserve` raises 402 `insufficient_credits` with `available_minor` and `needed_minor`.
6. Register the PoC spender and refund in `ready()`: price per call from `POC_CREDIT_PRICES_MINOR` (default 100 for each kind, MKT-Q2). Spending posts kind `credit_spend` (new entry kind): `user_credits −p`, `platform_fees +p`; the refund posts a `reversal`.

### Business and validation rules
- Top-up from 500 to 100,000 minor units, `USD` only.
- Charging off → 409 `charging_disabled` for top-ups. Existing balances stay visible, and nothing is spent.
- The balance can never go below zero, also under concurrent spending. The only exception is a returned top-up payment: the entry is reversed and the balance may become negative. Then nothing can be reserved until it is positive again.
- The PoC spender runs inside POC's transaction. If that rolls back, the entry must disappear too: post in the same transaction, with no provider call.
- Credits cannot be paid out or transferred.

### Non-functional
- The balance is read from postings, with no cached copy.

### Out of scope
- Running agents (F07), automatic top-up, refunds of unused credits (MKT-Q4).

## 4. Design
- **Reserve, then capture.** A run takes time. Reserving before it is queued stops two runs from spending the same money, and a failed run just cancels.

## 5. Architecture Diagrams
```mermaid
flowchart TD
  T[top-up paid] -->|credit_topup| B[(user_credits)]
  B --> R{available ≥ fee?}
  R -->|no| E[402 insufficient_credits]
  R -->|yes| H[reservation held]
  H -->|success| C[capture: post charge]
  H -->|failure| X[cancel: nothing posted]
  POC[POC AI edit] -->|credit_spend| B
```

## 6. Implementation Steps
1. Add the two entry kinds to `ledger/constants.py` and its migration; update pinned ledger tests.
2. Add the models, `credits.py`, the top-up service and the webhook.
3. Register the PoC spender; run the POC suite.
4. Write the views; run the checks and update the documents.

## 7. Done when
- [ ] `make lint` is clean. The full suite is green with fakes forced (your `infra/.env` may select real providers): `PROVIDER_EMAIL=fake PROVIDER_PUSH=fake PROVIDER_LLM=fake PROVIDER_OAUTH_GOOGLE=fake PROVIDER_OAUTH_LINKEDIN=fake make test`.
- [ ] `python manage.py makemigrations --check` reports no changes.
- [ ] Manual check: top up 2,000 → available 2,000; 499 and 100,001 → 400.
- [ ] Shell: two concurrent reservations of 1,500 on a balance of 2,000 → one succeeds, one gets 402.
- [ ] Shell: a PoC AI edit with charging on lowers the balance by its price; a failed edit gives it back; a rolled-back transaction leaves no entry.
- [ ] Charging off → 409 `charging_disabled`.
- [ ] `/api/v1/schema` lists `marketplace_credits`, `marketplace_credits_history`, `marketplace_credits_top_up`.

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/mkt-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] `progress.md` updated
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report

**Files:** `credits.py`, migration `0006_credits_and_runs.py`, ledger kinds `credit_topup` and `credit_spend`, settings `POC_CREDIT_PRICES_MINOR`, `tests/test_credits.py`.

**Interface:** `marketplace_credits`, `marketplace_credits_history`, `marketplace_credits_top_up`. In code: `credits.reserve`, `capture`, `cancel`, `available`.

**Choices the feature file leaves open**
- The balance is the sum of the postings; only reservations have rows. `CreditAccount` exists to be locked.
- A top-up is 500 to 100,000 minor units. One that is paid after it failed or expired here still counts.
- A PoC refund undoes the user's latest spend of that kind on that PoC.
- PoC prices are 100 each: **the owner has to confirm them.**

**Deviation:** the tests of this feature are written now, as for F01 and F02.

**Checks:** see "Checks of F03 to F13" in `architecture/mkt-module.md`. T-numbers of this feature: T37–T46.
