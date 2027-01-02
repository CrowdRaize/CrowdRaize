# MKT-F08: Reviews

Module: MKT (Agentic Marketplace)   Order: 8 of 11   Size: S
Depends on: MKT-F07, MKT-F05   Unlocks: MKT-F09, ADMN-F04

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/mkt-module.md` (MKT-A22) and the Implementation Reports of MKT-F05 and MKT-F07. Reuse them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All MKT tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Let people who really used an agent rate it, once per purchase (§8 M12.6, module rule 7).

## 2. Context From Earlier Work
- MKT-F04 purchases; `delivered` is set by the first download (F05) or the first successful run (F07).
- MKT-F03 detail with an empty `reviews` page and the rating columns.
- If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional
1. Model `Review` (`module.md` §6) plus `hidden_at`, `hidden_by`, `hidden_reason`.
2. `POST /marketplace/listings/{id}/reviews {purchase_id, rating, text}`, `PATCH /marketplace/reviews/{id}`, `GET /marketplace/listings/{id}/reviews?cursor=`.
3. `ratings.recompute(listing)` after every create, edit, hide and restore, with the listing row locked: average of visible reviews to 2 places, and the count.
4. The F03 detail shows the first page of reviews: rating, text, date, "edited", the reviewer's display name.

### Business and validation rules
- Buyer of that purchase, purchase `delivered` and not refunded; otherwise 403 `review_not_allowed`.
- One review per purchase: 409 `already_reviewed`. Rating is a whole number from 1 to 5; text up to 2,000 characters, shown as plain text.
- Only the author edits. `edited_at` is set when something changed. A hidden review cannot be edited: 409 `review_hidden`.
- A later refund leaves the review in place.
- Sellers cannot review their own listing (they cannot buy it) and cannot delete reviews.

### Non-functional
- Averages are recomputed from rows, never adjusted by a difference.

### Out of scope
- Seller replies, hiding by an Admin (F13), reporting (ADMN-F04).

## 4. Design
- **Eligibility reads `Purchase.status`** only. F05 and F07 own the meaning of "delivered".

## 5. Architecture Diagrams
```mermaid
flowchart LR
  P[purchase delivered] --> R[review 1 to 5]
  R --> L[lock listing] --> A[recompute average and count]
```

## 6. Implementation Steps
1. Add the model and migration, then services and `ratings.py`.
2. Write the views and fill the detail's review page.
3. Run the checks and update the documents.

## 7. Done when
- [ ] `make lint` is clean. The full suite is green with fakes forced (your `infra/.env` may select real providers): `PROVIDER_EMAIL=fake PROVIDER_PUSH=fake PROVIDER_LLM=fake PROVIDER_OAUTH_GOOGLE=fake PROVIDER_OAUTH_LINKEDIN=fake make test`.
- [ ] `python manage.py makemigrations --check` reports no changes.
- [ ] Manual check: a buyer who never downloaded → 403 `review_not_allowed`; after a download → 201; again → 409.
- [ ] Ratings 5, 4 and 4 give 4.33 and a count of 3; editing a 4 to a 1 gives 3.33.
- [ ] `/api/v1/schema` lists `marketplace_review_create`, `marketplace_review_update`, `marketplace_reviews`.

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/mkt-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] `progress.md` updated
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report

**Files:** `reviews.py`, migration `0007_trust_and_payouts.py` (also F09, F10 and F13), `tests/test_reviews.py`.

**Interface:** `marketplace_reviews`, `marketplace_review_create`, `marketplace_review_update`. The detail (F03) holds the first page. A purchase in `marketplace_purchases` has `review_id`.

**Choices the feature file leaves open**
- The function is `reviews.recompute(listing_id)`, not in a file of its own.
- A rating of `4.0` or `"4"` is refused; only whole JSON numbers count.
- Saving without a change does not set `edited_at`.
- The author is shown by full name, as sellers are. **Owner decision:** whether that should be shortened.

**Deviation:** the tests of this feature are written now, as for F01 and F02.

**Checks:** see "Checks of F03 to F13" in `architecture/mkt-module.md`. T-numbers of this feature: T61–T66.
