# ADMN-F12: PoC upgrade approvals and takedown control

Module: ADMN (Admin Panel & Dispute Resolution)   Order: 12 of 15   Size: S
Depends on: ADMN-F05, POC-F12   Unlocks: ADMN-F18

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/admn-module.md` (ADMN-A40) and the Implementation Reports of POC-F12 (upgrades), POC-F10 (takedown) and ADMN-F05. Reuse them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All ADMN tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Let an Admin decide PoC upgrade requests while the upgrade tier is switched on, and lift a takedown (§8 M15.9, D-22).

## 2. Context From Earlier Work
- `poc.upgrades.list_upgrade_requests(status)`, `poc.upgrades.decide_upgrade(upgrade, decision, actor, reason)` (reason 1 to 500; the flag `UPGRADE_TIER_ENABLED` is checked again inside); `poc.publishing.clear_takedown`.
- `HasAdminPermission("poc")`; ADMN-F05 `restore` for `poc_site`.
- If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional
1. `GET /admin/poc-upgrades?status=&cursor=`: startup, owner, reason, expected cost, age. `GET /admin/poc-upgrades/{id}`.
2. `POST /admin/poc-upgrades/{id}/decision {decision: approve|reject, reason}` with `Idempotency-Key`.
3. `POST /admin/pocs/{poc_id}/clear-takedown {reason}`.
4. `GET /admin/pocs/takedowns?cursor=`: PoCs taken down, with their case.
5. Queue `poc_upgrades`, returned only while the flag is on.

### Business and validation rules
- Flag off: the list is empty with `enabled: false`; a decision → 409 with POC's error code.
- Reason 10 to 500 characters.
- A takedown that came from a moderation case still open for appeal → 409 `appeal_open`: the appeal decides. After a final decision only a Super Admin may clear it.
- Clearing doesn't publish the PoC again; the founder does that.
- `coi.guard` for the startup's owner and team.

### Non-functional
- Constant query count.

### Out of scope
- Costs and running of the upgraded container (POC).

## 4. Design
- **No second path around an appeal.** Without the 409, an Admin could undo a colleague's decision silently.

## 5. Architecture Diagrams
```mermaid
flowchart LR
  U[upgrade request] --> Q{flag on?}
  Q -->|no| N[empty queue]
  Q -->|yes| A[Admin] --> D[poc.decide_upgrade]
  T[takedown] --> C{appeal possible?}
  C -->|yes| P[409 appeal_open]
  C -->|no| S[Super Admin clears]
```

## 6. Implementation Steps
1. Write the views over POC's services and register the queue.
2. Run the checks and update the documents.

## 7. Done when
- [ ] `make lint` is clean. The full suite is green with fakes forced (your `infra/.env` may select real providers): `PROVIDER_EMAIL=fake PROVIDER_PUSH=fake PROVIDER_LLM=fake PROVIDER_OAUTH_GOOGLE=fake PROVIDER_OAUTH_LINKEDIN=fake make test`.
- [ ] `python manage.py makemigrations --check` reports no changes.
- [ ] Manual check with the flag on: approve one request and reject another; the founder is notified.
- [ ] With the flag off: `enabled: false` and the queue is absent from the overview.
- [ ] Clearing a takedown during the appeal window → 409 `appeal_open`.
- [ ] An Admin without `poc` → 403.
- [ ] `/api/v1/schema` lists `admin_poc_upgrades`, `admin_poc_upgrade_decision`, `admin_poc_takedowns`, `admin_poc_clear_takedown`.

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
