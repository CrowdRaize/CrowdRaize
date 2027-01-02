# MKT-F10: Marketplace refunds

Module: MKT (Agentic Marketplace)   Order: 10 of 11   Size: S
Depends on: MKT-F09   Unlocks: MKT-F11, MKT-F13, ADMN-F13

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/mkt-module.md` (MKT-A27, A28) and the Implementation Reports of MKT-F09, DIST-F05 (refund ref types) and FUND-F09. Reuse them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All MKT tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Give buyers their money back within 14 days when they never used the agent, reverse the split exactly and end their access (§8 M12.8, module rule 9).

## 2. Context From Earlier Work
- `provider().refund(payment_request_id, amount_minor, currency, source_financial_account_id=None, transfer_group, reason, idempotency_key)`.
- `ledger.reverse(entry, idempotency_key=, reason=)`; `refund` answers `succeeded` or `failed` at once. The `refund.` webhook type belongs to FUND, which ignores refunds it doesn't know.
- From DIST-F05: `refunds.register_refund_owner(fn)` for refund webhooks of other modules.
- MKT-F04 entry `mkt-buy:{purchase_id}`, `refundable_until`; F05 `first_downloaded_at`; F07 runs.
- If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional
1. `POST /marketplace/purchases/{id}/refund {reason}` with `Idempotency-Key`, buyer only.
2. `refunds.refund_purchase(purchase, *, cause, actor, reason, enforce_policy=True) -> MarketplaceRefund`. `cause` is `buyer_request|dispute|admin`. F13 and ADMN-F13 call it with `enforce_policy=False`.
3. Model `MarketplaceRefund` (purchase, amount, status `pending|succeeded|failed`, cause, provider_ref, attempts, key_version, last_error; one non-failed row per purchase).
4. Order of steps: lock the purchase, check, revoke access and create the row (one transaction) → provider refund with key `mkt-refund:{refund_id}` → on success reverse the purchase entry and set `refunded` (one transaction).
5. Failure: one automatic retry, then `request_retry("refund", "marketplace_refund", id, ...)`, with the executor registered for that ref type. Register a refund owner for late webhooks: complete a `pending` row once; `failed` starts the retry path; a failure reported after success only alerts admins. Access stays revoked meanwhile, and the buyer sees "refund in progress".
6. A free purchase: no provider call and no entry; access ends and status becomes `refunded`.
7. Event `purchase.refunded`, notifications to buyer and seller (new type `purchase.refunded`, in-app and email).

### Business and validation rules
- Policy: before `refundable_until`; portable never downloaded; hosted with no successful run and none active. Otherwise 409 `refund_not_allowed` with `{reason: window|downloaded|used|active_run}`.
- The refund is the full price. The platform returns its 10% fee; the processing cost stays with the platform.
- If the seller was already paid, the reversal makes their payable balance negative, and later earnings cover it (`module.md` F10).
- Run fees and credits are not refunded.
- An open purchase dispute → 409 `dispute_open` for the buyer's own request.

### Non-functional
- A download and a refund at the same time: exactly one succeeds (both lock the purchase).

### Out of scope
- Partial refunds, refunding credits.

## 4. Design
- **Revoke first, refund second.** Otherwise a buyer could download while the refund is running.
- **One function for all three causes**, so ledger effects are the same whoever decides.

## 5. Architecture Diagrams
```mermaid
sequenceDiagram
  participant B as Buyer
  participant M as marketplace
  participant P as provider
  participant L as ledger
  B->>M: refund
  M->>M: lock, check policy, revoke access
  M->>P: refund full price
  P-->>M: succeeded
  M->>L: reverse the purchase entry
  M-->>B: purchase.refunded
```

## 6. Implementation Steps
1. Add the model, catalogue type (pinned test) and migration.
2. Write `refund_purchase`, the retry executor and the view.
3. Run the checks and update the documents.

## 7. Done when
- [ ] `make lint` is clean. The full suite is green with fakes forced (your `infra/.env` may select real providers): `PROVIDER_EMAIL=fake PROVIDER_PUSH=fake PROVIDER_LLM=fake PROVIDER_OAUTH_GOOGLE=fake PROVIDER_OAUTH_LINKEDIN=fake make test`.
- [ ] `python manage.py makemigrations --check` reports no changes.
- [ ] Manual check: refund an unused purchase → `refunded`, seller payable and fee back to their old values, download → 404.
- [ ] After a download, or on day 15 → 409 `refund_not_allowed` with the reason.
- [ ] Shell: refund after the seller was paid → payable is −4,410; the next sale reduces the debt.
- [ ] Two provider failures → one `MoneyRetryRequest`; confirming refunds once.
- [ ] `/api/v1/schema` lists `marketplace_purchase_refund`.

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/mkt-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] `progress.md` updated
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report

**Files:** `refunds.py`, notification type `purchase.refunded`, `tests/test_refunds.py`.

**Interface:** `marketplace_purchase_refund`; for other modules `marketplace.refund_purchase(...)`. Don't call it inside a transaction.

**Choices the feature file leaves open**
- Asking again returns the refund that exists. The buyer sees `pending` also when it waits for an Admin, because the money is still owed.
- If the buyer's bank takes the payment back while a refund waits, the refund ends without paying a second time.
- The daily beat picks up refunds whose worker died.

**Deviation:** the tests of this feature are written now, as for F01 and F02.

**Checks:** see "Checks of F03 to F13" in `architecture/mkt-module.md`. T-numbers of this feature: T76–T83.
