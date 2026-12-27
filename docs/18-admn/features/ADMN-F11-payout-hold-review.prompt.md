# ADMN-F11: Payout hold review

Module: ADMN (Admin Panel & Dispute Resolution)   Order: 11 of 15   Size: S
Depends on: ADMN-F03, DIST-F04   Unlocks: ADMN-F18

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/admn-module.md` (ADMN-A39) and the Implementation Reports of DIST-F04, DIST-F05, DIST-F06, MKT-F13 and ADMN-F03. Reuse them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All ADMN tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Let an Admin settle held payouts: ask for documents, release them, or correct the amount (FR14.1.13, UC-A9).

## 2. Context From Earlier Work
From earlier prompts:
- DIST-F04 `payout_holds.list_holds/release/correct/create`, scopes `distribution_allocation, release_payout, seller_payout, user`, sources `pnl_flag, investor_challenge, dispute, suspension, admin`; DIST-F06 daily run on `payout.released`; DIST-F05 refund of a correction after funding.
- MKT-F13 `seller_payout` holds; ADMN-F03 `approvals`, `coi.guard`; ADMN-F05 `user` holds.
- `calculator.distribution` to show the workings.
- If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional
1. `GET /admin/payout-holds?status=&source=&scope=&cursor=` (area `payouts`) and `GET /admin/payout-holds/{id}`: amount, who is affected, source, age; for allocations the P&L report, flags, previous period and the calculator's workings.
2. `POST /admin/payout-holds/{id}/request-documents {message, due_days?}`: model `HoldDocumentRequest`; the founder (or the seller) gets a notification and uploads through `POST /payout-holds/{id}/documents {message, documents[]}`; `GET /payout-holds/mine` lists their open requests.
3. `POST /admin/payout-holds/{id}/approve {reason}` → `payout_holds.release`.
4. `POST /admin/payout-holds/{id}/correct {amount_minor, reason}` → `approvals.submit` (action `payout_correction`), then `payout_holds.correct`.
5. `POST /admin/payout-holds {scope, target_id, reason}` places an `admin` hold.
6. Queue `payout_holds`; new notification type `payout.documents_requested` (in-app and email).

### Business and validation rules
- A hold with source `dispute` can't be approved or corrected here: 409 `dispute_open`; it ends with the dispute decision.
- A `suspension` hold: 409 `user_suspended` until the account is reinstated.
- The amount compared with the threshold is the larger of the original and corrected amounts.
- The Admin enters the corrected amount; the screen shows what the calculator gives for corrected revenue and expenses through `POST /admin/payout-holds/{id}/recalculate {revenue_minor, expenses_minor}`, which changes nothing.
- The investor never sees the founder's documents or figures.
- Approving one allocation never delays or restarts others.
- `coi.guard` for the founder, the affected investor or seller.

### Non-functional
- Documents: up to 10 clean files, kind `other`; both sides' files are readable by Admins with `payouts` only.

### Out of scope
- Editing the P&L report, bulk decisions.

## 4. Design
- **DIST owns the effect, ADMN owns the decision.** This feature never writes an allocation.

## 5. Architecture Diagrams
```mermaid
flowchart LR
  H[(PayoutHold)] --> A[Admin review]
  A -->|documents| F[Founder answers] --> A
  A -->|approve| R[release, paid in the next run]
  A -->|correct| T{above threshold?}
  T -->|yes| S[second Admin] --> C[correct]
  T -->|no| C
  C --> P[paid in the next run, rest refunded]
```

## 6. Implementation Steps
1. Write the list, detail and recalculation.
2. Write document requests and answers; add the catalogue type (pinned test).
3. Write approve and correct with the approval executor; register the queue.
4. Run the checks and update the documents.

## 7. Done when
- [ ] `make lint` is clean. The full suite is green with fakes forced (your `infra/.env` may select real providers): `PROVIDER_EMAIL=fake PROVIDER_PUSH=fake PROVIDER_LLM=fake PROVIDER_OAUTH_GOOGLE=fake PROVIDER_OAUTH_LINKEDIN=fake make test`.
- [ ] `python manage.py makemigrations --check` reports no changes.
- [ ] Manual check: a flagged distribution shows its flags and workings; approving one hold pays that investor on the next run while others stay held.
- [ ] A correction of an allocation of 150,000 waits for a second Admin; one of 50,000 does not.
- [ ] A `dispute` hold → 409 `dispute_open`.
- [ ] The founder answers a document request; the investor cannot read the file.
- [ ] `/api/v1/schema` lists the seven `admin_payout_hold*` and two `payout_hold*` operations.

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
