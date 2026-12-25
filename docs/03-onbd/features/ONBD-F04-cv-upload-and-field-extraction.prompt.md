# ONBD-F04: CV upload and field extraction

Module: ONBD (Profile Onboarding & User Verification)   Order: 4 of 10   Size: M
Depends on: ONBD-F02, PLAT-F12, PLAT-F14   Unlocks: —

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/onbd-module.md` and the Implementation Reports of ONBD-F01, ONBD-F02, ONBD-F03, PLAT-F08, PLAT-F12 and PLAT-F14. Reuse `storage.*`, `jobs.register/start`, `ai.structured`, `ai.label_fields`, the `profile_suggestion.<role>.v1` schemas from ONBD-F03 and `profiles.validate_fields / update_profile`. Do not duplicate them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All ONBD tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Users can upload their CV (PDF or Word) instead of typing everything. After the file passes the malware scan, the server reads its text, asks the AI to map it to profile fields, and shows a field-by-field comparison with the current profile. The user accepts or edits each suggestion; only accepted values are saved. If extraction fails, the user simply fills the forms by hand (spec FR2.1.3, module rule 7).

## 2. Context From Earlier Work
- PLAT-F12: `Document` (kinds include `cv`, `id_front`, `id_back`, `selfie`; `scan_status`), `storage.presign_upload(...)`, `storage.require_clean(document_id, user)` (`409 file_not_ready` / 404), `storage.read_bytes(document)`, file complete logic behind `POST /api/v1/files/{id}/complete`, `UploadUserThrottle`, events `document.clean|infected`.
- PLAT-F08: `@jobs.register(kind)`, `jobs.start(kind, owner, target, params)`, `jobs.Retryable`, `GET /api/v1/jobs/{id}` (the access gate allows `/jobs` for non-active users).
- PLAT-F14: `ai.structured`, `ai.label_fields`. ONBD-F03: schemas `ai/profile_suggestion.<role>.v1`.
- ONBD-F01: `profiles.validate_fields(role, data)`, `profiles.get_profile(user)`, `profiles.update_profile(user, data, actor, source)`. ONBD-F02: wizard (`cv` step; this feature does not complete it).
- If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional (spec FR2.1.3, module rule 7)
1. **Onboarding upload endpoints** (thin wrappers over PLAT-F12 so the onboarding screens have one base path; they answer FE open question OQ-FE-39). Under `/api/v1/onboarding/`, roles founder/investor/engineer, allowed for non-active users, `UploadUserThrottle` on presign:
   - `POST /documents` body `{"kind","filename","size","mime"}` with `kind ∈ {cv, id_front, id_back, selfie}` (other kinds → `400 validation_error`; engineers may not upload `cv` → `400 validation_error`). Response identical to `POST /files/presign`: `201 {"document_id","upload_url","fields","expires_at"}`.
   - `POST /documents/{id}/complete` → identical to `POST /files/{id}/complete` (owner only).
   Size and MIME limits come from PLAT-F12's policy (cv: PDF/DOCX ≤ 10 MB; ID images: JPEG/PNG ≤ 8 MB). Do not re-implement them.
2. Model `CVExtraction(BaseModel)`: `user` FK CASCADE, `document` FK Document PROTECT, `role` CharField, `raw_text` `EncryptedTextField` null, `truncated` bool default False, `suggested_fields` `EncryptedJSONField` default {}, `accepted_fields` `EncryptedJSONField` default {}, `status` choices `pending, extracted, failed, applied` default `pending`, `error_code` CharField(64) blank, `job` FK Job null, `ai_generated` bool default True, `ai_model`, `ai_prompt_version`, `applied_at` null.
3. `POST /documents/{id}/cv-map` → starts extraction:
   - Document must be the caller's (`404`), kind `cv` (`400 wrong_document_kind`), and `scan_status=clean` (`400 document_not_ready` with `details.scan_status`; this keeps the module's error code rather than PLAT's 409).
   - If a `pending` extraction for this document exists, return it (idempotent). Otherwise create `CVExtraction(pending)` and `jobs.start("onboarding.cv_extract", owner=user, target=extraction, params={"extraction_id"})`.
   - Response `202 {"cv_extraction_id","job_id","status":"pending"}`.
4. Job `onboarding.cv_extract` (`@jobs.register`):
   1. `storage.read_bytes(document)`; extract text: PDF with `pypdf` (`PdfReader`, join page texts), DOCX with `python-docx` (paragraphs and table cell text). Encrypted or unreadable files, or text shorter than 50 characters after whitespace normalisation → `status=failed`, `error_code="cv_unreadable"`, job result `{"status":"failed"}` (the job itself succeeds; the extraction failed).
   2. Normalise whitespace; if longer than 40,000 characters, cut at 40,000 and set `truncated=True`.
   3. Store `raw_text`. Call `ai.structured("onboarding_cv_map", "onboarding_cv_map", "v1", f"ai/profile_suggestion.{role}.v1", user=owner, input={"role","fields","truncated"}, data_blocks=[{"source":"cv.text","content": raw_text}])`.
   4. Clean suggestions exactly like ONBD-F03 (validate each field alone, drop invalid). Store `suggested_fields`, AI label fields, `status=extracted`. `interview_complete` from the schema is ignored here.
   5. AI errors: `ai_unavailable` → raise `jobs.Retryable` (PLAT-F08 retries twice); after that, or on `ai_invalid_output`, `ai_paused`, `ai_quota_exceeded` → `status=failed`, `error_code` = that code.
   - Progress: `jobs.progress(job, 30)` after text extraction, `90` after the AI call.
5. AI task `onboarding_cv_map` added to `tasks.v1.json`: tier `chat`, budget_class `standard`, advisory_scope null, max_output_tokens 3000, streaming false. Prompt `apps/ai/prompts/onboarding_cv_map/v1.md`: map only facts present in the CV text; never invent; dates and numbers as written; skills as short phrases; leave out phone, date of birth, addresses and ID numbers even if present; if `truncated` is true, say nothing about the missing part.
6. `GET /cv/{id}` (owner only) → `200 {"id","document_id","status","error_code","truncated","suggested_fields","diff":{"<field>":{"current","suggested"}},"accepted_fields","ai_generated","ai_model","ai_prompt_version","created_at"}`. `diff` lists only fields whose suggested value differs from the current stored value (current from `profiles.get_profile`). `raw_text` is never returned.
7. `POST /cv/{id}/apply` body `{"accepted": {"<field>": <value>, ...}}`:
   - Extraction must be the caller's (404) and `status=extracted` (`409 cv_not_ready` for pending/failed; `409 cv_already_applied` for applied).
   - Keys must be a non-empty subset of the role's fields excluding phone and date_of_birth (`400 validation_error`); values may differ from the suggestion (the user edited them).
   - Calls `profiles.update_profile(user, accepted, actor=user, source="cv")` (same validation as `PATCH /profile`; its `400 validation_error` passes through with `details.fields`).
   - On success: `accepted_fields`, `status=applied`, `applied_at`; response `200` = the profile view from `update_profile`.
8. A user may run several extractions over time (e.g. a new CV later); each is independent.

### Business and validation rules
- Kind `cv`, PDF/DOCX, ≤ 10 MB (PLAT-F12 policy).
- Extraction runs as a Job and only after the scan is `clean` (module rule 7).
- Text > 40k characters is truncated with a note (`truncated: true`).
- Apply validates exactly like `PATCH /onboarding/profile`; nothing is saved without explicit acceptance (module rule 6).
- Extraction failure → `status=failed`; the client falls back to manual entry.
- CV text is user content: inside a `<data>` block, encrypted at rest, never logged.

### Non-functional
- Text extraction streams page by page; a 10 MB PDF must not take more than 30 s of CPU (stop at 40k characters).

### Out of scope
- OCR of scanned (image-only) PDFs: they fail with `cv_unreadable` (A). Completing the `cv` wizard step (the client calls `POST /onboarding/steps/cv/complete`).

## 4. Design
- **Job + polling** (`GET /api/v1/jobs/{id}`, then `GET /cv/{id}`) keeps the request short and reuses PLAT's job UI pattern. Rejected: synchronous extraction in the request (LLM latency).
- **Reuse the interview's suggestion schemas** so the interview, the CV diff and the profile form share one field contract.
- Example:
```json
POST /api/v1/onboarding/documents/0d1e.../cv-map
202 {"cv_extraction_id":"a71f...","job_id":"5c2e...","status":"pending"}

GET /api/v1/onboarding/cv/a71f...
200 {"id":"a71f...","document_id":"0d1e...","status":"extracted","error_code":"","truncated":false,
     "suggested_fields":{"headline":"Payments engineer turned founder","skills":["Python","Payments"]},
     "diff":{"headline":{"current":"","suggested":"Payments engineer turned founder"},"skills":{"current":[],"suggested":["Python","Payments"]}},
     "accepted_fields":{},"ai_generated":true,"ai_model":"claude-sonnet-5-5","ai_prompt_version":"onboarding_cv_map@v1","created_at":"2026-12-02T10:00:00Z"}

POST /api/v1/onboarding/cv/a71f.../apply
{"accepted":{"skills":["Python","Payments","Stripe"]}}
200 {"role":"founder","profile":{...},"completeness_pct":55,"missing_fields":[...]}
```

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant C as Client
  participant API as Onboarding API
  participant F as PLAT files
  participant J as job onboarding.cv_extract
  participant AI as ai.structured
  C->>API: POST /onboarding/documents (kind cv)
  API->>F: presign
  C->>F: upload to S3
  C->>API: POST /documents/{id}/complete
  Note over F: scan → clean
  C->>API: POST /documents/{id}/cv-map
  API->>J: jobs.start
  API-->>C: 202 extraction + job id
  J->>F: read_bytes
  J->>J: pypdf / python-docx → text (≤40k)
  J->>AI: onboarding_cv_map (cv text as data)
  AI-->>J: suggested_fields
  J->>J: validate each, store
  C->>API: GET /cv/{id} → diff
  C->>API: POST /cv/{id}/apply {accepted}
  API->>API: profiles.update_profile(source=cv)
```

```mermaid
stateDiagram-v2
  [*] --> pending
  pending --> extracted
  pending --> failed: unreadable or AI error
  extracted --> applied: user accepts
```

## 6. Implementation Steps
1. Add `pypdf` and `python-docx` to Core deps (both are in the fixed stack).
2. Add the onboarding presign/complete wrappers.
3. Add the model and migration.
4. Add the task, prompt file and the job function.
5. Add `cv-map`, `GET /cv/{id}` and `apply` endpoints with OpenAPI examples.
6. Run `make lint` and `make test`; do the manual checks with MinIO, the fake scanner and FakeLLM.

## 7. Done when
- [ ] Migration applies; `make lint` clean; `make test` passes.
- [ ] Manual check: presign → upload a small PDF CV to MinIO → complete → (scan clean) → `cv-map` returns 202; the job ends `succeeded`; `GET /cv/{id}` shows `status=extracted` with a `diff`; `apply` with one accepted field updates only that field.
- [ ] Manual check: `cv-map` on a document whose scan is still pending returns `400 document_not_ready`; an image-only PDF ends `failed` with `cv_unreadable`.
- [ ] Manual check: `raw_text` is `v1:` ciphertext in Postgres and never appears in any API response.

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
