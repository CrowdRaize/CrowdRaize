# MKT-F03: Browse, search, filter and detail

Module: MKT (Agentic Marketplace)   Order: 3 of 11   Size: M
Depends on: MKT-F02   Unlocks: MKT-F04

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/mkt-module.md` (MKT-A2, A5) and the Implementation Reports of MKT-F02 and MATCH (search and pagination patterns). Reuse them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All MKT tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Let signed-in users find an agent by text, category, price, rating and delivery, and see everything they need before buying (FR12.1.2 and 12.1.3, UIFR9.1 and 9.2).

## 2. Context From Earlier Work
- MKT-F02: `published_version`. `CursorPagination`, `GlobalUserThrottle`.
- Postgres full-text search as used by MATCH; reuse its approach and extensions.
- `public_config.register_public_feature` for the charging switch shown to the frontend.
- If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional
1. `GET /marketplace/listings?q=&category=&price_min=&price_max=&min_rating=&delivery=&sort=&cursor=` returns cards: id, title, category, delivery, price, per-run fee, rating average and count, run count, seller display name.
2. Sorts: `rating` (average, then count), `price_asc`, `price_desc`, `newest`, `popular` (run count). With `q` and no sort, relevance.
3. `GET /marketplace/listings/{id}`: the published version's description, both schemas, samples with short-lived image links, prices, seller profile (name, headline, listing count), rating and run count, an empty `reviews` page until F08, and `viewer {owns, purchase_id, can_buy, reason}`.
4. While `CHARGING_ENABLED` is false, prices carry `display: "free during the pilot"` beside the real numbers.

### Business and validation rules
- Only listings with a `published_version`, not `suspended` and not `unpublished`, whose seller is active. Everything else → 404.
- All content comes from the published version, never from the pending edit.
- `q` up to 100 characters. `price_min > price_max`, an unknown category or an unknown sort → 400.
- The hosted `system_prompt`, tool settings and package link are never returned.
- Any active role may browse.

### Non-functional
- p95 under 300 ms with 10,000 listings; index the search vector and each sort. Sort order is stable (id as the last key).

### Out of scope
- Recommendations, public pages without sign-in.

## 4. Design
- **Search columns live on the listing** (`search_vector`, `price_minor`, `category`), copied from the version on approval, so a query needs no JSON access.

## 5. Architecture Diagrams
```mermaid
flowchart LR
  Q[filters + q] --> S[published listings only]
  S --> R[sort + cursor]
  R --> C[cards]
  C --> D[detail from published_version]
```

## 6. Implementation Steps
1. Add search columns, indexes and the copy step in `decide(approve)`.
2. Write filters, sorts, serializers and views.
3. Run the checks and update the documents.

## 7. Done when
- [ ] `make lint` is clean. The full suite is green with fakes forced (your `infra/.env` may select real providers): `PROVIDER_EMAIL=fake PROVIDER_PUSH=fake PROVIDER_LLM=fake PROVIDER_OAUTH_GOOGLE=fake PROVIDER_OAUTH_LINKEDIN=fake make test`.
- [ ] `python manage.py makemigrations --check` reports no changes.
- [ ] Manual check: each filter and each sort returns the expected order on ten seeded listings; paging twice repeats nothing.
- [ ] A listing with a pending edit shows the old text.
- [ ] The JSON of the detail contains no `system_prompt`.
- [ ] With charging off, prices show "free during the pilot".
- [ ] `/api/v1/schema` lists `marketplace_listings` and `marketplace_listing_detail`.

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/mkt-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] `progress.md` updated
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report

**Files** (in `apps/core/crowdraise/marketplace/`): `browse.py` (search, filters, sort, cursor, detail, `viewer`), migration `0005_backfill_live_fields.py`, `tests/test_browse.py`.

**Interface:** `marketplace_listings`, `marketplace_listing_detail`. `browse.on_sale()` and `browse.get_on_sale(id)` are the only definition of "on sale"; use them, don't filter by status.

**Choices the feature file leaves open**
- Search reads the version on sale, never the seller's unpublished edit. The fields it needs are copied to the listing at approval.
- `viewer` says what the signed-in user can do and why not, so the web app doesn't repeat the rules.
- The detail never contains the system prompt, the package or an Admin's reason.

**Deviation:** the tests of this feature are written now, as for F01 and F02.

**Checks:** see "Checks of F03 to F13" in `architecture/mkt-module.md`. T-numbers of this feature: T15–T20.
