# MKT-F04: Purchase and My agents

Module: MKT (Agentic Marketplace)   Order: 4 of 11   Size: M
Depends on: MKT-F03, FUND-F05, ONBD-F08   Unlocks: MKT-F05, MKT-F06

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/mkt-module.md` (MKT-A6 to A11) and the Implementation Reports of MKT-F03, FUND-F05 (webhook pipeline), DIST-F05 (a second webhook kind, retry dispatch) and ONBD-F08. Reuse them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All MKT tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
A user buys an agent, optionally for one of their startups. The verified payment, and nothing else, gives access and splits the money between the seller and the platform (FR12.1.3, UIFR9.3, module rules 4, 10 and 11).

## 2. Context From Earlier Work
Exists as built:
- `provider().create_payment_request(...)` with method `card` or `ach_debit` (only kind `funding` is limited to ACH), `estimate_processing_cost`, `payments.webhooks.register_kind`, `HandlerResult`, `payment.event_unapplied`.
- `ledger.post`, account kinds `marketplace_payable`, `platform_fees`, `processing_costs`, `provider_clearing`; owner types `user`, `platform`, `purchase`; entry kind `payment_in`, `reversal`, `adjustment`.
- `onboarding.eligibility.assert_financial_eligible(user)` checks country and state only, not accreditation.
- Setting `CHARGING_ENABLED` through `platform.settings.get`.
- Notification type `purchase.completed`; throttle `PaymentUserThrottle`.

From earlier prompts: MKT-F02 `AgentListingVersion`, MKT-F03 viewer block.

If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional
1. Model `Purchase` (`module.md` §6) plus `listing_version` as a foreign key, `fee_minor`, `payment_request_ref`, `charge_id`, `attempt`, `charged` (false in the pilot), `paid_at`, `access_revoked_at`. Partial unique on `(buyer, listing, startup)` while not `refunded`.
2. `POST /marketplace/listings/{id}/buy {startup_id?}` with `Idempotency-Key`:
   - charging on and price above 0 → `pending` purchase and a checkout link: `{purchase_id, checkout_url}`.
   - charging off, or price 0 → purchase `paid` at once with amount 0 and `checkout_url: null`.
3. Webhook kind `marketplace_purchase`: check id, current request, amount and currency; then in one transaction post the ledger, set `paid`, set `refundable_until` = paid + 14 days, emit `purchase.completed {purchase_id, listing_id, seller_id}` and notify buyer and seller.
4. Ledger entry, kind `payment_in`, ref `("purchase", id)`, key `mkt-buy:{purchase_id}`:
   `provider_clearing(platform) −x`, `marketplace_payable(seller) +(x − fee)`, `platform_fees(platform) +fee`, with fee = 10% of x rounded half up.
   A second entry, kind `adjustment`, key `mkt-buy-cost:{purchase_id}`, records the processing cost the platform absorbs: `platform_fees −cost`, `processing_costs +cost` (MKT-A8).
5. A free purchase posts nothing.
6. `failed` or an expired request → the purchase stays `pending`; buying again reuses the row with a new attempt. Beat `marketplace.expire_pending` closes `pending` purchases older than 7 days as `expired` (added status).
7. `returned` (ACH return or card dispute lost): reverse both entries, set `refunded`, revoke access, tell the buyer.
8. `GET /marketplace/purchases?startup_id=&cursor=`: My agents.
9. `access.require(user, purchase_id) -> Purchase`: the buyer, `paid|delivered`, not revoked; anything else → 404. F05, F07 and F10 use it.

### Business and validation rules
- Any active role may buy. Own listing → 409 `own_listing`. Listing not on sale → 404. `startup_id` must be owned by the buyer, else 404.
- Already owned for the same startup → 409 `already_purchased`.
- The purchase is tied to the version on sale at checkout, and the amount is fixed then.
- A payment that doesn't match goes to `payment.event_unapplied`. A late payment for an `expired` purchase is unmatched money too.
- Turning charging on or off affects only new purchases.

### Non-functional
- A replayed webhook changes nothing. No card or bank data is stored or logged.

### Out of scope
- Downloads (F05), credits (F06), runs (F07), refunds on request (F10). PayPal (MKT-Q1).

## 4. Design
- **Access follows the webhook, not the redirect.** The success page only shows "processing" until then.
- **The buyer pays the listed price.** The processing cost comes out of the platform's fee, which is why a minimum price exists (MKT-A5, A8).

## 5. Architecture Diagrams
```mermaid
sequenceDiagram
  participant B as Buyer
  participant M as marketplace
  participant P as provider
  participant L as ledger
  B->>M: buy
  alt charging off or price 0
    M-->>B: purchase paid, no checkout
  else
    M->>P: payment request
    M-->>B: checkout link
    P-->>M: payment verified
    M->>L: payable + fee, processing cost
    M-->>B: purchase.completed
  end
```

## 6. Implementation Steps
1. Add the model and migration, then `access.py`.
2. Write `buy`, the webhook handler and ledger posting.
3. Write the purchases list, the expiry task (beat, pinned test) and viewer fields of F03.
4. Run the checks and update the documents.

## 7. Done when
- [ ] `make lint` is clean. The full suite is green with fakes forced (your `infra/.env` may select real providers): `PROVIDER_EMAIL=fake PROVIDER_PUSH=fake PROVIDER_LLM=fake PROVIDER_OAUTH_GOOGLE=fake PROVIDER_OAUTH_LINKEDIN=fake make test`.
- [ ] `python manage.py makemigrations --check` reports no changes.
- [ ] Manual check with charging on: buy a 4,900-cent agent; `simulate_success` → `paid`; seller payable 4,410 and fee 490 before the cost entry.
- [ ] Replaying the webhook adds nothing; a wrong amount creates one `UnmatchedPayment`.
- [ ] With charging off, buying returns `checkout_url: null`, status `paid`, and no ledger entry.
- [ ] Buying one's own listing → 409; another user's purchase id → 404.
- [ ] `manage.py ledger_check` exits 0. `/api/v1/schema` lists `marketplace_buy` and `marketplace_purchases`.

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/mkt-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] `progress.md` updated
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report

**Files:** `buying.py`, `access.py`, migration `0004_buying.py`, the payment kind in `apps.py`, the daily beat `marketplace.expire_pending`, `tests/test_purchases.py`.

**Interface:** `marketplace_buy`, `marketplace_purchases`. `access.require(user, purchase_id, lock=)` is the only check of who may use a purchase.

**Choices the feature file leaves open**
- Access starts with the verified webhook, never with the browser coming back.
- A late success after the purchase expired, or a second payment, goes to the unmatched queue instead of giving access twice.
- A returned payment reverses both entries (sale and processing cost) and ends the access.
- A founder can buy the same agent once for each startup.

**Deviation:** the tests of this feature are written now, as for F01 and F02.

**Checks:** see "Checks of F03 to F13" in `architecture/mkt-module.md`. T-numbers of this feature: T21–T32.
