# ADMN-F15: Audit log viewer, export and verify

Module: ADMN (Admin Panel & Dispute Resolution)   Order: 15 of 15   Size: S
Depends on: ADMN-F01, PLAT-F06   Unlocks: ADMN-F19

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/admn-module.md` (ADMN-A47) and the Implementation Reports of PLAT-F06 (audit) and ADMN-F01. Reuse them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All ADMN tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Let Admins with `audit` search the audit log, export it as CSV and check that it has not been changed (FR14.1.16, UC-A12, REL-6, module rule 13).

## 2. Context From Earlier Work
Exists as built in `crowdraise/audit`:
- `GET /admin/audit` with filters `action, target_type, target_id, actor_id, from, to`.
- `GET /admin/audit/verify` → `audit.verify() -> VerifyResult(valid, checked, first_invalid_seq)`; the daily check `audit.verify_chain_daily`.
- `GET /admin/audit/export` as **NDJSON**.

**Extend these; do not create new ones.** If any of them is missing or named differently, stop and report.

## 3. Requirements

### Functional
1. List: add a prefix search for `action` (`dispute.*`), the actor's display name and role, and `before`, `after` and `reason` in each row when present. Add `GET /admin/audit/{seq}` for one entry.
2. Export: `format=csv|ndjson` (default `csv`; NDJSON stays available). CSV columns: `seq, created_at, actor_id, actor_role, action, target_type, target_id, reason, before, after, data, prev_hash, hash`, UTF-8 with a header row. Streamed.
3. The export's response headers carry `X-Audit-First-Seq`, `X-Audit-Last-Seq` and `X-Audit-Last-Hash`.
4. Every export writes `audit.exported` with filters, format and row count, and the verify call writes `audit.verified`.
5. Verify returns `{ok, checked, first_bad_seq}` (keep the old names as well if a client uses them).
6. `manage.py verify_audit_csv FILE` recomputes the hashes of an unfiltered export.

### Business and validation rules
- Read-only for everyone, Super Admins included: no write method on any audit route (405), and the model refuses update and delete (check that this already holds).
- Area `audit`. Range at most 366 days per export: 400 on `to`.
- Protect against formulas in CSV: a cell starting with `=`, `+`, `-`, `@`, tab or a line break gets a leading `'`. The hash columns are never changed. Because of the added character, `verify_audit_csv` must undo it.
- A failed verification alerts `monitoring` Admins; the daily check already does. Do not send twice.

### Non-functional
- 100,000 rows exported with constant memory. List p95 under 400 ms with 1,000,000 rows; add an index if the filters need one.

### Out of scope
- Deleting or shortening the log.

## 4. Design
- **The audit app stays the owner.** The default changes from NDJSON to CSV because the spec asks for it; the old format remains for tools.

## 5. Architecture Diagrams
```mermaid
flowchart LR
  A[Admin, area audit] --> L[list + filters]
  A --> E[CSV stream with hashes] --> X[audit.exported]
  A --> V[verify chain] --> R[ok or first bad entry]
```

## 6. Implementation Steps
1. Extend the filters, detail and serializer.
2. Add CSV streaming, headers and the command; update PLAT tests that pin the old default and name them in the report.
3. Run the checks and update the documents.

## 7. Done when
- [ ] `make lint` is clean. The full suite is green with fakes forced (your `infra/.env` may select real providers): `PROVIDER_EMAIL=fake PROVIDER_PUSH=fake PROVIDER_LLM=fake PROVIDER_OAUTH_GOOGLE=fake PROVIDER_OAUTH_LINKEDIN=fake make test`.
- [ ] `python manage.py makemigrations --check` reports no changes.
- [ ] Manual check: export a day as CSV, open it, and `verify_audit_csv` confirms an unfiltered export.
- [ ] Changing one cell of the file makes the command name the row.
- [ ] A reason starting with `=1+1` is exported as text.
- [ ] `PUT`, `PATCH` and `DELETE` on every audit route → 405, also for a Super Admin.
- [ ] `/api/v1/schema` shows both formats on the export operation.

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/admn-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] `progress.md` updated
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report (left blank; the Implementer fills this in)
- Files created/modified (with one-line purpose each)
- Public interface as actually built (signatures/routes), including any deviations from Section 4 and why
- Commands run and real results (`make lint`, `make test` summary line, manual checks)
- Notes for the next engineer: how to call and extend this feature, pitfalls
- Known limitations and follow-ups
