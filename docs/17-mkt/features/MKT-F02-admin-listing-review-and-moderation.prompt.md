# MKT-F02: Admin listing review and moderation

Module: MKT (Agentic Marketplace)   Order: 2 of 11   Size: S
Depends on: MKT-F01   Unlocks: MKT-F03

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/mkt-module.md` (MKT-A2, A4) and the Implementation Reports of MKT-F01 and AUTH-F10 (admin areas). Reuse them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All MKT tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
An Admin approves, rejects or suspends listings, so nothing reaches buyers unreviewed (§8 M12.1).

## 2. Context From Earlier Work
- MKT-F01: listing states, `AgentListingVersion`.
- `HasAdminPermission("marketplace")`, `audit.record`, `notify`, notification type `marketplace.listing_decision`, `alerts.notify_admins`.
- If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional
1. `GET /admin/marketplace/listings?status=&cursor=` (default `pending_review`, oldest first) and `GET /admin/marketplace/listings/{id}` with the full content, the previous published version for comparison, the seller and the scan result of the package.
2. `POST /admin/marketplace/listings/{id}/decision {decision: approve|reject|suspend|reinstate, reason}` with `Idempotency-Key`.
3. `services.decide(listing, decision, *, actor, reason)`:
   - approve: create the next `AgentListingVersion`, point `published_version` at it, status `published`.
   - reject: status `rejected`, keep any earlier published version on sale.
   - suspend: status `suspended`; hidden from buyers, runs and downloads of new purchases blocked.
   - reinstate: `suspended → published` with the same version.
4. `counts() -> {pending_review, suspended}` for ADMN-F01.
5. Event `marketplace.listing_decision {listing_id, decision, version}` and a notification to the seller.

### Business and validation rules
- A reason of 10 to 2,000 characters is required for reject and suspend.
- Approve and reject need `pending_review`; suspend needs `published`; reinstate needs `suspended`. Otherwise 409 `invalid_status_transition`.
- Approve re-checks that the package is still clean and the seller still active.
- The seller sees the reason; buyers never do. When a rejected edit has an earlier version on sale, the detail shows both facts to the seller.
- Admins without `marketplace` → 403 `forbidden_role`.

### Non-functional
- Decision and audit row commit together.

### Out of scope
- Refunds and marketplace figures (ADMN-F13), user reports (ADMN-F04).

## 4. Design
- **`published_version` is separate from `status`.** A listing can be under review and on sale at the same time; one status field alone cannot say that.

## 5. Architecture Diagrams
```mermaid
sequenceDiagram
  participant S as Seller
  participant A as Admin
  participant M as marketplace
  S->>M: submit
  A->>M: open the queue, compare versions
  A->>M: approve
  M->>M: new immutable version, audit
  M-->>S: marketplace.listing_decision
```

## 6. Implementation Steps
1. Write `decide` and `counts`.
2. Write the admin views and serializers.
3. Run the checks and update the documents.

## 7. Done when
- [ ] `make lint` is clean. The full suite is green with fakes forced (your `infra/.env` may select real providers): `PROVIDER_EMAIL=fake PROVIDER_PUSH=fake PROVIDER_LLM=fake PROVIDER_OAUTH_GOOGLE=fake PROVIDER_OAUTH_LINKEDIN=fake make test`.
- [ ] `python manage.py makemigrations --check` reports no changes.
- [ ] Manual check: approve → version 1 is on sale; edit, submit, reject → version 1 is still on sale and the seller sees the reason.
- [ ] Approve a second edit → version 2 is on sale and version 1 is unchanged in the database.
- [ ] Suspend hides the listing; reinstate brings it back.
- [ ] Every decision has an audit row with actor and reason.
- [ ] `/api/v1/schema` lists `admin_marketplace_listings`, `admin_marketplace_listing_detail`, `admin_marketplace_listing_decision`.

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/mkt-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] `progress.md` updated
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report (left blank; the Implementer fills this in)
- Files created/modified (with one-line purpose each)
- Public interface as actually built (signatures/routes), including any deviations from Section 4 and why
- Commands run and real results (`make lint`, `make test` summary line, manual checks)
- Notes for the next engineer: how to call and extend this feature, pitfalls
- Known limitations and follow-ups
