# ONBD-F12: KYC image retention and deletion

Module: ONBD (Profile Onboarding & User Verification)   Order: 9 of 10   Size: S
Depends on: ONBD-F07, PLAT-F20   Unlocks: —

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/onbd-module.md` and the Implementation Reports of ONBD-F06, ONBD-F07, PLAT-F07, PLAT-F12, PLAT-F20 and AUTH-F07. Reuse `storage.delete`, `platform_settings.get`, `audit.record` and the Celery beat setup. Do not duplicate them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All ONBD tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
ID photos and selfies are kept, encrypted, while an account is active. Once an account is closed, they must not live forever: a daily job deletes them after a configurable number of days and leaves only the result, reviewer, timestamps and file hashes in the audit log (spec §6.2 KYC retention, D-27, module rules 14).

## 2. Context From Earlier Work
- ONBD-F06: `VerificationCase` with `documents`, `superseded_documents`, `image_hashes`, `images_deleted_at`, `status`, `decided_at`.
- ONBD-F07: decisions and `decided_at`; the admin document endpoint already answers `410 images_deleted` when `images_deleted_at` is set.
- PLAT-F12: `storage.delete(document)` removes the object, keeps the row and sets `deleted_at`. PLAT-F20: `platform_settings.get("KYC_IMAGE_RETENTION_DAYS_AFTER_CLOSURE")` (int, default 90). PLAT-F07: Celery beat. PLAT-F06: `audit.record`.
- AUTH-F07: deactivation sets `User.status="deactivated"` and `deleted_at`; `accounts.register_status_hook` is available but not needed here (this job reads state, it does not react to events).
- If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional (spec §6.2, D-27, module rule 14)
1. **Closure definition** (an account is "closed" for KYC purposes when either holds):
   - the user's status is `deactivated`; closure time = `User.deleted_at`;
   - the user's status is `rejected`, their latest case is `rejected`, and they have not submitted a new case since: closure time = that case's `decided_at` + 90 days (the resubmission window, fixed by spec §6.2) (A).
   A user who becomes `active` again, or who is `pending_verification`/`pending_onboarding`/`suspended`, is **not** closed. A reactivated account is never purged: the job re-checks the user's status inside the transaction for each user before deleting.
2. **Purge time** = closure time + `KYC_IMAGE_RETENTION_DAYS_AFTER_CLOSURE` days (read from settings on each run, so a change applies to the next run).
3. Service `crowdraise/onboarding/retention.py`: `purge_kyc_images(*, dry_run=False, now=None) -> PurgeReport(users_checked, users_purged, documents_deleted, skipped_not_closed, errors)`.
   For each due user (query cases with `images_deleted_at IS NULL` whose user is closed and past the purge time; batch 100 users, `select_for_update(skip_locked=True)` on the cases):
   1. Re-check closure and status inside the transaction (rule 1); skip if no longer closed.
   2. For every case of that user, collect `documents` ids plus `superseded_documents` ids with kinds `id_front`, `id_back`, `selfie` that are not yet deleted.
   3. Verify the stored hash for each document is present in `image_hashes` (copy from `Document.sha256` into `image_hashes` if somehow missing) **before** deleting the object.
   4. `storage.delete(document)` for each. A failure for one document is logged (`kyc.purge_failed`, document id only), counted in `errors`, and the case is **not** marked deleted (retry next run). Missing objects (already gone) count as deleted.
   5. When every document of a case is deleted: set `images_deleted_at = now`.
   6. Audit once per case: `audit.record(actor=None, action="verification.images_deleted", target_type="verification_case", target_id=case.id, data={"case_id", "user_id", "document_hashes": {document_id: sha256}, "result": case.status, "reviewer_id": case.reviewer_id, "decided_at": iso, "decided_by": ...})` — ids, hashes and timestamps only, no names or emails. Emit event `verification.images_deleted` `{case_id,user_id}` (audit-only event: no notification handler subscribes).
   Dry run: compute and return the report and log what would be deleted; write nothing.
   Idempotent: a second run finds nothing to do.
4. Celery beat task `onboarding.purge_kyc_images` daily at 04:15 UTC (add to the beat schedule); logs `kyc.purge_report` with counts.
5. Management command `python manage.py purge_kyc_images [--dry-run]` calls the same service and prints the report.
6. Also clean the derived data that could identify the images: nothing else is stored from the images (checks hold only results and scores), so no further deletion is required; state this in the report. The `Document` rows stay (`deleted_at` set) so hashes and references remain valid.
7. Users cannot re-download deleted images (`storage` returns `404`/`410` per PLAT-F12 for deleted documents; verify `GET /files/{id}/download` on a deleted document does not return a URL).

### Business and validation rules
- Images are kept while the account is active; deleted after closure + `KYC_IMAGE_RETENTION_DAYS_AFTER_CLOSURE` days (default 90) (module rule 14).
- Closure = deactivation, or rejected with no resubmission for 90 days; reactivated accounts are never purged.
- The result, reviewer, timestamps and SHA-256 hashes stay in the audit log; deletion is audited.
- Deletion runs daily and is idempotent; `--dry-run` writes nothing.

### Non-functional
- One run handles 10,000 users in batches without holding a lock longer than one batch; the job never loads image bytes.

### Out of scope
- Deleting CV files or other documents (not KYC images). Legal holds (open question; not modelled).

## 4. Design
- **Re-check closure inside the lock** so a user reactivated between selection and deletion keeps their images.
- **Hashes copied into the audit entry before deletion** satisfy "only hashes remain" even if the case row is later archived.
- Example audit data:
```json
{"case_id":"c71...","user_id":"a3f...","document_hashes":{"8f1...":"3b7e..."},"result":"approved","reviewer_id":"d90...","decided_at":"2026-09-01T10:00:00Z"}
```

## 5. Architecture Diagrams

```mermaid
flowchart TD
  B[beat 04:15 UTC] --> S[retention.purge_kyc_images]
  S --> Q[cases with images, user closed, past purge time]
  Q --> R{still closed inside lock?}
  R -->|no| SKIP[skip]
  R -->|yes| H[ensure hashes recorded]
  H --> D[storage.delete each image]
  D -->|all ok| M[images_deleted_at + audit + event]
  D -->|failure| RETRY[leave for next run]
```

## 6. Implementation Steps
1. Write the closure and purge-time helpers.
2. Write `purge_kyc_images` with batching, locking, per-case audit and event.
3. Add the beat entry and the management command.
4. Run `make lint` and `make test`; do the manual checks.

## 7. Done when
- [ ] `make lint` clean; `make test` passes.
- [ ] Manual check: for a deactivated user whose `deleted_at` is 100 days ago (set in the shell) with an approved case and three uploaded images, `purge_kyc_images --dry-run` reports 3 documents and changes nothing; the real run deletes the three objects from MinIO, sets `images_deleted_at`, writes one `verification.images_deleted` audit entry with the hashes, and a second run reports zero work.
- [ ] Manual check: a user deactivated 10 days ago is untouched; an `active` user with an old case is untouched; a rejected user with no new case 200 days after the decision is purged.
- [ ] Manual check: `GET /admin/verifications/{id}/documents/id_front` for a purged case returns `410 images_deleted`.

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/onbd-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] `progress.md` updated
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report (left blank; the Implementer fills this in)
- Files created/modified (with one-line purpose each)
- Public interface as actually built (signatures/routes), including any deviations from Section 4 and why
- Commands run and real results (`make lint`, `make test` summary line, manual checks)
- Notes for the next engineer: how to call and extend this feature, pitfalls
- Known limitations and follow-ups
