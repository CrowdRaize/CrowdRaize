# ADMN-F13: Marketplace control

Module: ADMN (Admin Panel & Dispute Resolution)   Order: 13 of 15   Size: S
Depends on: ADMN-F06, MKT-F10   Unlocks: ADMN-F18

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/admn-module.md` (ADMN-A41) and the Implementation Reports of ADMN-F06, ADMN-F08, MKT-F02, MKT-F10 and MKT-F13. Reuse them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All ADMN tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Give Admins with `marketplace` one place for purchase disputes, purchases and reviews (FR14.1.14, UC-A10).

## 2. Context From Earlier Work
- ADMN-F06 dispute lists and ADMN-F08 decisions for subject `purchase`; MKT-F13 `hide_review/restore_review`; MKT-F10 `refund_purchase(cause="admin")`; MKT-F02 listing decisions.
- If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional
1. `GET /admin/marketplace/disputes?status=&cursor=`: purchase disputes with listing, buyer, seller, amount, seller share held, runs and downloads. The workspace and decision are F07's and F08's endpoints; this list links to them.
2. Admins with `marketplace` may open the workspace and decide disputes of subject `purchase` **without** the area `disputes`; no other subject.
3. `GET /admin/marketplace/purchases?q=&status=&cursor=` and `GET /admin/marketplace/purchases/{id}`: ledger entries, runs (status and time only), refund.
4. `POST /admin/marketplace/purchases/{id}/refund {reason}` → `approvals.submit` (action `marketplace_refund`), then `refund_purchase(cause="admin", enforce_policy=False)`.
5. `DELETE /admin/marketplace/reviews/{id}` with `{reason}` → `hide_review`; `POST /admin/marketplace/reviews/{id}/restore {reason}`.
6. Queue `purchase_disputes`.

### Business and validation rules
- An open dispute blocks the direct refund: 409 `dispute_open`.
- With charging off or a free purchase, the refund only ends access.
- "Remove" hides a review; nothing is deleted.
- A review hidden by a moderation case can be restored only through its appeal: 409 `appeal_open`.
- Admins never see run inputs, outputs or the seller's prompt here. The listing review (MKT-F02) shows the prompt, because reviewing it is its purpose.
- `coi.guard` for buyer and seller; reasons 10 to 2,000 characters.

### Non-functional
- Constant query count.

### Out of scope
- Listing decisions (MKT-F02), seller payouts.

## 4. Design
- **Reuse F07 and F08 with a narrower permission**, instead of a second decision path for purchases.

## 5. Architecture Diagrams
```mermaid
flowchart LR
  D[purchase dispute] --> L[marketplace queue] --> W[F07 workspace] --> X[F08 decision]
  X -->|refund| R[refund_purchase]
  X -->|continue| P[seller keeps the money]
  A[Admin] -->|remove| V[hide_review]
```

## 6. Implementation Steps
1. Extend the F07 and F08 permissions for `purchase`.
2. Write the lists, refund and review actions; register the queue.
3. Run the checks and update the documents.

## 7. Done when
- [ ] `make lint` is clean. The full suite is green with fakes forced (your `infra/.env` may select real providers): `PROVIDER_EMAIL=fake PROVIDER_PUSH=fake PROVIDER_LLM=fake PROVIDER_OAUTH_GOOGLE=fake PROVIDER_OAUTH_LINKEDIN=fake make test`.
- [ ] `python manage.py makemigrations --check` reports no changes.
- [ ] Manual check: an Admin with only `marketplace` decides a purchase dispute, and gets 403 on a milestone dispute.
- [ ] A direct refund on a downloaded purchase works once and needs a reason.
- [ ] Hiding a review changes the listing's average; restoring brings it back.
- [ ] `/api/v1/schema` lists `admin_marketplace_disputes`, `admin_marketplace_purchases`, `admin_marketplace_purchase_refund`, `admin_marketplace_review_remove`, `admin_marketplace_review_restore`.

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/admn-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] `progress.md` updated
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report (left blank; the Implementer fills this in)
- Files created/modified (with one-line purpose each)
- Public interface as actually built (signatures/routes), including any deviations from Section 4 and why
- Commands run and real results (`make lint`, `make test` summary line, manual checks)
- Notes for the next engineer: how to call and extend this feature, pitfalls
- Known limitations and follow-ups
