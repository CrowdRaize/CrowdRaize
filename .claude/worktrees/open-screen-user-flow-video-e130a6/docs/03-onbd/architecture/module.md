# Module 03 ONBD: Profile Onboarding & User Verification

Build order: **03** of 19  ·  Code: `ONBD`  ·  Features: 14  ·  Spec source: M2 (FE-1–FE-5; FR2.1.1–2.1.5; BO-1; USE-1; SEC-2; LI-3, LI-5); FR14.1.3, UC-A3 [ADM]; §6.2 KYC retention [ST]; M2.9 accreditation, LI-9, D-36 [US]

Status: feature prompt files generated (Phase 2 and 3). 4 feature(s) marked (FE) are built by the frontend engineer from the frontend spec and get no Implementer prompt file; the backend features provide every API they need.

## 1. Purpose

Guide every new user through a role-specific onboarding wizard (with an optional AI interview and CV import) that builds a complete founder, investor or engineer profile, then verify their identity so the platform access gate opens only for verified people.

## 2. Scope

- Founder, investor and engineer profiles with completeness % (FR2.1.2, LI-3).
- Role-specific step wizard gating platform access (FR2.1.1).
- AI conversational interview that suggests profile fields (BO-1).
- CV upload (PDF/DOCX ≤10 MB), extraction and field-by-field acceptance (FR2.1.3).
- Investor preference persistence and change events (FR2.1.4).
- Identity verification with ID front/back + selfie, automated pre-checks, admin review (FR2.1.5, SEC-2, D-8).
- Admin verification console.
- Country and state capture; financial actions limited to US residents (LI-5).
- Web onboarding wizard, interview chat, CV review, ID upload, admin console UI.
- Admin request-new-document decision and pending-review notice (FR14.1.3).
- KYC image retention and deletion after account closure; no ID images to AI without a zero-retention agreement (§6.2, D-27).
- Accredited-investor verification (Reg D 506(c)) through an `AccreditationProvider` (fake now, D-36); signing and funding blocked without a current verification (LI-9).

### Not in scope

- Match scoring (MATCH consumes `profile.preferences_changed`).
- Mobile UI (MOB).
- A real vision/face-match provider (behind `IdentityCheckProvider`, fake now, A-11).

## 3. Dependencies

| Module | What this module uses from it |
|---|---|
| 01 PLAT (Platform Foundation) | files, scanning, LLM gateway, audit, notifications, web shell |
| 02 AUTH (Authentication & Authorization) | users, status machine, permissions, next_step resolver |

Used by: PITCH, POC, MATCH, LEGAL, FUND, MILE, DIST, MKT, ADMN, MOB

## 4. User stories

- As a new founder, I complete basics, background and skills, startup history, optional CV and ID verification, and see my progress.
- As a new investor, I complete basics, background, preferences (industries, stages, ticket range, currency, risk appetite), optional CV and ID verification.
- As a new engineer, I complete basics, background and ID verification.
- As a user, I can chat with an AI interviewer that fills my profile for me to review before saving, and I can resume later.
- As a user, I upload my CV and accept or edit each suggested field.
- As an admin, I review verification cases with the documents and approve or reject with a reason.
- As a rejected user, I see the reason and resubmit.

## 5. Features

Ordered so each feature depends only on earlier features (in this module or in earlier modules).

| # | ID | Feature | Size | Depends on | Spec |
|---|---|---|---|---|---|
| 1 | ONBD-F01 | Role profiles and completeness | M | AUTH-F04 | FR2.1.2, LI-3, §7 |
| 2 | ONBD-F02 | Onboarding wizard state and status transitions | M | ONBD-F01 | FR2.1.1 |
| 3 | ONBD-F03 | AI onboarding interview | M | ONBD-F02, PLAT-F14 | BO-1 |
| 4 | ONBD-F04 | CV upload and field extraction | M | ONBD-F02, PLAT-F12, PLAT-F14 | FR2.1.3 |
| 5 | ONBD-F05 | Investor preferences and change events | S | ONBD-F01 | FR2.1.4 |
| 6 | ONBD-F06 | Identity verification submission and auto-checks | M | ONBD-F02, PLAT-F12 | FR2.1.5, SEC-2, D-8 |
| 7 | ONBD-F07 | Admin verification console API | M | ONBD-F06, AUTH-F10 | FR2.1.5, §8 M2.7 |
| 8 | ONBD-F08 | US eligibility guard | S | ONBD-F01 | LI-5 |
| 9 | ONBD-F09 | Web onboarding wizard and CV review (FE) | M | ONBD-F05, ONBD-F04, AUTH-F09 | §12 Onboarding, USE-1 |
| 10 | ONBD-F10 | Web AI interview and identity upload (FE) | M | ONBD-F09, ONBD-F03, ONBD-F06 | §12 Onboarding |
| 11 | ONBD-F11 | Web admin verification console (FE) | S | ONBD-F07, ONBD-F10, AUTH-F12 | §12 Admin |
| 12 | ONBD-F12 | KYC image retention and deletion | S | ONBD-F07, PLAT-F20 | §6.2 KYC retention, D-27 |
| 13 | ONBD-F13 | Accredited-investor verification | M | ONBD-F08, PLAT-F09, PLAT-F20 | §8 M2.9, LI-9, §1.4, D-36 |
| 14 | ONBD-F14 | Web accreditation flow (FE) | S | ONBD-F13, ONBD-F10 | §8 M2.9, §12 |

### ONBD-F01: Role profiles and completeness  (M)

- **Description:** Founder, investor and engineer profile models with validation, `GET/PATCH /onboarding/profile` and the completeness calculator.
- **Inputs:** `PATCH` partial profile JSON for the caller's role.
- **Outputs:** `{role, profile, completeness_pct, missing_fields[]}`.
- **Key rules:**
  - Only the caller's own profile; role-specific schema; unknown fields → `400 validation_error`.
  - `INDUSTRIES` is a fixed list (fintech, healthtech, edtech, agritech, ecommerce, logistics, saas, ai_ml, cleantech, media, gaming, proptech, other).
  - Emits `profile.updated`; emits `profile.completed` the first time completeness reaches 100.
- **Depends on:** AUTH-F04  ·  **Unlocks:** ONBD-F02, ONBD-F05, ONBD-F08
- **Spec:** FR2.1.2, LI-3, §7
- **Prompt file (Phase 2):** `features/ONBD-F01-role-profiles-and-completeness.prompt.md`

### ONBD-F02: Onboarding wizard state and status transitions  (M)

- **Description:** Per-role steps, step completion and skip, progress, and the `next_step` resolver for `/auth/me`; moves the account to `pending_verification`.
- **Inputs:** `POST /onboarding/steps/{key}/complete`.
- **Outputs:** `GET /onboarding/state` → `{steps[{key,status}], current_step, progress_pct}`.
- **Key rules:**
  - A step completes only if its required fields validate (`400 step_incomplete` with `details.missing`).
  - Steps can be revisited; completing out of order is allowed except `identity` must be last.
  - Registers `next_step` resolver: first incomplete step key or `await_verification`.
- **Depends on:** ONBD-F01  ·  **Unlocks:** ONBD-F03, ONBD-F04, ONBD-F06
- **Spec:** FR2.1.1
- **Prompt file (Phase 2):** `features/ONBD-F02-onboarding-wizard-state-and-status-transitions.prompt.md`

### ONBD-F03: AI onboarding interview  (M)

- **Description:** Resumable chat where the AI asks structured questions for the caller's role and extracts profile fields into a schema as suggestions.
- **Inputs:** `POST /onboarding/interview {interview_id?, message}`.
- **Outputs:** `{interview_id, reply, suggested_fields, done}` (reply streamed via SSE variant `?stream=1`).
- **Key rules:**
  - Uses task `onboarding_interview` (Sonnet); schema `profile_suggestion.<role>.json`.
  - Max 40 turns per interview; message ≤2,000 chars.
  - Suggestions stored in `extracted_fields`; applying them goes through `PATCH /onboarding/profile`.
  - Reply is labelled AI-generated.
- **Depends on:** ONBD-F02, PLAT-F14  ·  **Unlocks:** ONBD-F10
- **Spec:** BO-1
- **Prompt file (Phase 2):** `features/ONBD-F03-ai-onboarding-interview.prompt.md`

### ONBD-F04: CV upload and field extraction  (M)

- **Description:** Presign and complete CV uploads, extract text from PDF (pypdf) and DOCX (python-docx), map to profile fields with the LLM, and apply accepted fields.
- **Inputs:** CV document id; `POST /onboarding/cv/{id}/apply {accepted: {field: value}}`.
- **Outputs:** `CVExtraction` with `suggested_fields` and a diff `{field: {current, suggested}}`.
- **Key rules:**
  - Kind `cv`, PDF/DOCX, ≤10 MB.
  - Extraction runs as a Job after scan is clean.
  - Text >40k chars truncated with a note.
  - Apply validates like `PATCH /onboarding/profile`.
- **Depends on:** ONBD-F02, PLAT-F12, PLAT-F14  ·  **Unlocks:** ONBD-F09
- **Spec:** FR2.1.3
- **Prompt file (Phase 2):** `features/ONBD-F04-cv-upload-and-field-extraction.prompt.md`

### ONBD-F05: Investor preferences and change events  (S)

- **Description:** Persist investor preferences as a distinct sub-resource and emit `profile.preferences_changed` whenever industries, stages, ticket range, currency or risk appetite changes.
- **Inputs:** Preference fields in profile PATCH.
- **Outputs:** Event payload `{user_id, changed_fields}`; `profiles.get_investor_preferences(user)`.
- **Key rules:**
  - Event emitted only when a value actually changes.
  - Founder profile changes to industry-relevant fields emit `profile.updated` only.
- **Depends on:** ONBD-F01  ·  **Unlocks:** ONBD-F09, MATCH-F01
- **Spec:** FR2.1.4
- **Prompt file (Phase 2):** `features/ONBD-F05-investor-preferences-and-change-events.prompt.md`

### ONBD-F06: Identity verification submission and auto-checks  (M)

- **Description:** Submit ID front/back and selfie, run automated checks through `IdentityCheckProvider` (fake now) and set `auto_passed` or `needs_review`.
- **Inputs:** `POST /onboarding/verification {id_front, id_back, selfie}` (document ids).
- **Outputs:** `VerificationCase {status, checks, attempt}`; `GET` returns the latest case and reason if rejected.
- **Key rules:**
  - Documents must belong to the caller, be the right kind and clean (`400 document_not_ready`).
  - Checks: doc_type, legibility, name_match vs full_name, dob_match vs basics, face_match.
  - Provider failure → `needs_review` (never blocks submission).
  - Completes the `identity` step; emits `verification.submitted`.
  - Provider selection honours the zero-retention rule; confidence threshold from settings.
  - Accepted documents: US driver's licence, state ID or passport.
- **Depends on:** ONBD-F02, PLAT-F12  ·  **Unlocks:** ONBD-F07, ONBD-F10
- **Spec:** FR2.1.5, SEC-2, D-8
- **Prompt file (Phase 2):** `features/ONBD-F06-identity-verification-submission-and-auto-checks.prompt.md`

### ONBD-F07: Admin verification console API  (M)

- **Description:** Admin queue, case detail, audited presigned document viewing, and approve/reject decisions that drive account status and notifications. Decisions: approve, reject or request a new document.
- **Inputs:** `POST /admin/verifications/{id}/decision {decision: approve|reject, reason?}`.
- **Outputs:** Updated case; user status `active` or `rejected`.
- **Key rules:**
  - Admin with permission `kyc` (`HasAdminPermission`, AUTH-F10).
  - Decision only on `auto_passed` or `needs_review` cases → else `409 invalid_case_state`.
  - Approve → `accounts.set_status(active)`; reject → `rejected` with reason.
  - Mandatory notification `verification.approved` / `verification.rejected`.
  - Adds `request_document` and the 3-business-day pending notice (beat task); permission `kyc`; registers nothing in the Admin overview yet (ADMN-F01 reads the queue count).
- **Depends on:** ONBD-F06, AUTH-F10  ·  **Unlocks:** ONBD-F11, ONBD-F12, PITCH-F01, POC-F03, MKT-F01, ADMN-F01, MOB-F03
- **Spec:** FR2.1.5, §8 M2.7
- **Prompt file (Phase 2):** `features/ONBD-F07-admin-verification-console-api.prompt.md`

### ONBD-F08: US eligibility guard  (S)

- **Description:** A DRF permission and helper that block financial actions for users whose country is not supported, with a clear message.
- **Inputs:** User country, `FINANCIAL_SUPPORTED_COUNTRIES`.
- **Outputs:** `403 country_not_supported` with `details.country` and a human message.
- **Key rules:**
  - Applied by FUND, MILE, DIST and MKT on every money endpoint.
  - Users with no country → `403 country_required`.
  - `FINANCIAL_SUPPORTED_COUNTRIES=US` (A-15); state is required for US users.
- **Depends on:** ONBD-F01  ·  **Unlocks:** ONBD-F13, FUND-F04, MILE-F04, MKT-F04
- **Spec:** LI-5
- **Prompt file (Phase 2):** `features/ONBD-F08-us-eligibility-guard.prompt.md`

### ONBD-F09: Web onboarding wizard and CV review (FE)  (M)

- **Description:** Step rail with progress and completeness, role-specific forms, CV upload with a field-by-field accept/edit diff.
- **Inputs:** Onboarding APIs.
- **Outputs:** Routes `/onboarding`, `/onboarding/:step`, `/profile`.
- **Key rules:**
  - Completeness prompt banner when <100% (LI-3).
  - Every step form validates client-side with the same limits as the API.
- **Depends on:** ONBD-F05, ONBD-F04, AUTH-F09  ·  **Unlocks:** ONBD-F10
- **Spec:** §12 Onboarding, USE-1
- **Owner:** frontend engineer (frontend spec). No Implementer prompt file.

### ONBD-F10: Web AI interview and identity upload (FE)  (M)

- **Description:** Interview chat with streaming replies and a suggestions panel, ID front/back/selfie upload with scan status, verification status page with rejection reason and resubmit.
- **Inputs:** Interview, documents, verification APIs.
- **Outputs:** Routes `/onboarding/interview`, `/onboarding/identity`, `/onboarding/status`.
- **Key rules:**
  - AI label on every interview reply.
  - Shows `pending scan`, `infected` and `ready` states for each upload.
- **Depends on:** ONBD-F09, ONBD-F03, ONBD-F06  ·  **Unlocks:** ONBD-F11, ONBD-F14, PITCH-F09
- **Spec:** §12 Onboarding
- **Owner:** frontend engineer (frontend spec). No Implementer prompt file.

### ONBD-F11: Web admin verification console (FE)  (S)

- **Description:** Admin queue table with filters, case detail with document viewer and checks, and a decision dialog with required reason on reject. Lives inside the Admin Panel shell (KYC nav item) and adds the request-document dialog.
- **Inputs:** Admin verification APIs.
- **Outputs:** Routes `/admin/verifications`, `/admin/verifications/:id`.
- **Key rules:**
  - Visible only to admins; non-admins hitting the route see 404 page.
- **Depends on:** ONBD-F07, ONBD-F10, AUTH-F12  ·  **Unlocks:** ADMN-F16
- **Spec:** §12 Admin
- **Owner:** frontend engineer (frontend spec). No Implementer prompt file.

### ONBD-F12: KYC image retention and deletion  (S)

- **Description:** Daily job that finds closed accounts past the retention period, deletes their ID and selfie objects from S3, records hashes and `images_deleted_at`, and writes an audit entry.
- **Inputs:** Daily beat task.
- **Outputs:** Deleted objects; audit `verification.images_deleted`.
- **Key rules:**
  - Closure definition per module rules; reactivated accounts are never purged.
  - Idempotent; dry-run mode for the management command `purge_kyc_images --dry-run`.
- **Depends on:** ONBD-F07, PLAT-F20  ·  **Unlocks:** —
- **Spec:** §6.2 KYC retention, D-27
- **Prompt file (Phase 2):** `features/ONBD-F12-kyc-image-retention-and-deletion.prompt.md`

### ONBD-F13: Accredited-investor verification  (M)

- **Description:** `AccreditationProvider` interface with a fake (methods, redirect, signed webhook), `AccreditationCheck` lifecycle, expiry and reminder tasks, and the `require_accreditation` permission.
- **Inputs:** `POST /onboarding/accreditation`; provider webhook.
- **Outputs:** Check `verified|rejected|expired`; events `accreditation.*`.
- **Key rules:**
  - Rules per module rules; the fake supports pass, fail and delayed results.
  - Only the result, method, expiry and optional letter are stored.
- **Depends on:** ONBD-F08, PLAT-F09, PLAT-F20  ·  **Unlocks:** ONBD-F14, LEGAL-F08, FUND-F04, ADMN-F09
- **Spec:** §8 M2.9, LI-9, §1.4, D-36
- **Prompt file (Phase 2):** `features/ONBD-F13-accredited-investor-verification.prompt.md`

### ONBD-F14: Web accreditation flow (FE)  (S)

- **Description:** Investor accreditation page: method picker, hand-off to the provider, status and expiry, renewal prompt, and the blocking message on sign/fund screens.
- **Inputs:** Accreditation API.
- **Outputs:** Route `/onboarding/accreditation`; `AccreditationRequired` banner component.
- **Key rules:**
  - Explains that self-certification is not accepted (Reg D 506(c)).
  - Status refreshes on return from the provider.
- **Depends on:** ONBD-F13, ONBD-F10  ·  **Unlocks:** FUND-F10
- **Spec:** §8 M2.9, §12
- **Owner:** frontend engineer (frontend spec). No Implementer prompt file.

## 6. Data entities

| Entity | Fields | Notes |
|---|---|---|
| FounderProfile | user (1:1), headline (≤120), background (≤2000), skills[] (≤30 × ≤40 chars), education[{institution, degree, year}], startup_history[{name, role, years, outcome}], links{linkedin, website, github}, completeness_pct | §7 |
| InvestorProfile | user (1:1), background, investor_type {angel, vc, corporate, other}, industries[] (from INDUSTRIES list), stages[] ⊆ {idea, mvp, early_revenue, growth}, ticket_min_minor, ticket_max_minor, currency, risk_appetite {low, medium, high}, portfolio_history[{company, year, amount_minor, currency}], completeness_pct | §7 |
| EngineerProfile | user (1:1), headline, background, skills[], links, completeness_pct | A: engineer needs a minimal profile. |
| OnboardingState | user (1:1), role, steps[{key, status}], current_step, completed_at | Wizard progress. |
| OnboardingInterview | id, user, turns[{role, content, ts}], extracted_fields{}, status {active, completed, abandoned} | §7 |
| CVExtraction | id, document, user, raw_text, suggested_fields{}, accepted_fields{}, status {pending, extracted, failed, applied} | §7 |
| VerificationCase | id, user, attempt:int, status {submitted, auto_passed, needs_review, document_requested, approved, rejected}, documents{id_front, id_back, selfie}, checks{doc_type, legibility, name_match, dob_match, face_match: {result, score}}, reason, reviewer, decided_at, requested_documents[], images_deleted_at, image_hashes{} | §7 |
| AccreditationCheck | id, investor, provider, method {income, net_worth, professional_licence, entity, third_party_letter}, status {pending, verified, rejected, expired}, verified_at, expires_at, provider_ref, letter_document (Document nullable) | §7 [US]; underlying financial documents stay with the provider. |

### Relationships

```mermaid
erDiagram
  USER ||--o| FOUNDER_PROFILE : "has"
  USER ||--o| INVESTOR_PROFILE : "has"
  USER ||--o| ENGINEER_PROFILE : "has"
  USER ||--|| ONBOARDING_STATE : "tracks"
  USER ||--o{ ONBOARDING_INTERVIEW : "chats"
  USER ||--o{ CV_EXTRACTION : "uploads"
  CV_EXTRACTION }o--|| DOCUMENT : "reads"
  USER ||--o{ VERIFICATION_CASE : "submits"
  VERIFICATION_CASE }o--o{ DOCUMENT : "uses"
```

## 7. Business rules

1. Steps — founder: `basics, background, startup_history, cv, identity`; investor: `basics, background, preferences, cv, identity`; engineer: `basics, background, identity`. `cv` is optional (can be skipped); all others are required.
2. `basics` = full_name, country (must be `US` for financial actions), state (USPS code), phone (E.164, optional), date_of_birth (≥18 years old).
3. Completing all required steps except `identity` moves status `pending_onboarding → pending_verification`; approval of verification moves it to `active`.
4. Completeness % = filled weighted fields / total weight, per-role weights defined in `profiles/completeness.py`; shown on profile and returned by `/onboarding/profile` (LI-3).
5. Investor ticket range: `0 < ticket_min ≤ ticket_max`, one currency; `industries` 1–10 values; `stages` 1–4 values.
6. AI interview and CV suggestions are never saved without an explicit user accept (`PATCH` with accepted fields).
7. CV: only `scan_status=clean` documents are extracted; extraction failure → `status=failed` and UI falls back to manual entry.
8. Verification: requires clean id_front, id_back and selfie documents; one open case at a time (`409 verification_already_open`). Automated checks with all results `pass` and score ≥ `kyc_confidence_threshold` (setting, default 0.85) → `auto_passed`, which still requires admin approval unless `VERIFICATION_AUTO_APPROVE=true` (default false, D-8). Anything else → `needs_review`.
9. Rejection requires a reason (10–500 chars). Rejected users may resubmit; `attempt` increments.
10. Admin document views use presigned URLs (≤300 s) and write an audit entry `verification.document_viewed`.
11. Financial eligibility: `country ∈ FINANCIAL_SUPPORTED_COUNTRIES` (A-15), else financial endpoints return `403 country_not_supported`.
12. Request document: admin decision `request_document {kinds[], message}` → `document_requested`; the user uploads the requested kinds and the case returns to the queue as `needs_review`. A case with no admin decision after 3 business days tells the user the review is still pending (once).
13. KYC images and AI: an `IdentityCheckProvider` that sends images to an AI or vision model is usable only while `KYC_AI_ZERO_RETENTION_AGREEMENT=true`; otherwise only non-AI checks run and uncertain cases go to `needs_review`.
14. KYC retention: images are kept while the account is active; after closure (deactivation, or rejected with no resubmission for 90 days) they are deleted after `KYC_IMAGE_RETENTION_DAYS_AFTER_CLOSURE` days; result, reviewer, timestamps and SHA-256 hashes stay in the audit log.
15. Admins cannot decide their own verification case (`403 conflict_of_interest`).
16. Identity documents are US government photo IDs (driver's licence, state ID or passport) plus a selfie.
17. Accreditation: investor starts a check by one method; the result arrives by verified provider webhook (signature, 5-minute window, dedupe); a verification is valid `accreditation_valid_days` (90) and must be current at signing and funding; reminder 14 days before expiry (`accreditation.expiring`); self-certification is never accepted; admins cannot mark anyone accredited (`403`).
18. `eligibility.require_accreditation` (DRF permission) returns `403 accreditation_required` for an investor without a current verified check; used by LEGAL send and FUND funding.

## 8. Draft public interface

Routes are under `/api/v1` unless they start with `/health`, `/internal`, `/ws` or `/v1` (AI service). Conventions are in `02-implementer-instructions.md`.

- `GET /onboarding/state`, `POST /onboarding/steps/{key}/complete`, `POST /onboarding/steps/cv/skip`
- `GET /onboarding/profile`, `PATCH /onboarding/profile`
- `POST /onboarding/interview` (start/turn), `GET /onboarding/interview/{id}`
- `POST /onboarding/documents` (presign), `POST /onboarding/documents/{id}/complete`, `POST /onboarding/documents/{id}/cv-map`, `GET /onboarding/cv/{id}`, `POST /onboarding/cv/{id}/apply`
- `POST /onboarding/verification`, `GET /onboarding/verification`
- `GET /admin/verifications?status=`, `GET /admin/verifications/{id}`, `GET /admin/verifications/{id}/documents/{kind}`, `POST /admin/verifications/{id}/decision {decision: approve|reject|request_document, reason, kinds[]?}`
- Python: `profiles.get_investor_preferences(user)`, `eligibility.require_financial_eligibility` (DRF permission), `profiles.completeness(user)`
- Events: `profile.completed`, `profile.updated`, `profile.preferences_changed`, `verification.submitted`, `verification.approved`, `verification.rejected`, `verification.document_requested`, `verification.images_deleted` (audit only)
- `POST /onboarding/accreditation {method}` → `{redirect_url}`, `GET /onboarding/accreditation`, `POST /webhooks/accreditation`
- Python: `eligibility.require_accreditation`, `accreditation.current(user)`
- Events: `accreditation.verified`, `accreditation.rejected`, `accreditation.expiring`

## 9. Acceptance criteria

- [ ] A new founder and a new investor each complete onboarding and reach `pending_verification`.
- [ ] CV fields are suggested and each can be accepted or edited; nothing is saved without acceptance.
- [ ] An admin approves (user becomes `active`) or rejects with a reason; the rejected user sees it and can resubmit.
- [ ] Gated endpoints unlock only after approval.
- [ ] An infected upload is rejected and the user is told.
- [ ] A user cannot read another user's documents (404).
- [ ] An admin can send a case back for a new document and it returns to the queue after upload.
- [ ] A closed account's ID images are deleted after the retention period; hashes remain in the audit log.
- [ ] With no zero-retention agreement set, no ID image is sent to any AI provider (test on the provider registry).
- [ ] An investor without a current verified accreditation gets `403 accreditation_required` on sign and fund; an expired verification blocks new signatures until renewed.

## 10. Assumptions that apply

See `00-overview.md` §3: A-11, A-15. Rules in this file marked "(A)" are module-level assumptions filling a gap in the spec.
