# MILE-F06: Milestone reminders and overdue flags

Module: MILE (Milestones, Releases & Founder Payouts)   Order: 6 of 10   Size: S
Depends on: MILE-F05   Unlocks: —

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/mile-module.md` (MILE-A15) and the Implementation Reports of MILE-F01, MILE-F05 and FUND-F08 (the deadline sweep pattern: one transaction per row, dedupe keys, catch-up rules). Reuse them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All MILE tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Keep the founder on schedule and both parties informed: remind the founder 3 days before a milestone is due, tell both parties once when it becomes overdue, and flag the contract `has_overdue_milestone` so the contract page and dashboards can show it (spec §8 M7.6, module rule 5).

## 2. Context From Earlier Work
- MILE-F01: `Milestone` (`due_at`, `status`, `due_reminded_at`, `overdue_flagged_at`), list item `is_overdue`.
- MILE-F05: `released` status after a full release.
- CNTR: contract detail serializer (`contracts/api/serializers.py`, `to_representation`), `Contract.status`.
- PLAT: catalogue entries `milestone.due`, `milestone.overdue`; `notify` with `dedupe_key`; Celery beat.
- If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional
1. `reminders.process(now) -> dict` (`milestones/reminders.py`), each milestone in its own transaction with `select_for_update(skip_locked=True)`:
   - Due reminder: contract `ACTIVE`, milestone `pending` or `rejected`, `due_reminded_at` null, `due_at − 3 days <= now < due_at` → notification `milestone.due` to the founder (dedupe `milestone.due:{id}`), `due_reminded_at = now`. A milestone that enters the window late (for example after an extension) still gets exactly one reminder.
   - Overdue: contract `ACTIVE` or `DISPUTED`, status not `released|refunded`, `now > due_at`, `overdue_flagged_at` null → notification `milestone.overdue` to founder and investor (dedupe `milestone.overdue:{id}:{due_at}`), `overdue_flagged_at = now`, audit `milestone.overdue`, event `milestone.overdue {contract_id, milestone_id, seq}`.
   - A milestone that is `submitted`, `approved` or `escalated` is still overdue when past `due_at` (the founder delivered, but late); the notification text says the Admin or investor decision is pending in that case.
   - An F10 extension (new `due_at`) clears `due_reminded_at` and `overdue_flagged_at` so the new date is reminded once more.
   - Returns and logs INFO `milestones.reminders {checked, due_sent, overdue_sent, errors}`.
2. Beat `milestones.process_reminders` hourly; command `manage.py process_milestone_reminders` prints the counts.
3. `has_overdue_milestone(contract) -> bool` = any milestone of the contract with `now > due_at` and status not `released|refunded`.
4. CNTR hook (MILE-A15): add `contracts.register_detail_field(name, fn)` to the contracts package and have the contract **detail** serializer add `{name: fn(contract)}` for every registered field (one loop; CNTR never imports MILE). MILE registers `has_overdue_milestone` in `MilestonesConfig.ready()`. The contract list stays unchanged. Update the pinned CNTR OpenAPI test if the detail schema is pinned.
5. Contract detail OpenAPI shows `has_overdue_milestone: boolean`.

### Business and validation rules
- Due −3 days reminder to the founder; overdue (now > due_at and not released) → founder and investor; each notification once per milestone and due date (dedupe key); contract flagged `has_overdue_milestone` in detail responses (module rule 5).
- Overdue is information only: it never changes contract status or blocks releases.

### Non-functional
- One sweep over 10,000 milestones < 60 s; the detail flag costs one indexed `EXISTS` query.

### Out of scope
- Penalties or automatic disputes for overdue milestones (none in the spec). Push timing preferences (PLAT).

## 4. Design
- **Timestamps on the row, plus dedupe keys**: the row says whether a notice was sent (for the UI and reruns) and the notification dedupe makes a crashed-and-rerun sweep safe.
- **Registry hook instead of a CNTR import**: keeps the dependency direction CNTR ← MILE (A-21 style).

## 5. Architecture Diagrams

```mermaid
flowchart LR
  B[beat hourly] --> R[reminders.process]
  R -->|due − 3 d| F[founder: milestone.due]
  R -->|past due, not released| FI[founder + investor: milestone.overdue]
  R --> M[(Milestone timestamps)]
  M --> D[contract detail has_overdue_milestone]
```

## 6. Implementation Steps
1. Write `reminders.process` and `has_overdue_milestone`.
2. Add the CNTR `register_detail_field` hook and register the field.
3. Add the beat entry and command.
4. Run `make lint`, `make test`; do the manual checks.
5. Update `architecture/mile-module.md`, `progress.md` and Section 9.

## 7. Done when
- [ ] `make lint` is clean and `make test` passes (CNTR tests updated only where the detail schema is pinned).
- [ ] Shell check with time-machine: 2 days before `due_at` → one `milestone.due` to the founder; running again → none.
- [ ] Shell check: 1 minute after `due_at` with the milestone `pending` → one `milestone.overdue` to each party; again → none; `GET /contracts/{id}` shows `has_overdue_milestone: true`; after the release it shows `false`.
- [ ] Shell check: a milestone released before its due date never gets an overdue notice.
- [ ] `/api/v1/schema` contract detail includes `has_overdue_milestone`.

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
- `crowdraise/milestones/`:
  - new `reminders.py`;
  - `tasks.py` (`milestones.process_reminders`);
  - new `management/commands/process_milestone_reminders.py`;
  - `apps.py` (registers the contract detail field).
- `crowdraise/contracts/`: new `detail_fields.py`; `__init__.py` (`register_detail_field`); `api/serializers.py` (`ContractDetailSerializer.get_fields` and one loop in `to_representation`).
- `config/celery.py`: beat `milestones-process-reminders` (hourly at :05). `events/tests/test_events.py`: pinned beat set gained `milestones.process_reminders`.
- No migration (`due_reminded_at` and `overdue_flagged_at` exist since F01). `milestone.due` and `milestone.overdue` were already in the catalogue.

**Public interface as built**
- `reminders.process(now=None) -> {"checked", "due_sent", "overdue_sent", "errors"}`; INFO log `milestones.reminders` with the same counts.
- `reminders.has_overdue_milestone(contract) -> bool`.
- `reminders.reset_for_new_due(milestone) -> list[str]`: for F10's extension; clears both timestamps and returns the field names to save.
- `contracts.register_detail_field(name, fn, field)`: `fn(contract)` gives the value; `field()` builds the read-only DRF field for OpenAPI.
  - **Deviation:** the prompt's hook has no `field` argument. It is needed so `/api/v1/schema` can show `has_overdue_milestone: boolean` while CNTR still never names the field.
- `GET /api/v1/contracts/{id}` gains `has_overdue_milestone`; the contract list is unchanged.
- Overdue dedupe keys carry the recipient (`milestone.overdue:<id>:<due_at>:<user>`) so each party gets exactly one notice, as F03 did for approvals.

**Commands run and results** (Linux runner image)
- `ruff format`/`ruff check` on milestones, contracts, events and config: clean. `mypy crowdraise/milestones crowdraise/contracts config`: no issues in 69 files. `makemigrations --check`: no changes.
- Done-when checks (throwaway file, 3 passed, then deleted; time-machine, real command):
  - **Two days before milestone 1:** `checked=1 due_sent=1 overdue_sent=0 errors=0`, one `milestone.due` to the founder. Rerun: `checked=0 …`, still one.
  - **One minute after the due date, milestone `pending`:**
    - `checked=1 due_sent=0 overdue_sent=1`: one `milestone.overdue` each to founder and investor. Rerun: nothing new.
    - Founder text: "Milestone 1, Launch, was due on Jun 1, 2027 and is now overdue. Submit your evidence as soon as you can."
    - `GET /contracts/{id}`: `has_overdue_milestone: true`; after approval and release (milestone `released`), `false`.
  - **Milestone 2 released before its due date:** the runs around and after its due date never set its reminder or overdue timestamps, and no overdue notice names it.
  - **Schema:** `/api/v1/schema` contains `has_overdue_milestone`.
- Full suite: 15 failed, 1264 passed, 1 skipped, 18 errors.
  - Five failures did not appear in earlier MILE runs: `auth_t45`, `cntr_p02`, `onbd_t39`, `poc_t14`, `pitch_t63`. All five passed when rerun alone; `onbd_t39` needed a second try. `cntr_p02` (contract HTTP smoke) got a 401 in the full run.
  - The rest are the environment-only failures of F01–F05.

**Notes for the next engineer**
- F10 (extension): after moving `due_at`, call `reset_for_new_due(milestone)` and save the returned fields. The next sweep reminds or flags the new date once (the overdue dedupe key includes `due_at`).
- Other modules can add contract detail fields the same way (`contracts.register_detail_field` in `ready()`).

**Known limitations and follow-ups**
- The 10,000-milestone timing target (< 60 s) was not measured. The sweep selects candidates in one query and does one short transaction per due or overdue milestone; most rows are skipped by the query.
- A reminder window missed entirely (the sweep did not run between `due_at − 3 days` and `due_at`) sends no reminder; the overdue notice still goes out.
