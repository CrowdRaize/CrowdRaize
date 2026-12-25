# ONBD-F06: Identity verification submission and auto-checks

Module: ONBD (Profile Onboarding & User Verification)   Order: 6 of 10   Size: M
Depends on: ONBD-F02, PLAT-F12   Unlocks: ONBD-F07

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/onbd-module.md` and the Implementation Reports of ONBD-F01, ONBD-F02, ONBD-F04, PLAT-F09, PLAT-F12, PLAT-F20 and AUTH-F07. Reuse `storage.require_clean`, `storage.read_bytes`, `providers.register/get`, `platform_settings.get`, `wizard.mark_step`, `accounts.set_status`, `audit.record` and `events.emit`. Do not duplicate them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All ONBD tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Every user proves who they are before the platform opens: they upload a US government photo ID (front and back) and a selfie. Automated checks run first and sort each case into `auto_passed` or `needs_review`; a human admin always makes the final decision (ONBD-F07) unless auto-approval is switched on later. ID images go to an AI or vision service only when a zero-retention agreement is recorded (spec FR2.1.5, SEC-2, D-8, §6.2).

## 2. Context From Earlier Work
- PLAT-F12: `Document` kinds `id_front`, `id_back`, `selfie` (JPEG/PNG ≤ 8 MB), `sha256`, `scan_status`; `storage.read_bytes(document)` (clean only); upload through `POST /api/v1/onboarding/documents` (ONBD-F04 wrapper).
- PLAT-F09: `providers.register(name, interface, real, fake, timeout_s)`, `providers.get(name)`, `ProviderError`, `ProviderUnavailable`, `providers.testing.override`.
- PLAT-F20: settings `kyc_confidence_threshold` (Decimal, default 0.85), `KYC_AI_ZERO_RETENTION_AGREEMENT` (bool, default false).
- ONBD-F01: `PersonalDetails.date_of_birth`, `User.full_name`. ONBD-F02: `wizard.mark_step(user, "identity", status)`, required steps.
- AUTH-F07: `accounts.set_status(user, new_status, *, actor, reason=None)`; `rejected → pending_verification` is allowed.
- If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional (spec FR2.1.5, SEC-2, D-8, §6.2, module rules 8, 13, 16)
1. Model `VerificationCase(BaseModel)`:

   | Field | Type | Notes |
   |---|---|---|
   | user | FK User PROTECT | |
   | attempt | PositiveSmallIntegerField | 1 for the first case, +1 per new case after a rejection |
   | status | choices `submitted, auto_passed, needs_review, document_requested, approved, rejected` | |
   | id_document_type | choices `drivers_licence, state_id, passport` | declared by the user |
   | documents | JSONField `{"id_front": uuid, "id_back": uuid, "selfie": uuid}` | current documents |
   | superseded_documents | JSONField list default [] | ids replaced after a document request (kept for retention, F12) |
   | image_hashes | JSONField `{document_id: sha256}` | every document ever attached |
   | checks | JSONField | `{check: {"result": "pass"\|"fail"\|"uncertain", "score": float 0–1 \| null}}` |
   | confidence | DecimalField(4,3) null | minimum score over checks that have one |
   | check_mode | choices `ai_provider, non_ai` | which path ran (rule 13) |
   | reason | TextField blank | rejection reason or document-request message (F07) |
   | requested_documents | JSONField list default [] | F07 |
   | reviewer | FK User null | F07 |
   | queued_at | DateTimeField null | when it last entered the admin queue (F07 uses it for the 3-business-day notice) |
   | pending_notice_sent_at, decided_at, images_deleted_at | DateTimeField null | F07 / F12 |

   Partial unique constraint: at most one case per user with status in `submitted, auto_passed, needs_review, document_requested` ("open").
2. Provider `identity_check` (`crowdraise/onboarding/identity/`), registered with `real=None` (no real adapter yet, A-11) and the fake:
   ```python
   class IdentityCheckProvider(Protocol):
       sends_images_to_ai: bool        # True if images leave CrowdRaise for an AI/vision model
       def check(self, *, id_front: bytes, id_back: bytes, selfie: bytes,
                 document_type: str, full_name: str, date_of_birth: date) -> CheckResult: ...
   @dataclass
   class CheckResult:
       checks: dict[str, CheckOutcome]   # keys: doc_type, legibility, name_match, dob_match, face_match
   ```
   `FakeIdentityCheck`: `sends_images_to_ai = True` (so the zero-retention guard is exercised), deterministic: every check `pass` with score `0.95`, unless scripted via `FakeIdentityCheck.script(CheckResult | Exception)`; records `calls` (without image bytes, only their lengths and sha256).
3. Non-AI checks `identity/non_ai.py` (always available, used when the provider may not be called):
   - `doc_type`: `pass` (score null) when the user declared a type and both ID images are JPEG/PNG whose long-side / short-side ratio is between 1.3 and 1.8 (ID cards and passport pages both fall in this range), else `uncertain`.
   - `legibility`: `pass` when each image is at least 1000×600 px (shorter side ≥ 600) and not blank (Pillow: grayscale standard deviation ≥ 10), else `fail` with score null. Use Pillow (add it; name it in the report).
   - `name_match`, `dob_match`, `face_match`: `uncertain` (they need reading the document or comparing faces, which this path cannot do).
   So the non-AI path never auto-passes; it always ends `needs_review` (module rule 13).
4. Which path runs (`identity/runner.py`, `run_checks(case)`):
   - If `providers.get("identity_check").sends_images_to_ai` is true **and** `platform_settings.get("KYC_AI_ZERO_RETENTION_AGREEMENT")` is false → do **not** call the provider; run non-AI checks; `check_mode=non_ai`.
   - Else call the provider with the image bytes (`storage.read_bytes`), the declared type, `full_name` and decrypted `date_of_birth`; `check_mode=ai_provider`.
   - Provider `ProviderError`, `ProviderUnavailable`, timeout or `ProviderNotConfigured` → fall back to non-AI checks (never block the submission), log WARNING `kyc.provider_failed` with the case id.
   - Outcome: all five checks `pass` **and** every score present ≥ `kyc_confidence_threshold` → `auto_passed`; anything else → `needs_review`. `confidence` = minimum score present (null if none).
   - `VERIFICATION_AUTO_APPROVE` (env, default `false`, D-8): when true and the case is `auto_passed`, approve immediately through the same service F07 will expose. **In this feature only record the flag**: leave a call site `maybe_auto_approve(case)` that is a no-op until ONBD-F07 implements approval.
   - The checks run asynchronously in Celery task `onboarding.run_identity_checks(case_id)` scheduled on commit; until it finishes the case is `submitted`. The task is idempotent (does nothing unless status is `submitted`). Budget: if the provider is an AI provider, its cost belongs to the `essential` class (PLAT-F21); record this in the report for when a real adapter is added.
5. Endpoints under `/api/v1/onboarding/` (roles founder/investor/engineer; non-active users allowed):
   - `POST /verification` body `{"id_document_type": "drivers_licence"|"state_id"|"passport", "id_front": uuid, "id_back": uuid, "selfie": uuid}`.
     - Each document: owned by the caller (`404 not_found` otherwise), the matching kind (`400 validation_error` on that field), `scan_status=clean` (`400 document_not_ready` with `details.fields` naming each document and its `scan_status`), not already used by another case (`400 validation_error`). For a passport, `id_back` is the signature page (A).
     - Caller status: `active` → `409 already_verified`; `pending_onboarding` → `409 onboarding_incomplete` with `details.missing_steps`; `pending_verification` or `rejected` → allowed. An open case exists → `409 verification_already_open` with `details.case_id`, **except** when that case is `document_requested` (rule below).
     - New case (no open case): `attempt` = previous max + 1; `status=submitted`; `image_hashes` from the documents' `sha256`; if the user is `rejected`, `accounts.set_status(user, "pending_verification", actor=user, reason="verification resubmitted")`; `wizard.mark_step(user, "identity", "completed")`; emit `verification.submitted` `{"case_id","user_id","attempt"}`; audit `verification.submitted` (ids only); schedule the checks. Response `201` case.
     - Re-upload for a `document_requested` case (answers FE open question OQ-FE-42): the body must contain new document ids for every kind in `requested_documents` (missing → `400 validation_error`); for other kinds the ids may be omitted or must equal the current ones. Replace the requested kinds (old ids go to `superseded_documents`, hashes added), clear `requested_documents`, set `status=submitted`, mark the identity step completed, emit `verification.resubmitted` `{"case_id","user_id"}`, audit, and schedule the checks again (they decide `auto_passed`/`needs_review`). Response `200` case.
   - `GET /verification` → the caller's latest case: `200 {"id","status","attempt","id_document_type","reason","requested_documents","submitted_at","decided_at","pending_notice_sent":bool}` or `404 not_found` when none. Never returns `checks`, scores or document ids (A: users do not see scores; FE ONBD-S09).
   - User-facing `reason` is shown only for `rejected` and `document_requested`.
6. Storage access: ID documents stay owner-only through PLAT files; admin viewing is added in ONBD-F07.

### Business and validation rules
- Requires clean `id_front`, `id_back` and `selfie` owned by the caller; one open case at a time (`409 verification_already_open`).
- Checks: doc_type, legibility, name_match vs full_name, dob_match vs date of birth, face_match.
- All checks pass and score ≥ `kyc_confidence_threshold` → `auto_passed`, which still needs admin approval unless `VERIFICATION_AUTO_APPROVE=true` (default false, D-8). Anything else → `needs_review`.
- Provider failure → `needs_review`; it never blocks submission.
- No ID image is sent to a provider with `sends_images_to_ai=True` unless `KYC_AI_ZERO_RETENTION_AGREEMENT=true` (module rule 13).
- Accepted documents: US driver's licence, state ID or passport (module rule 16).
- Submission completes the `identity` step and emits `verification.submitted`.

### Non-functional
- Image bytes are read only inside the task, never logged, never stored outside S3. Log lines carry case ids only.

### Out of scope
- Admin queue and decisions (F07). Deleting images (F12). A real identity provider (later, behind the same interface).

## 4. Design
- **Provider flag `sends_images_to_ai` + setting** makes the zero-retention rule a single check in one place, testable with the fake. Rejected: relying on configuration discipline (the spec requires a test that proves no image leaves).
- **Async checks** keep submission fast and let provider time-outs fall back cleanly.
- **Re-upload reuses the same case** so the admin sees one history; a rejection starts a new case with a higher `attempt`.
- Example:
```json
POST /api/v1/onboarding/verification
{"id_document_type":"drivers_licence","id_front":"8f1...","id_back":"9a2...","selfie":"b33..."}
201 {"id":"c71...","status":"submitted","attempt":1,"id_document_type":"drivers_licence","reason":"","requested_documents":[],"submitted_at":"2026-12-02T10:00:00Z","decided_at":null,"pending_notice_sent":false}
```

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant C as Client
  participant API as VerificationView
  participant DB as Postgres
  participant T as run_identity_checks
  participant P as identity_check provider
  participant N as non-AI checks
  C->>API: POST /onboarding/verification
  API->>DB: case submitted, identity step completed, event + audit
  API-->>C: 201
  DB-->>T: on commit
  alt provider sends images to AI and no zero-retention agreement
    T->>N: run non-AI checks
  else allowed
    T->>P: check(images, type, name, dob)
    P--xT: error → fall back
    T->>N: (on error)
  end
  T->>DB: auto_passed or needs_review
```

```mermaid
stateDiagram-v2
  [*] --> submitted
  submitted --> auto_passed: all pass, score ≥ threshold
  submitted --> needs_review: otherwise / provider error / non-AI path
  auto_passed --> approved: admin (F07) or auto-approve flag
  needs_review --> approved: admin (F07)
  auto_passed --> rejected: admin (F07)
  needs_review --> rejected: admin (F07)
  auto_passed --> document_requested: admin (F07)
  needs_review --> document_requested: admin (F07)
  document_requested --> submitted: user re-uploads
```

## 6. Implementation Steps
1. Add Pillow; add the model and migration (partial unique constraint).
2. Write the provider interface, `CheckResult`, `FakeIdentityCheck` and register `identity_check`.
3. Write the non-AI checks and the runner with the zero-retention guard and fallback.
4. Write the Celery task and the `maybe_auto_approve` call site.
5. Write the submit (new case and re-upload) and `GET` endpoints with OpenAPI examples for every error code.
6. Add `VERIFICATION_AUTO_APPROVE` and `PROVIDER_IDENTITY_CHECK` to `infra/.env.example`.
7. Run `make lint` and `make test`; do the manual checks.

## 7. Done when
- [ ] Migration applies; `make lint` clean; `make test` passes.
- [ ] Manual check: a `pending_verification` user uploads three clean images (fake scanner) and submits; the case goes `submitted` → `needs_review` with `check_mode=non_ai` while `KYC_AI_ZERO_RETENTION_AGREEMENT=false`, and `FakeIdentityCheck.calls` stays empty.
- [ ] Manual check: after `setsetting KYC_AI_ZERO_RETENTION_AGREEMENT true`, a new user's case ends `auto_passed` with `check_mode=ai_provider`.
- [ ] Manual check: a second submission while a case is open returns `409 verification_already_open`; a document still `pending` scan returns `400 document_not_ready`.
- [ ] `GET /onboarding/verification` returns no `checks` or scores; `GET /auth/me` shows `next_step = await_verification` after submission.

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
