# ADMN-F03: Conflict-of-interest guard and dual approval

Module: ADMN (Admin Panel & Dispute Resolution)   Order: 3 of 15   Size: M
Depends on: ADMN-F01, CNTR-F05   Unlocks: ADMN-F04, ADMN-F06, ADMN-F10, ADMN-F11

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/admn-module.md` (ADMN-A6 to A9) and the Implementation Reports of ADMN-F01, CNTR-F05, ONBD-F07 (`register_conflict_checker`) and MKT-F04. Reuse them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All ADMN tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Keep Admins away from cases about people they are connected to, and make a second Admin approve large money decisions (SEC-10, SEC-11, D-14, module rules 3 and 6).

## 2. Context From Earlier Work
- `onboarding.kyc.register_conflict_checker(fn(admin, applicant) -> bool)`.
- Deals, contracts, startup owners and team members, `Dispute` parties; MKT-F04 `Purchase` (buyer, seller).
- Setting `dual_approval_amount_minor` = `{"USD": 100000}`; dispute status `awaiting_second_approval`; notification `dispute.decision_pending_approval`; `admin_ids(area)`.
- If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional
1. `coi.connections(admin, user_ids) -> list[Connection(kind, user_id)]` and `coi.is_connected(admin, user_ids) -> bool`. Kinds: `self`, `startup_team` (same startup, owner or member), `deal`, `contract`, `purchase`, `declared`.
2. Model `DeclaredConnection` (admin, user, note, created_by, removed_at) with `GET/POST/DELETE /admin/connections`: each Admin manages their own; a Super Admin manages all (ADMN-A7).
3. `coi.guard(admin, user_ids)` raises 403 `conflict_of_interest`, without naming the connection in the response, and writes an audit row.
4. Register the checker with KYC. Give the staffing block of F01 its real count: Admins unconnected to every party of a non-terminal contract.
5. Dual approval, generic for all money decisions (ADMN-A8). Model `ApprovalRequest`: `action`, `target_type`, `target_id`, `amount_minor`, `currency`, `payload`, `requested_by`, `reason`, `status` (`pending|approved|rejected|cancelled|expired`), `decided_by`, `decision_reason`, `executed_at`, `error`.
   - `approvals.needs_second(amount_minor, currency) -> bool`: true when the amount is **above** the threshold; a currency without a threshold always needs approval.
   - `approvals.register(action, area, parties_fn, execute_fn)`.
   - `approvals.submit(action, target, amount, payload, *, actor, reason)`: executes at once when no second approval is needed, otherwise creates a request.
   - `approvals.decide(request, decision, *, actor, reason)`.
6. `GET /admin/approvals?status=&cursor=`, `GET /admin/approvals/{id}`, `POST /admin/approvals/{id}/decision {decision: approve|reject, reason}`; queue `approvals`.

### Business and validation rules
- The approver holds the action's area, is not the requester (403 `second_approver_required`), and passes `coi.guard`.
- One pending request per `(action, target)`: 409 `approval_pending`.
- `execute_fn` runs once, after commit, outside the transaction, because it may call the payment provider. A failure is stored in `error`, and the action's own retry rules apply.
- A pending request expires after 14 days.
- A request stores the threshold used, so a later settings change does not alter it.

### Non-functional
- `is_connected` runs in at most five queries for any number of users.

### Out of scope
- Dispute decisions themselves (F08). Finding connections through names or addresses.

## 4. Design
- **One approval table instead of `DisputeApproval` only.** F08, F09 and F11 all need the same rule. A dispute's approvals are the rows with `target_type="dispute"`.
- **Declared connections.** Admin accounts have no deals of their own, so most real conflicts (family, former employer) are known only to the Admin.

## 5. Architecture Diagrams
```mermaid
flowchart TD
  D[Admin decision] --> C{connected to a party?}
  C -->|yes| X[403 conflict_of_interest]
  C -->|no| T{amount above threshold?}
  T -->|no| E[execute]
  T -->|yes| P[(ApprovalRequest pending)]
  P --> S[different, unconnected Admin]
  S -->|approve| E
  S -->|reject| R[back to review]
```

## 6. Implementation Steps
1. Write `coi.py` and the declared connections; register with KYC; run the ONBD suite.
2. Write `approvals.py`, model, endpoints, queue and expiry (beat, pinned test).
3. Run the checks and update the documents.

## 7. Done when
- [ ] `make lint` is clean. The full suite is green with fakes forced (your `infra/.env` may select real providers): `PROVIDER_EMAIL=fake PROVIDER_PUSH=fake PROVIDER_LLM=fake PROVIDER_OAUTH_GOOGLE=fake PROVIDER_OAUTH_LINKEDIN=fake make test`.
- [ ] `python manage.py makemigrations --check` reports no changes.
- [ ] Shell: an Admin who is a team member of a startup is connected to its owner; an Admin with no links is not.
- [ ] An Admin with a declared connection gets 403 on that person's KYC decision.
- [ ] Shell: 100,000 executes at once, 100,001 waits; the requester cannot approve it.
- [ ] Approving twice executes once.
- [ ] `/api/v1/schema` lists `admin_approvals`, `admin_approval_decision`, `admin_connections`.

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
