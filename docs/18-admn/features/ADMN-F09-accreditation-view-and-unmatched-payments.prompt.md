# ADMN-F09: Accreditation view and unmatched payments

Module: ADMN (Admin Panel & Dispute Resolution)   Order: 9 of 15   Size: S
Depends on: ADMN-F08, FUND-F07, ONBD-F13   Unlocks: ADMN-F17

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/admn-module.md` (ADMN-A35, A36) and the Implementation Reports of ADMN-F03, FUND-F07 and F09 (`unmatched`, `refunds`) and the ONBD accreditation service. Reuse them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All ADMN tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Show Admins each investor's accreditation without letting anyone change it, and let them settle payments that could not be matched to a contract phase (§8 M15.17, M7.3, §8 M8.2, module rule 14).

## 2. Context From Earlier Work
Exists as built:
- `AccreditationCheck` (method, status, verified_at, expires_at, `letter_document`); accreditation `service.status_of/current`; notification `accreditation.expiring`.
- `held.unmatched(status)`; `unmatched.apply_to_phase(item, phase, *, actor, reason)`, `unmatched.dismiss(item, ...)` (only for amount 0), `refunds.refund_unmatched(item, *, actor, reason)`; `TreasuryMove`.

From earlier prompts: ADMN-F03 `approvals`, `coi.guard`; ADMN-F01 queues.

If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional
1. `GET /admin/accreditations?status=&expiring_within_days=&q=&cursor=` and `GET /admin/accreditations/{id}` (area `kyc`): investor, status, method, dates, history, and a short-lived link to the letter.
2. `GET /admin/payments/unmatched?status=&cursor=` and `GET /admin/payments/unmatched/{id}` (area `payouts`): amount, reason, date, payer reference, linked contract or purchase or distribution if known, and suggested phases with the same amount and currency.
3. `POST /admin/payments/unmatched/{id}/resolve {action: apply|refund|dismiss, phase_id?, reason}` with `Idempotency-Key`, through `approvals.submit` (action `unmatched_payment`).
4. Payments returned by the bank after funding, and failed treasury moves, appear in the list with `type: returned|treasury_move` and link to the retry in monitoring. They have no resolve action here.
5. Queues `unmatched_payments` (open count) and `accreditations` (expiring within 14 days, information only).

### Business and validation rules
- No endpoint, serializer or service in this module writes accreditation data. Any write method on those routes → 405.
- `apply` needs a phase that is still payable, with the same currency and exact amount due; FUND refuses otherwise, and its error is passed through.
- `refund` returns the full amount to the payer. `dismiss` works only for a zero amount.
- `coi.guard` covers the payer and both contract parties.
- Opening a letter is audited.
- Above the threshold the item shows `pending_approval`; a second action → 409 `approval_pending`.

### Non-functional
- The letter link lives at most 300 seconds and is never logged.

### Out of scope
- Partial application, splitting a payment, correcting accreditations.

## 4. Design
- **FUND keeps the money rules.** This feature adds a queue, a conflict check and a second approval.

## 5. Architecture Diagrams
```mermaid
flowchart LR
  U[(UnmatchedPayment)] --> Q[queue] --> A[Admin action + reason]
  A --> T{above threshold?}
  T -->|yes| S[second Admin]
  T -->|no| F[FUND apply / refund]
  S --> F
  K[(AccreditationCheck)] -->|read only| V[Admin view]
```

## 6. Implementation Steps
1. Write the accreditation views.
2. Write the unmatched list, detail with suggestions, and the action with its approval executor.
3. Register the queues; run the checks and update the documents.

## 7. Done when
- [ ] `make lint` is clean. The full suite is green with fakes forced (your `infra/.env` may select real providers): `PROVIDER_EMAIL=fake PROVIDER_PUSH=fake PROVIDER_LLM=fake PROVIDER_OAUTH_GOOGLE=fake PROVIDER_OAUTH_LINKEDIN=fake make test`.
- [ ] `python manage.py makemigrations --check` reports no changes.
- [ ] Manual check: an unmatched payment of the exact amount is applied and the phase becomes `paid`; a wrong amount is refused.
- [ ] A refund of 100,001 waits for a second Admin, then runs once.
- [ ] `POST`, `PUT`, `PATCH` and `DELETE` on accreditation routes → 405.
- [ ] An Admin without `kyc` can't open a letter; opening one writes an audit row.
- [ ] `/api/v1/schema` lists `admin_accreditations`, `admin_accreditation_detail`, `admin_unmatched_payments`, `admin_unmatched_payment_resolve`.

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
