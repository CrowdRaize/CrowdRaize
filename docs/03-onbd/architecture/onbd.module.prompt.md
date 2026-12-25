# Module: Profile Onboarding & User Verification (ONBD)

## 0. Instructions to the Implementer
All features of this module are implemented and tested. Do not add features. Your job: run a few end-to-end pipeline checks across the features, finalise the architecture file, and write the module report.
Before starting, confirm that every backend feature in `progress.md` is ✅ **and** that the ONBD test README (`tests/README.md`) row is ✅ with its gate met (ONBD-T01 … ONBD-T78 passing). Rows marked FE are the frontend engineer's and are not checked. If anything is missing, stop and report.
The module's tests live in `tests/README.md` (A-33). This file adds only the cross-feature pipeline checks in Section 4.

## 1. Module Overview
ONBD takes a verified-email user to an active, verified member: a role-specific wizard builds the founder, investor or engineer profile (with an optional AI interview and CV import), the user submits a US photo ID and selfie, automated checks sort the case, and a KYC admin approves, rejects or asks for another document. It also provides the US eligibility guard for money endpoints, deletes ID images after account closure, and verifies investors as accredited (Rule 506(c)) through a provider interface with a fake.

### Final public interface
- **HTTP (Core, `/api/v1`)**: `GET|PATCH /onboarding/profile`, `GET /onboarding/state`, `POST /onboarding/steps/{key}/complete`, `POST /onboarding/steps/cv/skip`, `POST /onboarding/interview` (`?stream=1`), `GET /onboarding/interview/current`, `GET /onboarding/interview/{id}`, `POST /onboarding/interview/{id}/finish`, `POST /onboarding/documents`, `POST /onboarding/documents/{id}/complete`, `POST /onboarding/documents/{id}/cv-map`, `GET /onboarding/cv/{id}`, `POST /onboarding/cv/{id}/apply`, `GET /onboarding/preferences`, `POST|GET /onboarding/verification`, `GET /onboarding/eligibility`, `POST|GET /onboarding/accreditation`, `POST /webhooks/accreditation`, `GET /admin/verifications`, `GET /admin/verifications/{id}`, `GET /admin/verifications/{id}/documents/{kind}`, `POST /admin/verifications/{id}/decision`.
- **Python**: `profiles.get_profile/update_profile/validate_fields/completeness/get_investor_preferences/preferences_context`, `wizard.state/complete_step/mark_step`, `kyc.decide/open_queue_count/register_conflict_checker`, `eligibility.check/assert_financial_eligible/require_financial_eligibility/require_accreditation`, `accreditation.current/assert_current/start/apply_webhook`, constants `INDUSTRIES`, `STAGES`, `RISK_APPETITES`, `US_STATES`; providers `identity_check`, `accreditation`.
- **Events**: `profile.updated`, `profile.completed`, `profile.preferences_changed`, `verification.submitted|resubmitted|approved|rejected|document_requested|images_deleted`, `accreditation.verified|rejected|expiring|expired`.
- **Commands and beat**: `purge_kyc_images [--dry-run]`; beat `onboarding.purge_kyc_images`, `onboarding.notify_pending_reviews`, `onboarding.accreditation_expiry`, `onboarding.abandon_stale_interviews`.

### How other modules consume it
PITCH, POC and MKT require `active` (verified) users and read profiles through `profiles.get_profile`. MATCH uses `get_investor_preferences` and the `profile.preferences_changed` event. LEGAL and FUND use `require_accreditation` and `require_financial_eligibility`. MILE, DIST and MKT use `require_financial_eligibility`. ADMN reads `kyc.open_queue_count`, registers a conflict checker, and shows accreditation checks. CNTR/ADMN may use `accounts.register_deactivation_hook` alongside ONBD's retention. The frontend builds against `GET /api/v1/schema`.

## 2. Feature Index

| Order | ID | Feature | Prompt file |
|---|---|---|---|
| 1 | ONBD-F01 | Role profiles and completeness | [features/ONBD-F01-role-profiles-and-completeness.prompt.md](features/ONBD-F01-role-profiles-and-completeness.prompt.md) |
| 2 | ONBD-F02 | Onboarding wizard state and status transitions | [features/ONBD-F02-onboarding-wizard-state-and-status-transitions.prompt.md](features/ONBD-F02-onboarding-wizard-state-and-status-transitions.prompt.md) |
| 3 | ONBD-F03 | AI onboarding interview | [features/ONBD-F03-ai-onboarding-interview.prompt.md](features/ONBD-F03-ai-onboarding-interview.prompt.md) |
| 4 | ONBD-F04 | CV upload and field extraction | [features/ONBD-F04-cv-upload-and-field-extraction.prompt.md](features/ONBD-F04-cv-upload-and-field-extraction.prompt.md) |
| 5 | ONBD-F05 | Investor preferences and change events | [features/ONBD-F05-investor-preferences-and-change-events.prompt.md](features/ONBD-F05-investor-preferences-and-change-events.prompt.md) |
| 6 | ONBD-F06 | Identity verification submission and auto-checks | [features/ONBD-F06-identity-verification-submission-and-auto-checks.prompt.md](features/ONBD-F06-identity-verification-submission-and-auto-checks.prompt.md) |
| 7 | ONBD-F07 | Admin verification console API | [features/ONBD-F07-admin-verification-console-api.prompt.md](features/ONBD-F07-admin-verification-console-api.prompt.md) |
| 8 | ONBD-F08 | US eligibility guard | [features/ONBD-F08-us-eligibility-guard.prompt.md](features/ONBD-F08-us-eligibility-guard.prompt.md) |
| 9 | ONBD-F12 | KYC image retention and deletion | [features/ONBD-F12-kyc-image-retention-and-deletion.prompt.md](features/ONBD-F12-kyc-image-retention-and-deletion.prompt.md) |
| 10 | ONBD-F13 | Accredited-investor verification | [features/ONBD-F13-accredited-investor-verification.prompt.md](features/ONBD-F13-accredited-investor-verification.prompt.md) |
| — | ONBD-F09 | Web onboarding wizard and CV review | frontend engineer (A-31) |
| — | ONBD-F10 | Web AI interview and identity upload | frontend engineer (A-31) |
| — | ONBD-F11 | Web admin verification console | frontend engineer (A-31) |
| — | ONBD-F14 | Web accreditation flow | frontend engineer (A-31) |

## 3. Final Architecture

Update `architecture/onbd-module.md` so every backend node is ✅ and matches the code, then copy its final component and ER diagrams here. The main flows:

```mermaid
sequenceDiagram
  title Flow A: onboarding to active
  participant U as User
  participant W as Wizard / profile
  participant V as Verification
  participant A as KYC admin
  participant S as set_status
  U->>W: PATCH profile, complete steps
  W->>S: pending_onboarding → pending_verification
  U->>V: upload ID + selfie, submit
  V->>V: scan clean, auto-checks → needs_review / auto_passed
  A->>V: approve (document views audited)
  V->>S: pending_verification → active
  S-->>U: verification.approved notification
```

```mermaid
sequenceDiagram
  title Flow B: accreditation
  participant I as Investor
  participant API as Accreditation API
  participant P as Provider (fake)
  I->>API: start (method)
  API->>P: start_check
  P-->>I: redirect
  P->>API: signed webhook (verified)
  API-->>I: verified, valid 90 days, reminder at 14 days
  I->>API: sign / fund → require_accreditation passes
```

## 4. Full-Pipeline Checks

Write these in `apps/core/crowdraise/onboarding/tests/pipeline/`, reusing the README fixtures. Fake providers everywhere except Postgres, Redis, MinIO and ClamAV.

| ID | Scenario | Steps | Expected result |
|---|---|---|---|
| P01 | Founder end to end | Register and verify (AUTH) → fill profile and complete steps → skip CV → upload ID images (real MinIO, fake scanner) → submit → KYC admin approves → user calls a gated endpoint | Statuses `pending_onboarding → pending_verification → active`; `next_step` values at each point; gated endpoint 403 before and 200 after; audit and outbox entries for each step, PII-free |
| P02 | Investor end to end | As P01 with preferences, CV upload and extraction, apply two fields, submit, approve, then accreditation start, webhook, `require_accreditation` on a test view | `profile.preferences_changed` emitted; CV fields saved only after apply; accreditation `verified` with 90-day expiry; test view passes |
| P03 | Reject and resubmit | Reject with a reason → user sees it → upload new documents → submit | `attempt=2`; user `rejected → pending_verification`; approve → `active` |
| P04 | Document request loop | `request_document(["id_back"])` → re-upload → case back in the queue → approve | One case history; superseded document recorded |
| P05 | Zero-retention guard | Run P01 twice: agreement false then true | First: provider never called, `needs_review`; second: provider called once |
| P06 | Retention | Approve a user, deactivate them (AUTH), travel past the retention period, run the purge | Objects deleted from MinIO, `images_deleted_at` set, audit hashes present, `audit.verify()` valid |
| P07 | Eligibility on a money-like view | Non-US user and US user without state on a test view with both permissions | Specific 403 codes; US with state passes |
| P08 | Notifications and live push | Approve a user with a WS client on `user:<built-in function id>` | `notification.created` received within 2 s; email in Mailpit |
| P09 | No sensitive data leaks | After P01–P08: scan logs, outbox payloads, audit rows, notifications | No phone, DOB, CV or interview text, webhook secret, ID image bytes |
| P10 | OpenAPI contract | Fetch `/api/v1/schema`, validate, diff against the frontend spec's ONBD API table (`modules/03-onbd.md` §6 if present in `docs/`) | Valid; differences listed in the report (known: interview `current` endpoint, `preferences`, `eligibility`, document-requested re-upload shape) |
| P11 | Regression | `make test` | All PLAT, AUTH and ONBD tests pass |

## 5. Implementation Steps
1. Write the pipeline checks above, reusing the README fixtures.
2. Run them. For each failure, find the real defect, fix it in the owning feature's code in the smallest way, and add a regression test next to that feature's README tests (ID `ONBD-T79` onward).
3. Re-run until the pipeline checks and the full suite are green.
4. Update `architecture/onbd-module.md` (everything ✅), `progress.md` (module row ✅) and fill the report below.

## 6. Definition of Done
- [ ] Test README gate met (ONBD-T01 … ONBD-T78)
- [ ] Pipeline checks P01–P11 written and passing
- [ ] Full suite for all modules passing
- [ ] Module architecture file shows everything ✅ and matches the code
- [ ] Module Implementation Report (below) filled with real output

## 7. Module Implementation Report (left blank; the Implementer fills this in)
- Final folder structure, configuration and environment variables
- Pipeline check commands and real results
- Integration points with other modules (hooks, resolvers, storage rules and conflict checkers registered)
- How to run, test and extend the module (adding a profile field, an identity provider, an accreditation provider)
- Known limitations and risks (no OCR for scanned CVs, no real identity or accreditation provider, business-day calendar without holidays)
