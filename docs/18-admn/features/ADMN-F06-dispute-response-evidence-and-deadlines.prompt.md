# ADMN-F06: Dispute response, evidence and deadlines

Module: ADMN (Admin Panel & Dispute Resolution)   Order: 6 of 15   Size: M
Depends on: ADMN-F03, MKT-F13   Unlocks: ADMN-F07, ADMN-F13, ADMN-F20, MOB-F06

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/admn-module.md` (ADMN-A18 to A22) and the Implementation Reports of CNTR-F05 (`disputes`), MILE-F10, DIST-F04, MKT-F13 and ADMN-F03. Reuse them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All ADMN tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
After a dispute is raised, collect the other side's answer and evidence on time, let an Admin ask for more, and bring the case to review with clear deadlines (FR14.1.7, FR14.1.8, USE-8, D-15, module rule 4).

## 2. Context From Earlier Work
Exists as built:
- `Dispute` with `response`, `response_evidence`, `response_due_at`, `decision_due_at` and statuses `open, awaiting_response, under_review, awaiting_second_approval, applying, resolved, rejected_out_of_window`. `disputes.raise_` creates it as `open` and emits `dispute.raised`.
- `GET /disputes/{id}` and `GET /contracts/{id}/disputes`. The detail serializer and `disputes/permissions.can_read` show **both** sides' evidence at once.
- Notification types `dispute.response_requested`, `dispute.response_overdue`, `dispute.decision_overdue`; settings `dispute_response_days` (3), `dispute_decision_days` (7).

From earlier prompts: MKT-F13 (engineers may raise and read purchase disputes), ADMN-F03 `coi.guard`.

If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional
1. `disputes/workflow.py`, the only module that changes `Dispute.status` from here on, with a transition table and row lock.
2. On `dispute.raised`: `open → awaiting_response`, `response_due_at` = now + response days, notify the other party (`dispute.response_requested`).
3. `POST /disputes/{id}/respond {response, evidence[]}` by the other party (`Idempotency-Key`) → `under_review`.
4. Model `DisputeEvidenceRequest`; `POST /admin/disputes/{id}/request-evidence {party: raiser|other|both, message, due_days?}` (default 3, 1 to 14); `POST /disputes/{id}/evidence {message, evidence[]}` answers an open request. Answers are stored as `DisputeEvidence` rows (party, message, documents, request).
5. `decision_due_at` = when evidence closes + decision days. Evidence closes on the response, or on the response deadline, or when the last open request is answered or expires.
6. Beat `disputes.process_deadlines` every 15 minutes:
   - no response in time → `under_review`, `dispute.response_overdue` to Admins and both parties.
   - an expired evidence request closes unanswered.
   - `decision_due_at` passed → `dispute.decision_overdue` to Super Admins once.
7. `GET /disputes?role=raiser|other&status=&cursor=` for parties; `GET /admin/disputes?status=&type=&min_amount=&age=&cursor=` for the area `disputes`; queue `disputes`, oldest decision deadline first.
8. Change the detail serializer and `can_read` for the visibility rule below.

### Business and validation rules
- **Visibility:** a party always sees their own text and files. They see the other side's only after the response window has closed (a response was given, or the deadline passed). The dispute **reason** is visible at once, because the other party must answer it. Admins see everything.
- Respond: only the other party (others 404), only in `awaiting_response` (409 `invalid_status_transition`), 20 to 2,000 characters, up to 10 clean files owned by the sender.
- A late response → 409 `response_window_closed`; an Admin can still request evidence.
- Requests are possible only in `under_review`; at most 3 per party.
- `cooling_off_cancellation` disputes skip the response: they go straight to `under_review` (ADMN-A20).
- Changing the deadline settings affects only disputes raised later.
- Every dispute response from the API carries `notice`: "Dispute decisions are platform decisions, not legal rulings." (LI-8).

### Non-functional
- Sweeps are safe to repeat and to run twice at once. No evidence text in logs or notifications.

### Out of scope
- Workspace and summary (F07), decisions (F08).

## 4. Design
- **Workflow in the `disputes` app**, next to the model it guards; the Admin endpoints live in `adminpanel`.
- **Fix the existing visibility leak in both places.** Hiding evidence in JSON is useless while the file permission still allows the download.

## 5. Architecture Diagrams
```mermaid
stateDiagram-v2
  [*] --> open
  open --> awaiting_response: other party notified
  open --> under_review: cooling-off cancellation
  awaiting_response --> under_review: response or 3 days
  under_review --> under_review: evidence request
  under_review --> awaiting_second_approval: F08
  under_review --> applying: F08
  awaiting_second_approval --> applying
  awaiting_second_approval --> under_review: rejected
  applying --> resolved
  applying --> under_review: could not be applied
```

## 6. Implementation Steps
1. Write the transition table and move existing status writes to it.
2. Add the models, respond, request and evidence services.
3. Change visibility in the serializer and `can_read`; update CNTR tests that pin the old behaviour and name each in the report.
4. Write the sweep (beat, pinned test), lists and queue.
5. Run the checks and update the documents, including CNTR's architecture file.

## 7. Done when
- [ ] `make lint` is clean. The full suite is green with fakes forced (your `infra/.env` may select real providers): `PROVIDER_EMAIL=fake PROVIDER_PUSH=fake PROVIDER_LLM=fake PROVIDER_OAUTH_GOOGLE=fake PROVIDER_OAUTH_LINKEDIN=fake make test`.
- [ ] `python manage.py makemigrations --check` reports no changes.
- [ ] Manual check: raise → the other party is asked; before the answer neither can see or download the other's evidence; after it both can.
- [ ] Shell with time-machine: no answer for 3 days → `under_review`, one overdue notice; 7 more days → one notice to Super Admins.
- [ ] An evidence request extends the decision deadline once answered.
- [ ] A connected Admin gets 403 on `request-evidence`.
- [ ] `/api/v1/schema` lists `disputes_list`, `dispute_respond`, `dispute_evidence_add`, `admin_disputes`, `admin_dispute_request_evidence`.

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
