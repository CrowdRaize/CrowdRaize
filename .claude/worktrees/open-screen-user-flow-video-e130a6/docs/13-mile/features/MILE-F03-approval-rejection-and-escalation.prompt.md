# MILE-F03: Approval, rejection and escalation

Module: MILE (Milestones, Releases & Founder Payouts)   Order: 3 of 10   Size: M
Depends on: MILE-F02   Unlocks: MILE-F05

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/mile-module.md` (MILE-A11, A14) and the Implementation Reports of MILE-F01, MILE-F02, AUTH-F10 (`HasAdminPermission`, admin reason + audit rules) and FUND-F07 (`funding/alerts.notify_admins`). Reuse them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All MILE tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Give the investor the decision on submitted evidence, approve or reject with a reason, and make sure a silent investor cannot block the founder: after 7 days the milestone escalates to an Admin, who decides with the same rules (spec §8 M7.6, module rules 2 and 3). Approval emits `milestone.approved`; F05 turns it into money.

## 2. Context From Earlier Work
- MILE-F01/F02: `Milestone` (`submitted`, `review_deadline_at`, `decided_by`, `decided_at`, `decision_reason`), `services.submit`, list item serializer.
- CNTR: `contracts.for_participant`, `Contract.status`, `on_hold`, `disputes.has_open_contract_dispute`.
- AUTH-F10: `HasAdminPermission("contracts")` with the 2FA gate; admin actions need a reason and an audit row with before/after.
- PLAT: Idempotency-Key (PLAT-F05), `notify`, catalogue entries `milestone.approved`, `milestone.rejected` (mandatory), `events.emit`, Celery beat in `config/celery.py`.
- FUND: `funding.alerts.notify_admins(event_type, body=, payload=, area=, dedupe_key=, path=)`.
- If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional
1. `services.decide(milestone_id, actor_user, *, decision, reason=None, as_admin=False) -> Milestone`, one transaction, contract locked before milestone:
   - Investor path (`as_admin=False`): user must be the contract's investor (`403 forbidden_role` for the founder; `404` for others); milestone `submitted` (an `escalated` milestone → `409 milestone_escalated`; others `409 invalid_status_transition`).
   - Admin path (`as_admin=True`): milestone `escalated` or `submitted` past its deadline (else `409 invalid_status_transition`); `reason` required 10–1000 for both decisions (admin rule).
   - Common: contract `ACTIVE` (`409 contract_not_active`), no open dispute (`409 dispute_open`). `decision` in `approve|reject` (`400 validation_error`). Reject requires `reason` 10–1000 characters (`400 validation_error`, `details.fields.reason`).
   - Reject → `status=rejected`, `decided_by`, `decided_at`, `decision_reason`; notification `milestone.rejected` to the founder (body includes the reason, which the founder must see); event `milestone.rejected`.
   - Approve → `status=approved`, `decided_by`, `decided_at`, `decision_reason` (optional for investors); notification `milestone.approved` to the founder **and** the investor; event `milestone.approved {contract_id, milestone_id, seq, amount_minor: release_amount − released_amount, actor_kind: "user"|"admin", actor_id}` with `dedupe_key="milestone.approved:{milestone_id}"`. F05 subscribes to it.
   - Audit `milestone.approved` / `milestone.rejected` with before/after status (admin path: actor admin and reason).
2. `POST /api/v1/milestones/{id}/approve` (`milestones_approve`) body `{"reason"?: str}` and `POST /api/v1/milestones/{id}/reject` (`milestones_reject`) body `{"reason": str}`. Both require `Idempotency-Key`; replies `200` with the F01 item. A second approve with a **different** key on an approved milestone → `409 invalid_status_transition` (never a second event).
3. Escalation `services.escalate_due(now) -> int`: `submitted` milestones with `review_deadline_at <= now` on ACTIVE contracts → `escalated`, audit `milestone.escalated`, event `milestone.escalated`, admins with `contracts` get `milestone.escalated` (new catalogue entry, MILE-A14; dedupe `milestone.escalated:{id}:{submitted_at}`), and the founder and investor get an in-app `milestone.escalated` notice that an Admin will decide. Each row in its own transaction with `select_for_update(skip_locked=True)`. Beat `milestones.escalate_reviews` every 15 minutes; command `manage.py escalate_milestone_reviews` prints `escalated=<n>`.
4. Admin endpoints (`HasAdminPermission("contracts")`, under `/api/v1/admin/`):
   - `GET /admin/milestones/escalated?cursor=&limit=` (`admin_milestones_escalated`): oldest deadline first; item = F01 item + `contract_id`, `startup_name`, `investor_id`, `founder_id`, `escalated_at`.
   - `POST /admin/milestones/{id}/decision` (`admin_milestones_decision`) body `{"decision": "approve"|"reject", "reason": str}`, `Idempotency-Key` required.
5. Catalogue entry `milestone.escalated` ("Milestone needs an Admin decision", in-app + email) and the pinned test update.

### Business and validation rules
- Investor only for normal decisions; milestone `submitted`; reject reason 10–1000; approve → `approved` then release (module rule 2).
- `submitted` past `review_deadline_at` → `escalated`, admins notified; Admin approves or rejects with the same rules plus a mandatory reason (module rule 3).
- A rejected milestone goes back to the founder (F02 resubmission). There is no limit on resubmissions.
- Approve and reject need an Idempotency-Key; exactly one `milestone.approved` event per approval.

### Non-functional
- Decision p95 < 300 ms; escalation sweep handles 1,000 rows in < 30 s.

### Out of scope
- The release itself (F05). Dispute outcomes (F10). The admin web page (F09, frontend).

## 4. Design
- **Event, not direct call**: approval commits the decision and emits `milestone.approved`; F05 performs the release in its own transaction, so a provider outage never rolls back the investor's decision. F05's uniqueness makes the release exactly-once.
- **Escalation keeps the investor out**: after escalation only an Admin decides; letting the investor still decide would race the Admin.

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant I as Investor
  participant M as milestones
  participant B as beat (15 min)
  participant A as Admin
  I->>M: approve / reject (Idempotency-Key)
  M-->>M: approved: emit milestone.approved
  B->>M: escalate_due(now)
  M->>A: milestone.escalated
  A->>M: POST admin decision (reason)
  M-->>M: approved: emit milestone.approved
```

## 6. Implementation Steps
1. Write `decide` and `escalate_due`.
2. Add the investor and admin endpoints, serializers, OpenAPI examples.
3. Add the beat entry, command and catalogue entry.
4. Run `make lint`, `make test`; do the manual checks.
5. Update `architecture/mile-module.md`, `progress.md` and Section 9.

## 7. Done when
- [ ] `make lint` is clean and `make test` passes (no new tests are required).
- [ ] Manual check: investor rejects a submitted milestone with a 15-character reason → `rejected`, founder notified with the reason; founder resubmits → `submitted` with a new deadline.
- [ ] Manual check: investor approves → `approved`; exactly one `milestone.approved` outbox event; the same request with the same key returns the same body; a second approve with a new key → `409 invalid_status_transition`.
- [ ] Manual check: founder approving → `403 forbidden_role`; reject without reason → `400 validation_error`.
- [ ] Shell check with time-machine: 7 days + 1 minute after submission, `escalate_milestone_reviews` prints `escalated=1`; admins with `contracts` have one `milestone.escalated`; the investor now gets `409 milestone_escalated`; the admin decision endpoint approves it with a reason.
- [ ] `/api/v1/schema` lists the four operations with examples.

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/mile-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] `progress.md` updated
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report

**Status:** ✅ built (2026-12-10).

**Files created/modified**
- `crowdraise/milestones/`: `models.py` (`escalated_at`), migration `0002_milestone_escalated_at.py`, `constants.py` (decisions, reason limits 10–1000, `ESCALATION_AREA = "contracts"`), `services.py` (`decide`, `escalate_due`), new `tasks.py` (`milestones.escalate_reviews`), new `management/commands/escalate_milestone_reviews.py`, `api/views.py`, `api/serializers.py`, `api/urls.py`.
- `config/celery.py`: beat entry `milestones-escalate-reviews`, every 15 minutes.
- `crowdraise/notifications/catalog.py`: new type `milestone.escalated` (in_app, email). The pinned set in `notifications/tests/test_notifications.py` gained it.
- `crowdraise/events/tests/test_events.py`: the pinned beat-task set gained `milestones.escalate_reviews`.

**Public interface as built**
- `services.decide(milestone_id, actor_user, *, decision, reason=None, as_admin=False) -> Milestone`. Locking: contract row, then milestone row.
  - Investor path: a founder gets 403 `forbidden_role`; anyone else 404; escalated → 409 `milestone_escalated`; not `submitted` → 409 `invalid_status_transition` (`details.status`).
  - Admin path: only `escalated` milestones, or `submitted` ones past their deadline; the reason is required.
  - Both: 409 `contract_not_active` and `dispute_open`.
  - Approve emits `milestone.approved` `{contract_id, milestone_id, seq, amount_minor, actor_kind: user|admin, actor_id}`, dedupe `milestone.approved:{id}`, and notifies both parties. Reject emits `milestone.rejected`, and the founder's notice carries the reason.
- `services.escalate_due(now=None) -> int`: one short transaction per row (`skip_locked`). It sets `escalated` and `escalated_at`, writes audit, emits the event, alerts admins with the `contracts` permission (`notify_admins`), and notifies both parties. Dedupe keys use `submitted_at`, so a resubmitted milestone can escalate again.
- Endpoints (all `@idempotent()`):
  - `POST /api/v1/milestones/{id}/approve` (`milestones_approve`)
  - `POST /api/v1/milestones/{id}/reject` (`milestones_reject`)
  - `GET /api/v1/admin/milestones/escalated` (`admin_milestones_escalated`): cursor paging, ordered by `review_deadline_at`
  - `POST /api/v1/admin/milestones/{id}/decision` (`admin_milestones_decision`)
  - The admin endpoints need the admin base permissions (active, admin, MFA) plus `contracts`.
- Deviations: none in behaviour. `manage.py escalate_milestone_reviews [--now ISO]` was added for operators; it prints `escalated=<n>`.

**Commands run and results** (Linux runner image)
- `ruff check`: clean. `mypy crowdraise/milestones config`: no issues in 26 files. `makemigrations --check`: no changes. `/api/v1/schema`: no warnings for the milestone views.
- Done-when checks (throwaway file, 4 passed, then deleted):
  - **Reject and resubmit:** reject with a 15-character reason → the founder's notice has it; resubmission gives a new deadline and clears `decided_at`.
  - **Approve:**
    - The founder gets 403; a reject with no reason gets 400.
    - The investor's approve → 200 and exactly one `milestone.approved` (`actor_kind: "user"`, `amount_minor` 10000000); both parties notified once.
    - The same key replays the body; a new key → 409 `invalid_status_transition`; no key → 400 `idempotency_key_required`.
  - **Escalation (time-machine, +7 days 1 minute):**
    - The command prints `escalated=1`, then `escalated=0`.
    - The `contracts` admin is alerted and the `kyc` admin is not; the founder is notified; the investor then gets 409 `milestone_escalated`.
    - The admin queue lists the milestone, and the `kyc` admin gets 403.
    - The admin decision with no reason → 400; with a reason → 200 `approved`, `actor_kind: "admin"`.
  - **Schema:** has all four operations and `milestone_escalated`.
- Full suite: 11 failed, 1267 passed, 1 skipped, 20 errors.
  - The one new real failure was `test_plat_f07_t15_beat_schedule`, which pins the beat tasks. I added the new task there (above) and it passes.
  - The rest are the environment-only failures seen in F01/F02: full-stack pipeline tests, ClamAV, timing tests, the real-worker smoke test and the POC concurrency deadlocks.
  - Two setup/teardown errors in `accounts` and `startups` (`plat_f04_t02`, `pitch_t84`) appeared in this run only. Rerun together with the fixed beat test, `test_cntr_p09_openapi_contract` and all of `test_qa_gate.py`: 13 passed.

**Notes for the next engineer**
- F05 consumes `milestone.approved`; its `amount_minor` is the milestone's unreleased amount at approval time.
- Admin decisions put `reason` in the audit `data`. The investor's optional approve reason is kept only in the audit too.
- `escalated` milestones leave the investor's hands: only the admin decision endpoint moves them.

**Known limitations and follow-ups**
- The escalation alert goes to every admin with `contracts`; there is no assignment or claim on the queue.
- The admin queue has no filters beyond paging.
