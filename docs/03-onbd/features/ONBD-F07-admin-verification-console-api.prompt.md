# ONBD-F07: Admin verification console API

Module: ONBD (Profile Onboarding & User Verification)   Order: 7 of 10   Size: M
Depends on: ONBD-F06, AUTH-F10   Unlocks: ONBD-F12, PITCH-F01, POC-F03, MKT-F01, ADMN-F01, MOB-F03

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/onbd-module.md` and the Implementation Reports of ONBD-F06, ONBD-F02, AUTH-F07, AUTH-F10, AUTH-F11, PLAT-F12 and PLAT-F16. Reuse `HasAdminPermission`, `accounts.set_status`, `storage.presign_download`, `storage.register_access_rule`, `notify`, `audit.record`, `events.emit`, `wizard.mark_step` and the `VerificationCase` model. Do not duplicate them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All ONBD tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Admins with the KYC permission work through a queue of verification cases: they see the applicant's documents (each view is recorded), the automated check results and the profile, and then approve, reject with a reason, or ask for a new document. Approval opens the platform to the user; rejection tells them why and lets them try again. If nobody decides within 3 business days, the user is told the review is still in progress (spec FR2.1.5, FR14.1.3, UC-A3, §8 M2.7).

## 2. Context From Earlier Work
- ONBD-F06: `VerificationCase` (statuses, `documents`, `superseded_documents`, `checks`, `confidence`, `check_mode`, `queued_at`, `pending_notice_sent_at`, `requested_documents`, `reason`, `reviewer`, `decided_at`), the `maybe_auto_approve(case)` no-op call site, events `verification.submitted|resubmitted`.
- ONBD-F02: `wizard.mark_step(user, key, status)`. ONBD-F01: `profiles.get_profile(user)`.
- AUTH-F10/F11: `HasAdminPermission("kyc")` (role admin, active admin profile, MFA session, `kyc` area; `403 forbidden_role` / `403 mfa_required`). Admins are separate accounts from users.
- AUTH-F07: `accounts.set_status(user, new_status, *, actor, reason=None)`: `pending_verification → active`, `pending_verification → rejected`.
- PLAT-F12: `storage.presign_download(document, user) -> (url, expires_at)` (300 s), `storage.register_access_rule(kind, fn)`.
- PLAT-F16: `notify(user_id, event_type, *, body, payload, path, dedupe_key)`; catalogue has `verification.approved`, `verification.rejected`, `verification.document_requested` (mandatory).
- PLAT-F06: `audit.record(actor, action, target_type, target_id, before, after, reason)`.
- If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional (spec FR2.1.5, FR14.1.3, UC-A3, module rules 9, 10, 12, 15)
1. Queue entry time: set `queued_at = now` whenever a case becomes `auto_passed` or `needs_review` (update ONBD-F06's runner to do this) and clear `pending_notice_sent_at` at that moment.
2. Service `crowdraise/onboarding/kyc.py`:
   - `decide(case_id, *, admin, decision, reason, kinds=None) -> VerificationCase` in one transaction with `select_for_update` on the case:
     - `decision ∈ {approve, reject, request_document}`. `reason` required for all three, 10–500 chars (admin actions need a reason, §5.5; module rule 9) → else `400 validation_error` on `reason`.
     - Case status must be `auto_passed` or `needs_review` → else `409 invalid_case_state` with `details.status`.
     - Conflict of interest (module rule 15, SEC-11): `admin.id == case.user_id` or any registered checker returns true → `403 conflict_of_interest`. Registry `kyc.register_conflict_checker(fn(admin, user) -> bool)`; none registered in ONBD (ADMN adds the "connected account" checker).
     - **approve** → case `approved`, `reviewer`, `decided_at`; `accounts.set_status(user, "active", actor=admin, reason=reason)`; event `verification.approved` `{"case_id","user_id"}`; `notify(user.id, "verification.approved", body="Your identity is verified. Welcome to CrowdRaise.", path="/onboarding/status", dedupe_key=f"verification.approved:{case.id}")`.
     - **reject** → case `rejected`, `reason`; `accounts.set_status(user, "rejected", actor=admin, reason=reason)`; `wizard.mark_step(user, "identity", "pending")`; event `verification.rejected`; `notify(..., "verification.rejected", body=f"We couldn't verify your identity. Reason: {reason} You can upload new documents and try again.", path="/onboarding/status", ...)`.
     - **request_document** → `kinds` required, 1–3 distinct values from `id_front, id_back, selfie` (else `400 validation_error` on `kinds`); case `document_requested`, `requested_documents=kinds`, `reason` = the message to the user; user status stays `pending_verification`; `wizard.mark_step(user, "identity", "pending")`; event `verification.document_requested` `{"case_id","user_id","kinds"}`; `notify(..., "verification.document_requested", body=f"We need another document: {reason}", path="/onboarding/identity", ...)`.
     - Audit `verification.decided` with `before` `{status}`, `after` `{status, decision, kinds?}`, `reason`, target `verification_case`/case id, actor the admin. The reason may be shown to the user, so it must not contain other people's data; it is free text by the admin (A).
   - `maybe_auto_approve(case)` (replace F06's no-op): when `VERIFICATION_AUTO_APPROVE=true` and the case is `auto_passed`, approve with `admin=None` (actor `system`), reason "Automatic approval: all checks passed", skipping the conflict check. Default false (D-8).
   - `open_queue_count() -> int` (cases in `auto_passed`, `needs_review`) for ADMN-F01's overview.
3. Storage access rule: `storage.register_access_rule(kind, fn)` for `id_front`, `id_back`, `selfie`: allowed when the reader is an admin with the `kyc` permission (and an active profile) and the document belongs to a verification case. Admin downloads go only through the audited endpoint below; the generic `/files/{id}/download` must not be used by the admin UI (document this).
4. Endpoints (all `HasAdminPermission("kyc")`, under `/api/v1/admin/`):
   - `GET /verifications?status=&cursor=&limit=` — `status` comma list of case statuses; default `auto_passed,needs_review`. Ordered **oldest `queued_at` first** (queue order) for open statuses, newest `decided_at` first otherwise. Cursor pagination. Item: `{"id","user":{"id","full_name","role","country","state"},"status","attempt","id_document_type","check_mode","confidence","checks_summary":{"pass":n,"fail":n,"uncertain":n},"queued_at","created_at","business_days_waiting"}` (answers FE OQ-FE-43).
   - `GET /verifications/{id}` → `{"id","status","attempt","id_document_type","check_mode","checks","confidence","threshold":<kyc_confidence_threshold as string>,"reason","requested_documents","reviewer":{"id"}|null,"decided_at","queued_at","pending_notice_sent_at","images_deleted_at","documents":{"id_front":{"id","available":bool},...},"applicant":{"id","full_name","role","status","country","state","date_of_birth","profile":{...role fields from profiles.get_profile, without phone}},"cv":{"latest_extraction_status","applied_fields":[names]}|null,"history":[{"id","attempt","status","reason","decided_at"} for the user's earlier cases]}`. Date of birth is shown to KYC admins because the check compares it with the ID (A).
   - `GET /verifications/{id}/documents/{kind}` (`kind ∈ id_front, id_back, selfie`) → `200 {"url","expires_at"}` via `storage.presign_download` (≤ 300 s). Images deleted (`images_deleted_at` set, F12) → `410 images_deleted`. Every call writes audit `verification.document_viewed` `{case_id, kind, document_id}` (actor the admin) before returning the URL (module rule 10).
   - `POST /verifications/{id}/decision` body `{"decision","reason","kinds"?}` → `200` the case detail.
5. Pending-review notice (module rule 12): Celery beat `onboarding.notify_pending_reviews` hourly. For each case in `auto_passed`/`needs_review` with `pending_notice_sent_at` null and `queued_at` older than 3 business days (Monday–Friday in UTC, no holiday calendar (A); helper `business_days_between(a, b)`), `notify(user.id, "verification.review_pending", body="Your verification is taking longer than usual. We haven't forgotten you and will update you soon.", path="/onboarding/status", dedupe_key=f"verification.review_pending:{case.id}:{queued_at.isoformat()}")` and set `pending_notice_sent_at`. Once per queue entry.
6. Add `verification.review_pending` to the PLAT-F16 catalogue: channels `in_app, email`, not mandatory, title "Your verification is still in review". Update the catalogue test's expected list in the same change (this is a planned addition, not a weakened test).
7. Seeder `onboarding.verifications` (depends `onboarding.state`): each active demo user gets one `approved` case (attempt 1, `check_mode=non_ai`, documents left empty `{}` and a note in the seeder that demo cases have no images); `pending@demo.crowdraise.app` gets none. Idempotent.

### Business and validation rules
- Admin with permission `kyc` and an MFA session (`HasAdminPermission`, AUTH-F10/F11).
- Decisions only on `auto_passed` or `needs_review` cases, else `409 invalid_case_state`.
- Approve → user `active`; reject → `rejected` with reason (10–500); request document → `document_requested` with kinds and message; the user re-uploads (F06) and the case returns to the queue.
- Mandatory notifications `verification.approved|rejected|document_requested`.
- Document views use presigned URLs (≤ 300 s) and write audit `verification.document_viewed`.
- An admin cannot decide their own case or a connected user's case (`403 conflict_of_interest`).
- 3 business days without a decision → one "still pending" notice per queue entry.

### Non-functional
- Queue list ≤ 4 queries per page (select_related user, PersonalDetails).
- Decision is idempotency-safe: a second identical decision on an already decided case returns `409 invalid_case_state`, never a double status change.

### Out of scope
- Accreditation admin views (ADMN-F09). Admin overview counts UI (ADMN-F01 reads `open_queue_count`). The web console (frontend engineer, ONBD-F11).

## 4. Design
- **One `decide` service** for all three outcomes keeps locking, audit and notifications uniform; the API view stays thin.
- **Conflict checker registry**: ONBD enforces the self-check now; ADMN plugs in the "connected account" rule without editing ONBD.
- **Audit before returning a document URL**, inside the request transaction, so a URL is never handed out without a record.
- Example:
```json
POST /api/v1/admin/verifications/c71.../decision
{"decision":"request_document","reason":"The back of your licence is blurred. Please upload a sharper photo.","kinds":["id_back"]}
200 {"id":"c71...","status":"document_requested","requested_documents":["id_back"], ...}
```

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant A as Admin (kyc, MFA)
  participant API as Admin KYC API
  participant K as kyc.decide
  participant ST as accounts.set_status
  participant N as notify
  A->>API: GET /admin/verifications (oldest first)
  A->>API: GET /verifications/{id}/documents/id_front
  API->>API: audit verification.document_viewed
  API-->>A: presigned URL (300 s)
  A->>API: POST /verifications/{id}/decision
  API->>K: decide (lock case)
  K->>K: state + conflict checks
  alt approve
    K->>ST: active
  else reject
    K->>ST: rejected
  end
  K->>N: verification.* (mandatory)
  K-->>A: 200 case
```

```mermaid
flowchart LR
  Q[needs_review / auto_passed] -->|3 business days, no decision| PN[verification.review_pending notice once]
  Q -->|approve| AP[approved → user active]
  Q -->|reject| RJ[rejected → user rejected → resubmit new case]
  Q -->|request_document| DR[document_requested → re-upload → back to queue]
```

## 6. Implementation Steps
1. Set `queued_at` in the F06 runner; add `business_days_between`.
2. Write `kyc.decide`, the conflict registry, `maybe_auto_approve` and `open_queue_count`.
3. Register the storage access rules.
4. Write the four admin endpoints with OpenAPI examples (`invalid_case_state`, `conflict_of_interest`, `images_deleted`, `validation_error`).
5. Add the catalogue entry and update the catalogue test's expected list.
6. Add the beat task and the seeder.
7. Run `make lint` and `make test`; do the manual checks.

## 7. Done when
- [ ] Migrations (if any) apply; `make lint` clean; `make test` passes (including the updated PLAT catalogue test).
- [ ] Manual check: with an MFA admin holding `kyc`, the queue lists a `needs_review` case; viewing `id_front` returns a URL and creates one `verification.document_viewed` audit row; approving makes the user `active` and an in-app + email notification appears (Mailpit).
- [ ] Manual check: reject without a reason → 400; reject with a reason → user `rejected`, `GET /onboarding/verification` shows the reason, and the user can submit a new case with `attempt = 2`.
- [ ] Manual check: `request_document` with `kinds=["selfie"]` → user re-uploads only the selfie and the case returns to the queue.
- [ ] Manual check: an admin without `kyc` gets 403; a decision on an approved case returns `409 invalid_case_state`.
- [ ] Manual check (time travel in the shell): a case queued 4 business days ago gets exactly one `verification.review_pending` notification after running the beat task twice.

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
