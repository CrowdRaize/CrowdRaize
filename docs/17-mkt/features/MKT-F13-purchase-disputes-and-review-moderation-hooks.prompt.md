# MKT-F13: Purchase disputes and review moderation hooks

Module: MKT (Agentic Marketplace)   Order: 11 of 11   Size: S
Depends on: MKT-F10, CNTR-F05   Unlocks: ADMN-F06

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/mkt-module.md` (MKT-A29 to A32) and the Implementation Reports of MKT-F10, CNTR-F05 (`disputes/registry.py`, `disputes/api`), DIST-F04 (`payout_holds`) and MKT-F08. Reuse them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All MKT tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Let a buyer dispute a purchase, keep the seller's share of it aside until an Admin decides, and give ADMN functions to apply that decision and to hide a review (§8 M12.6, M12.8, FR14.1.14, module rule 13).

## 2. Context From Earlier Work
Exists as built:
- `disputes.register_subject(type, resolve=, freeze=)`; `purchase` is a legal subject type; `Dispute.purchase_id`.
- `POST /disputes` allows only founders and investors. `GET /disputes/{id}` serves its two parties and admins.
- Dispute outcomes in code: `full_release, partial_release, refund, extension, continue, terminate`.

From earlier prompts: DIST-F04 `payout_holds.create/release` with scope `seller_payout`; MKT-F09 `held_minor`; MKT-F10 `refund_purchase`; MKT-F08 `ratings.recompute`.

If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional
1. Register subject `purchase`:
   - `resolve(purchase_id, user)`: the buyer only (a seller cannot raise one); `contract=None`, `freezes_contract=False`, other party = the seller, frozen amount = the seller's share of the purchase, window = `dispute_window_days` (14) from `paid_at`.
   - `freeze(dispute)`: `payout_holds.create(scope="seller_payout", target_id=purchase_id, source="dispute", dispute_id=...)`.
2. Let any active user raise a `purchase` dispute through `POST /disputes`; other subject types keep today's roles. Make sure an engineer can read a dispute as its other party.
3. `marketplace.decide_purchase_dispute(dispute, *, outcome, actor, reason) -> PurchaseDecision`:
   - `refund` → `refund_purchase(cause="dispute", enforce_policy=False)`, then release the hold.
   - `continue` → release the hold; the seller keeps the money.
   - any other outcome → 422 `outcome_not_supported`.
4. Model `PurchaseDecision` (dispute_id unique, purchase, outcome, status `applied|pending`), so a repeat returns the first result and a different outcome → 409 `already_decided`.
5. `marketplace.hide_review(review, *, actor, reason)` and `restore_review(...)`: reason 10 to 500 characters, audit, recompute the rating, tell the author on hide.
6. `marketplace.review_for_report(user, review_id)`: the review if that user can see it, for ADMN-F04.

### Business and validation rules
- One open dispute per purchase: 409 `dispute_already_open`. Check it in `resolve`, because `raise_` checks duplicates only for subjects that freeze the contract.
- This is the first subject with `contract=None`: check the raise, detail and notification paths with it. Notify Admins with `marketplace` as well as `disputes`. A refunded purchase cannot be disputed: 409 `purchase_refunded`.
- The hold takes the seller's share of that purchase out of the weekly payout. If the share was already paid out, `held_minor` still counts it, so later earnings are kept back up to that amount.
- A free purchase can be disputed (frozen amount 0); a refund then only ends access.
- When the refund is still waiting for the provider, the decision is `pending` and the function raises `OutcomePending`, as MILE's does, so ADMN handles both the same way. Emit `dispute.outcome_applied {dispute_id}` when the refund completes and `dispute.outcome_failed {dispute_id, error}` when the retry request is created; ADMN-F08 subscribes.
- ADMN sets the dispute status; this module never does.

### Non-functional
- Every function is safe to call twice.

### Out of scope
- Deadlines, evidence and the Admin decision itself (ADMN-F06 to F08); report cases (ADMN-F04).

## 4. Design
- **Reuse the hold table and the refund function.** This feature adds a subject and three thin services, with no new money path.

## 5. Architecture Diagrams
```mermaid
flowchart TD
  B[Buyer raises purchase dispute] --> H[(seller_payout hold)]
  H --> W[weekly payout leaves that share out]
  B --> A[ADMN decision]
  A -->|refund| R[refund_purchase] --> X[hold released]
  A -->|continue| X
  ADM[ADMN moderation] --> V[hide_review] --> K[rating recomputed]
```

## 6. Implementation Steps
1. Register the subject and extend the raise permission; run the CNTR suite.
2. Write the decision service with its idempotency row.
3. Write the review functions and exports in `marketplace/__init__.py`.
4. Run the checks and update the documents.

## 7. Done when
- [ ] `make lint` is clean. The full suite is green with fakes forced (your `infra/.env` may select real providers): `PROVIDER_EMAIL=fake PROVIDER_PUSH=fake PROVIDER_LLM=fake PROVIDER_OAUTH_GOOGLE=fake PROVIDER_OAUTH_LINKEDIN=fake make test`.
- [ ] `python manage.py makemigrations --check` reports no changes.
- [ ] Manual check: an engineer who bought an agent raises a dispute → 201; the seller's `held_minor` rises; a second dispute → 409.
- [ ] Shell: decide `refund` twice → one refund, and access is gone; `continue` afterwards → 409 `already_decided`.
- [ ] Shell: `continue` releases the hold, and the next weekly run pays the share.
- [ ] Shell: hiding a 1-star review raises the average; restoring brings it back.
- [ ] A founder's contract dispute still works, and an engineer's contract dispute is still refused.

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/mkt-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] `progress.md` updated
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report

**Files:** `decisions.py`, `hide` and `restore` in `reviews.py`, the exports in `marketplace/__init__.py`, `tests/test_disputes.py`. In CNTR: any active user may raise a dispute about a purchase, and the `marketplace` Admins are told too.

**Interface for ADMN:** `marketplace.decide_purchase_dispute`, `hide_review`, `restore_review`, `review_for_report`.

**Choices the feature file leaves open**
- The dispute's own status is left to ADMN.
- While the refund waits for the provider the call raises `OutcomePending`. Then `dispute.outcome_applied` or `dispute.outcome_failed` follows.
- A decision needs a reason of 10 to 2,000 characters, because it also closes the payout hold.
- `tests/test_contracts_f05.py` expected `purchase` to be unavailable; it now expects 404 for an id that is no purchase.

**Deviation:** the tests of this feature are written now, as for F01 and F02.

**Checks:** see "Checks of F03 to F13" in `architecture/mkt-module.md`. T-numbers of this feature: T84–T92.
