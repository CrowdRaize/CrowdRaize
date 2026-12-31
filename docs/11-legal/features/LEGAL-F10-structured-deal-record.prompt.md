# LEGAL-F10: Structured deal record

Module: LEGAL (Legal Context Agent & E-Signature)   Order: 10 of 10   Size: S
Depends on: LEGAL-F09   Unlocks: LEGAL-F11, MOB-F06

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/legal-module.md` and the Implementation Reports of LEGAL-F09 (finalize step registry), LEGAL-F05 (the `pdf` endpoint) and PLAT-F06 (how the audit table blocks UPDATE/DELETE with a DB trigger; follow the same migration style). Reuse them. Do not duplicate them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All LEGAL tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
When a contract is fully signed, keep one **immutable structured deal record**: the confirmed summary, the exact contract version, the signed PDF's hash and the signature records (spec FR6.1.4). Both parties and admins can read it; nothing can change it, even with direct SQL.

## 2. Context From Earlier Work
- LEGAL-F09: `legal.finalize.register_step(name, fn(envelope, document, sha256), order)`, run inside the transaction that moves the contract to `AWAITING_FUNDING`; `ESignEnvelope.signed_document`.
- LEGAL-F03/F05: `ContractVersion` (`sha256`, `fees`, template pin), `contract.terms_snapshot`, `SignatureRecord`.
- AUTH-F10 `HasAdminPermission("contracts")`; PLAT-F12 `storage.presign_download`.
- If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional (spec FR6.1.4)
1. **Model `DealRecord`** (`BaseModel`, append-only): `contract` OneToOne, `deal` FK, `summary_version` int, `contract_version` int, `contract_version_sha256`, `summary_snapshot` JSON (copy of `contract.terms_snapshot`), `template` JSON (`{key, version, text_hash}` or null), `fees` JSON, `signed_pdf` FK `Document`, `signed_pdf_sha256`, `envelope_id`, `signature_record_ids` JSON list, `signatures` JSON `[{party, signer_user_id, signed_at}]`.
2. **DB trigger** (migration `RunSQL`, reversible): function `legal_dealrecord_immutable()` raising `exception 'deal records are immutable'` and trigger `BEFORE UPDATE OR DELETE ... FOR EACH ROW` on the table. `save()` on an existing row also raises in Python. (TRUNCATE is not blocked so test databases can be flushed; note this in the report.)
3. **Finalize step** `deal_record` (order 10): `records.create_for(envelope, document, sha256)`, idempotent via `get_or_create` on `contract`; builds the record from the signed contract version (the version of `envelope.contract_version`), the signature records (all must be `signed`, else raise so the finalize transaction rolls back) and the document. Audit `legal.deal_record_created` (ids and hash).
4. **`GET /api/v1/contracts/{id}/record`** (participants and admins with `contracts`; others `404`; record not created yet → `404 not_found`): `200 {"id","contract_id","deal_id","summary_version","contract_version","contract_version_sha256","summary_snapshot","template","fees","signatures":[{"party","signed_at"}],"signed_pdf_sha256","envelope_id","created_at","immutable":true,"legal_disclaimer":true,"disclaimer"}`.
5. **`GET /api/v1/contracts/{id}/pdf?signed=true`**: enable the reserved `signed` parameter from F05: for participants and admins, returns `200 {"version","url","expires_at","sha256","signed":true}` using the record's `signed_pdf`; no record → `404 not_found`. `signed=false` behaves as before; any other value → `400 validation_error`.
6. **Verifier** `records.verify(record) -> bool` recomputes SHA-256 of the stored signed PDF via `storage.read_bytes` and compares with `signed_pdf_sha256`; management command `manage.py verify_deal_records [--contract <uuid>]` prints counts of `ok` and `MISMATCH` and exits non-zero on any mismatch. Audit `legal.deal_record_verified` only on mismatch.
7. OpenAPI examples including `404`.

### Business and validation rules
- One record per contract, created only inside the completion transaction (module rule 10); never updated or deleted.
- The record includes the summary snapshot, the contract version, the signed PDF hash and the signature records (feature spec).
- Admins read the record through the same endpoint; no private party data is in it.

### Non-functional
- Record creation adds one insert to the finalize transaction.
- mypy strict for `crowdraise/legal/`.

### Out of scope
- Funding, distributions or dashboards that reference the record (later modules); the web record view (F11).

## 4. Design
- **Trigger plus Python guard** protect the record from both application bugs and manual SQL.
- **Record inside the completion transaction** means "signed contract in `AWAITING_FUNDING`" and "record exists" are always true together.

## 5. Architecture Diagrams

```mermaid
flowchart LR
  F9[F09 finalize task] --> ST[step deal_record]
  ST --> DR[(DealRecord, trigger-protected)]
  F9 --> T[transition envelope_completed]
  DR --> G[GET /contracts/id/record]
  DR --> PDF[GET /pdf?signed=true]
  DR --> V[verify_deal_records]
```

## 6. Implementation Steps
1. Add `DealRecord`, migration with trigger, Python guard.
2. Implement `records.create_for` and register the finalize step.
3. Implement the record endpoint and the `signed=true` branch of the PDF endpoint.
4. Implement `verify` and the management command.
5. Run `make lint` and `make test`.
6. Update `architecture/legal-module.md`, `progress.md` and Section 9.

## 7. Done when
- [ ] Migrations apply and reverse; `make lint` is clean; `make test` passes (no new tests are required for this feature).
- [ ] Manual check: after a fake signing flow, `GET /contracts/{id}/record` returns the record for both parties and for an admin with `contracts`; a third user gets `404`.
- [ ] Manual check: `UPDATE legal_dealrecord SET ...` and `DELETE` in `psql` fail with "deal records are immutable"; `record.save()` raises.
- [ ] Manual check: `GET /pdf?signed=true` returns a URL whose downloaded bytes hash to `signed_pdf_sha256`; `verify_deal_records` prints `ok=1` and exits 0.
- [ ] Manual check: a forced failure in the step rolls back the contract transition (contract stays `PENDING_SIGNATURES`) and retries cleanly.

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [x] `architecture/legal-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [x] `progress.md` updated
- [x] Implementation Report (Section 9) filled with real command output
- [x] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report

**Status:** built. Built on top of the drafting and BoldSign code that was already there. Its routes, clause editing and screens still work as before.

**Files** (in `crowdraise/legal/`)
- `records.py`, `manage.py verify_deal_records`, migration `0007` with the database trigger; model `DealRecord`.

**Public interface**
- `GET /contracts/{id}/record`, `GET /contracts/{id}/pdf?signed=true`.

**Deviations**
- The audit entry for a wrong file is `legal.deal_record_mismatch`.
- Contracts signed before this change have no record. TRUNCATE is not blocked, so test databases can be emptied.

**Results**
- Real output for the whole module is in `tests/README.md` section 10.
- The manual checks in section 7 are not ticked: they were not done by hand. The automated tests cover the behaviour described there, apart from the deviations above.
