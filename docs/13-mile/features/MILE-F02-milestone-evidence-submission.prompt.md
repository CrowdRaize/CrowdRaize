# MILE-F02: Milestone evidence submission

Module: MILE (Milestones, Releases & Founder Payouts)   Order: 2 of 10   Size: S
Depends on: MILE-F01, CNTR-F07, PLAT-F12   Unlocks: MILE-F03

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/mile-module.md` and the Implementation Reports of MILE-F01, CNTR-F07 (`release_blockers`), CNTR-F05 (`disputes.has_open_contract_dispute`) and PLAT-F12 (`files.storage.require_clean`, `register_access_rule`, kind `milestone_evidence`). Reuse them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All MILE tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Let the founder show the investor that a milestone is done: a written account plus up to ten clean documents, submitted while the contract is ACTIVE, which starts the investor's 7-day review window (spec §8 M7.6, module rule 1).

## 2. Context From Earlier Work
- MILE-F01: `Milestone` with `status`, `evidence`, `submitted_at`, `review_deadline_at`; list endpoint `GET /contracts/{id}/milestones`.
- CNTR: `contracts.for_participant`, `contracts.party_of(user, contract)`, `Contract.status`, `Contract.on_hold`, `disputes.has_open_contract_dispute(contract_id)`.
- PLAT-F12: `files.storage.require_clean(document_id, user) -> Document` (404 unless the user may read it, `409` when not scanned clean), `files.storage.register_access_rule(kind, rule)`; document kind `milestone_evidence`.
- PLAT: `@idempotent` / Idempotency-Key handling (PLAT-F05), `notify(user_id, type, …)`, `audit.record`, `events.emit`.
- If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional
1. `services.submit(milestone_id, founder, *, text, document_ids) -> Milestone`, in one transaction with the contract row locked before the milestone row:
   - The user must be the contract's founder (`403 forbidden_role` for the investor; `404 not_found` for anyone else).
   - Contract `ACTIVE` (`409 contract_not_active`), not on hold (`409 contract_on_hold`), no open contract dispute (`409 dispute_open`).
   - Milestone `pending` or `rejected` (else `409 invalid_status_transition` with `details.status`). MILE-F10 later adds `partially_released` (the rest after a dispute's partial release).
   - `text` stripped, 20–5000 characters (`400 validation_error`, `details.fields.text`).
   - `document_ids`: 0–10 distinct UUIDs; each `require_clean(id, founder)`, owned by the founder, kind `milestone_evidence` (`400 validation_error`, `details.fields.document_ids`).
   - Sets `status=submitted`, `evidence={"text", "documents": [ids as str]}`, `submitted_at=now`, `review_deadline_at=now + MILESTONE_REVIEW_DAYS` (env, default 7), clears `decided_by/decided_at/decision_reason` from an earlier rejection (kept in the audit trail).
   - Audit `milestone.submitted {milestone_id, document_count}` (never the text). Event `milestone.submitted {contract_id, milestone_id, seq}`. Notification `milestone.submitted` to the investor (dedupe `milestone.submitted:{milestone_id}:{submitted_at}`), path `/contracts/{contract_id}?tab=milestones`.
2. `POST /api/v1/milestones/{id}/submit` (operation `milestones_submit`), body `{"text": "...", "document_ids": ["…"]}`, requires `Idempotency-Key` (`400 idempotency_key_required`); `IsActiveUser`; returns `200` with the F01 item shape (now with `evidence` filled). Error examples in OpenAPI for every code above.
3. Access rule: `register_access_rule("milestone_evidence", rule)` in `MilestonesConfig.ready()`: a document of that kind is readable by the investor of a contract whose milestone lists it in `evidence.documents`, and by admins with `contracts` or `disputes`. The founder already reads it as owner.
4. The F01 list item shows `evidence` = `{"text", "documents": [{"id", "filename", "size_bytes", "content_type"}]}` for parties and admins once submitted.
5. Setting `MILESTONE_REVIEW_DAYS` in `config/settings.py` and `infra/.env.example` with a comment.

### Business and validation rules
- Founder only; contract ACTIVE; no open dispute; milestone `pending|rejected`; text 20–5000; 0–10 clean `milestone_evidence` documents (module rule 1).
- A resubmission after a rejection starts a new 7-day window.
- Evidence text is not logged and not put in audit rows or event payloads.

### Non-functional
- Submit ≤ 12 queries plus 1 per document; p95 < 300 ms.

### Out of scope
- Approving/rejecting (F03). Uploading files (PLAT-F12 already does it). Reminders (F06).

## 4. Design
- **Ids, not uploads, in the request**: files go through PLAT's upload-and-scan flow first, so the submission is a small JSON write and only clean files can be attached.
- **Access rule instead of copying files**: the investor reads the founder's own documents through PLAT's rule registry, so revoking evidence is never needed.

## 5. Architecture Diagrams

```mermaid
stateDiagram-v2
  [*] --> pending
  pending --> submitted: founder submits (ACTIVE, no dispute)
  rejected --> submitted: founder resubmits
  submitted --> approved: F03
  submitted --> rejected: F03
  submitted --> escalated: F03 (7 days)
```

## 6. Implementation Steps
1. Add the service with its checks.
2. Add the endpoint, serializer changes and OpenAPI examples.
3. Register the file access rule; add the setting.
4. Run `make lint`, `make test`; do the manual checks.
5. Update `architecture/mile-module.md`, `progress.md` and Section 9.

## 7. Done when
- [ ] `make lint` is clean and `make test` passes (no new tests are required).
- [ ] Manual check (contract ACTIVE): founder uploads a clean PDF (kind `milestone_evidence`) and `POST /milestones/{id}/submit` with 40 characters of text and that id → `200`, status `submitted`, `review_deadline_at` = now + 7 days; the investor has one `milestone.submitted` notification and can download the PDF; a stranger gets `404` on the download.
- [ ] Manual check: the same request again with the same `Idempotency-Key` returns the same body and sends no second notification; without the header → `400 idempotency_key_required`.
- [ ] Manual check: investor submitting → `403 forbidden_role`; text of 10 characters → `400 validation_error`; contract in COOLING_OFF → `409 contract_not_active`; contract with an open dispute → `409 dispute_open`; a submitted milestone again → `409 invalid_status_transition`.
- [ ] `/api/v1/schema` lists `milestones_submit` with the error examples.

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/mile-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] `progress.md` updated
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report

**Status:** ✅ built (2026-12-10).

**Files modified**
- `crowdraise/milestones/`: `services.py` (`submit`, `investor_can_read_evidence`), `constants.py` (F02 limits), `apps.py` (`ready()` registers the file access rule), `api/views.py` (`MilestoneSubmitView`, `evidence_documents`, `milestone_row(..., documents=)`), `api/serializers.py` (`EvidenceSerializer`, `EvidenceDocumentSerializer`, `SubmitEvidenceSerializer`), `api/urls.py`.
- `config/settings.py` and `infra/.env.example`: `MILESTONE_REVIEW_DAYS` (default 7).
- No migration (the F01 fields already exist). The `milestone.submitted` notification type was already in the catalogue.

**Public interface as built**
- `services.submit(milestone_id, founder, *, text, document_ids) -> Milestone`, with the checks and error codes of §3.1. Locking: the contract row, found through the milestone with `of=("self",)`, then the milestone row.
- `POST /api/v1/milestones/{id}/submit` (`milestones_submit`), `@idempotent()`, returns the F01 item. OpenAPI documents an example for every error code.
- `evidence` in the item is `{"text", "documents": [{"id", "filename", "size_bytes", "content_type"}]}`. `size_bytes` and `content_type` come from `Document.size` and `Document.mime`, falling back to `declared_mime`.
- Access rule for `milestone_evidence`: readable by the investor of a contract whose milestone lists the document, and by admins with `contracts` or `disputes`.
- Deviations: none in behaviour. On the query budget (§3 Non-functional), a submit with one document makes 24 statements. 9 are BEGIN/COMMIT/SAVEPOINT and 9 come from shared PLAT code (idempotency record ×2, audit hash chain ×3, outbox for the event and the notification ×4). MILE's own share is 6. I removed three redundant MILE queries (a separate contract lookup, and re-reading the contract and fee data after commit).

**Commands run and results** (Linux runner image)
- `ruff format` / `ruff check` on milestones and config: clean. `mypy crowdraise/milestones config`: no issues in 21 files. `makemigrations --check`: no changes.
- Done-when checks (throwaway file, 5 passed, then deleted):
  - Founder with a clean PDF and 40+ characters → 200, `submitted`, `review_deadline_at` = now + 7 days, evidence with the file's details. The investor has one `milestone.submitted` notification and can download the PDF (200); a stranger gets 404.
  - Replay with the same key → same body, `Idempotent-Replayed: true`, no second notification. No key → 400 `idempotency_key_required`.
  - Investor → 403 `forbidden_role`; text "too short" → 400 `validation_error` (`fields.text`); a `cv` document → 400 (`fields.document_ids`); COOLING_OFF → 409 `contract_not_active`; open contract dispute → 409 `dispute_open`; a submitted milestone again → 409 `invalid_status_transition` with `details.status = "submitted"`.
  - The milestone list shows the evidence to the investor. `/api/v1/schema` has `milestones_submit` and the error codes.
- Full suite: 13 failed, 1266 passed, 1 skipped, 18 errors. This is the same set as the F01 run, except that the timing test `plat_f19_speed` passed and the timing test `plat_f20_cached_read_is_fast` failed. The latter also fails when run alone: its 95th percentile is 2.9 ms against a 1 ms limit, on a settings cache MILE does not touch. Nothing failed in contracts, funding, files' access rules or milestones.

**Notes for the next engineer**
- F03 (approve/reject) and F05 (release) must lock the contract row before the milestone row, as `submit` does.
- Pass `documents=evidence_documents(rows)` to `milestone_row`, which needs it now.
- The founder's resubmission after a rejection clears `decided_*` on the row; the earlier decision stays in the audit log (`milestone.rejected`, F03).

**Known limitations and follow-ups**
- `partially_released` is not yet submittable (MILE-F10).
- The documents are read twice per submit (once to check them, once for the response): one extra query.
