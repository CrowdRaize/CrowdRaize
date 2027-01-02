# MKT-F05: Portable delivery

Module: MKT (Agentic Marketplace)   Order: 5 of 11   Size: S
Depends on: MKT-F04   Unlocks: MKT-F08

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/mkt-module.md` (MKT-A12) and the Implementation Reports of MKT-F04 and PLAT-F12. Reuse them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All MKT tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Give a buyer a safe, short-lived link to the package they bought, and remember that it was delivered (FR12.1.4, module rule 3).

## 2. Context From Earlier Work
- MKT-F04 `access.require`, `Purchase.listing_version`; MKT-F01 package documents.
- `files.services.presign_download(document, user)`; kind `agent_package`.
- If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional
1. `GET /marketplace/purchases/{id}/download` → `{url, expires_at, filename, sha256, version}`. The link lives at most 300 seconds.
2. The first link sets `first_downloaded_at` and status `delivered`, with an audit row. Later calls only add to `download_count`.
3. The file is the package of the **purchased** version, or of a newer published version when `?version=latest` is given (MKT-A12).

### Business and validation rules
- Buyer only. Refunded, revoked, `pending` or someone else's purchase → 404.
- A hosted listing → 409 `not_portable`.
- A package that is no longer clean → 409 `file_not_available`, and an alert to `marketplace` admins.
- A suspended listing: buyers who already bought it keep downloads (MKT-Q3) unless the Admin's reason is malware, which is handled by marking the file infected.
- Issuing a link counts as a download, because the later transfer cannot be seen. This matters for refunds (F10).

### Non-functional
- Response headers `Cache-Control: no-store`. The link is never logged.

### Out of scope
- Licence keys, automatic updates.

## 4. Design
- **`delivered` is set in a row lock**, so a download and a refund at the same moment cannot both win.

## 5. Architecture Diagrams
```mermaid
flowchart LR
  B[Buyer] --> A[access.require]
  A --> L[lock purchase, mark delivered]
  L --> U[presigned link, 300 s]
```

## 6. Implementation Steps
1. Add the fields and migration.
2. Write the service with the row lock and the view.
3. Run the checks and update the documents.

## 7. Done when
- [ ] `make lint` is clean. The full suite is green with fakes forced (your `infra/.env` may select real providers): `PROVIDER_EMAIL=fake PROVIDER_PUSH=fake PROVIDER_LLM=fake PROVIDER_OAUTH_GOOGLE=fake PROVIDER_OAUTH_LINKEDIN=fake make test`.
- [ ] `python manage.py makemigrations --check` reports no changes.
- [ ] Manual check: the link downloads the file and its sha256 matches; the same link fails after 5 minutes.
- [ ] The first call sets `delivered`; ten more change only the counter.
- [ ] A stranger, a refunded purchase and a hosted listing give 404, 404 and 409.
- [ ] `/api/v1/schema` lists `marketplace_purchase_download`.

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/mkt-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] `progress.md` updated
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report

**Files:** `downloads.py`, notification type `marketplace.package_unavailable`, tests in `tests/test_purchases.py`.

**Interface:** `marketplace_purchase_download`, with `?version=latest` for a newer version.

**Choices the feature file leaves open**
- Handing out the link counts as the download and ends the right to a refund, because the transfer itself can't be seen.
- A package that is missing or not clean gives 409 `file_not_available` and alerts the marketplace Admins once per version.

**Deviation:** the tests of this feature are written now, as for F01 and F02.

**Checks:** see "Checks of F03 to F13" in `architecture/mkt-module.md`. T-numbers of this feature: T33–T36.
