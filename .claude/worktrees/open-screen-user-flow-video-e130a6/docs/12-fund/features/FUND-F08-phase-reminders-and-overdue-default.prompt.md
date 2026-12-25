# FUND-F08: Phase reminders and overdue default

Module: FUND (Ledger, Held Payments & Contract Funding)   Order: 8 of 9   Size: M
Depends on: FUND-F07   Unlocks: FUND-F09

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/fund-module.md` (FUND-A2, A8) and the Implementation Reports of FUND-F04 (phases, `gate`, `FUNDING_GRACE_DAYS`), FUND-F05 (`phase.paid`), FUND-F07 and CNTR-F02/F04/F09 (`contracts.transition`, events `funding_defaulted`, `contract.cleared`, `on_hold`). Reuse `notify`, `contracts.transition`, `audit.record` and `alerts`. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All FUND tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Remind the investor before each payment is due, mark late payments, and end a contract whose funding never arrives, without ever penalising someone for a delay that is not theirs: an ACH payment that is still processing, a contract on hold, or payments switched off pause the clocks (spec M7 item 3 / FR7.1.2, D-9, A-12, §9 rows "Payment deadline + grace missed" and "Phase overdue beyond grace"). Default terminates the contract; F09 refunds what was paid.

## 2. Context From Earlier Work
- FUND-F04: `FundingPhase` (`due_at`, `status`, `reminders_sent`, `timer_resume_at`, `payment_started_at`, `blocked_reason`), `gate.enabled()`, `FUNDING_GRACE_DAYS`, `alerts`.
- CNTR-F02: `contracts.transition(contract_id, "funding_defaulted", actor, payload)` (AWAITING_FUNDING or PARTIALLY_FUNDED → TERMINATED); CNTR-F09: `contract.cleared` event when a hold is lifted; `Contract.on_hold`.
- PLAT-F16 catalogue: `phase.due_reminder`, `phase.overdue` (both mandatory). PLAT-F07 beat via `config/celery.py`.
- If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional (spec FR7.1.2, module rule 9, D-9)
1. Settings (env, documented in `infra/.env.example`): `FUNDING_GRACE_DAYS=7` (already read in F04), `ACH_PROCESSING_PAUSE_DAYS=10`, `FUNDING_TIMER_RESUME_HOURS=48`.
2. Beat task `funding.process_phase_deadlines` every 15 minutes in `funding/tasks.py` (also callable as `manage.py process_phase_deadlines [--now ISO]` for checks). It selects phases with status `scheduled` (with `opens_at <= now`), `instructions_sent`, `failed` or `overdue` whose contract is `AWAITING_FUNDING` or `PARTIALLY_FUNDED`, and handles each phase in its own transaction with the contract row and the phase row locked (contract first). One phase failing is logged and skipped, never stopping the batch.
3. **Pause rules** (any one pauses reminders, overdue marking and default for that phase; FUND-A8): the contract is `on_hold`; `gate.enabled()` is false (payments switched off); `phase.timer_resume_at` is in the future; the phase has `payment_started_at` set, status `instructions_sent`, and `now − payment_started_at < ACH_PROCESSING_PAUSE_DAYS` (an ACH debit is in flight; the confirmation is pending). Pausing writes nothing; it only skips.
4. **Resume after a hold**: `@events.subscribe("contract.cleared")` sets `timer_resume_at = now + FUNDING_TIMER_RESUME_HOURS` on every open phase of that contract (so a lifted hold never causes an immediate default). Idempotent.
5. **Reminders** (module rule 9): reminder points are `D−3`, `D−1` and `D0`, where `D` is the 00:00 UTC start of the phase's due date. For phases in `instructions_sent` or `failed` (and `scheduled` with `blocked_reason`), if `now` is at or after a reminder point not yet in `reminders_sent`: send **only the latest** such reminder, and add it and every earlier point to `reminders_sent` (so after downtime or a late-opened phase the investor gets one message, not three). Keys stored as `"d-3"`, `"d-1"`, `"d0"`. `notify(investor.id, "phase.due_reminder", body=…, payload={"contract_id","phase_id","seq","due_at"}, path=f"/contracts/{id}#payments", dedupe_key=f"phase.due_reminder:{phase.id}:{key}")`. Body: "Phase {seq} payment of {amount_due formatted} is due on {date} ({in 3 days | tomorrow | today})." No reminders for `paid`, `cancelled`, `refunded` phases or once `overdue`.
6. **Overdue** (FUND-A8; differs from the module.md wording "overdue after due + grace" because the frontend shows the Overdue chip with a grace countdown): when `now > phase.due_at` and the phase is not paused, set `status="overdue"` (keep `failure_*` fields), `audit.record(action="funding.phase_overdue", target_type="funding_phase", …)`, emit `phase.overdue {contract_id, phase_id, seq}`, and `notify` the investor **and** the founder `phase.overdue` (dedupe `phase.overdue:{phase.id}`): investor body "Phase {seq} payment is overdue. If it is not paid by {grace_ends_at date}, the contract will end and any money already held will be refunded."; founder body "The investor's payment for phase {seq} is overdue." An overdue phase can still be paid (investors can request new instructions, F04); paying it makes it `paid` normally.
7. **Default** (module rule 9, D-9): when `now > max(phase.due_at + FUNDING_GRACE_DAYS days, phase.timer_resume_at or due_at)`, the phase is `overdue` (or becomes so in the same run) and not paused, call `contracts.transition(contract_id, "funding_defaulted", actor=<CNTR system actor>, payload={"refund": "full", "phase_id": …, "seq": …, "reason": "funding_default"})`. At most one transition per contract per run (several overdue phases still mean one default). `illegal_transition` because the contract already moved on (paid in the meantime, terminated by someone else) is logged at INFO and skipped. On success `audit.record(action="funding.default", …)` and `notify` both parties with the existing catalogue type `contract.state_changed` is sent by CNTR; this feature adds no extra notification. The refund is performed by F09 reacting to the `TERMINATED` event.
8. Catch-up safety: the task is idempotent and can run any number of times; `reminders_sent`, the `overdue` status and CNTR's transition guard prevent repeats.
9. Logging: INFO `funding.deadlines {checked, reminders, overdue, defaulted, paused}` per run; never log notification bodies.

### Business and validation rules
- Reminders at due −3 d, −1 d and 0 d, each sent once (rule 9). Grace is 7 days (`FUNDING_GRACE_DAYS`, A-12, D-9). Default → contract TERMINATED with the held payment refunded (rule 9, §9).
- Timers pause while an ACH confirmation is pending, while the contract is on hold, and while payments are switched off (spec acceptance "Timers pause while a confirmation is pending"); after a hold clears, 48 hours pass before a default can happen.
- Nothing here moves money; it only sends reminders, marks status and fires `funding_defaulted`.

### Non-functional
- One run over 10,000 open phases finishes in < 60 s; a run with nothing to do < 1 s.

### Out of scope
- Refunding after default (F09). Changing grace per contract (not required). Any new endpoint (phase fields are already in `GET phases`).

## 4. Design
- **One beat task for everything** (reminder, overdue, default) with explicit pause rules, instead of per-phase scheduled jobs: it survives restarts and needs no cleanup when a phase is paid.
- **Latest-reminder-only catch-up** avoids message bursts after downtime.
- **Overdue at the due date, default after grace** gives the investor a visible warning period, as the frontend copy assumes ("If it isn't paid within {grace_days} days of the due date…").

## 5. Architecture Diagrams

```mermaid
stateDiagram-v2
  [*] --> Open: phase issued
  Open --> Reminded: D-3, D-1, D0 (once each)
  Open --> Overdue: now after due_at
  Reminded --> Overdue: now after due_at
  Overdue --> Paid: payment succeeds
  Overdue --> Defaulted: due_at + 7 days passed, not paused
  Defaulted --> [*]: funding_defaulted, TERMINATED, refund (F09)
  Open --> Paused: ACH processing, hold, switch off
  Paused --> Open: condition ends
```

```mermaid
flowchart TD
  B[beat every 15 min] --> S[select open phases]
  S --> P{paused?}
  P -- yes --> SK[skip]
  P -- no --> R[latest reminder once]
  R --> O{after due_at?}
  O -- yes --> OV[mark overdue, notify both]
  OV --> G{after due + grace?}
  G -- yes --> D[contracts.transition funding_defaulted]
```

## 6. Implementation Steps
1. Add the three env settings and the `contract.cleared` handler.
2. Write the phase selection, pause evaluation and locking.
3. Implement reminder points, overdue marking and the default call.
4. Add the beat entry and the management command with `--now`.
5. Run `make lint`, `make test`; do the manual checks with a time machine or `--now`.
6. Update `architecture/fund-module.md`, `progress.md` and Section 9.

## 7. Done when
- [ ] `make lint` is clean and `make test` passes (no new tests are required for this feature).
- [ ] Manual check (`process_phase_deadlines --now`): with a phase due in 2.5 days only the `d-3` reminder exists and `reminders_sent=["d-3"]`; at due −20 hours, `d-1` is sent and `reminders_sent` holds `d-3`, `d-1`; no message is sent twice when the command is run repeatedly.
- [ ] Manual check: a phase first opened 12 hours before its due date receives one reminder (`d-1`), with `d-3` and `d-1` recorded.
- [ ] Manual check: 1 minute after `due_at` the phase is `overdue` and investor and founder each have one `phase.overdue` notification; running again adds none.
- [ ] Manual check: 7 days + 1 minute after `due_at` the contract becomes TERMINATED through `funding_defaulted` (CNTR history shows actor kind system); a contract with two overdue phases gets one transition.
- [ ] Manual check: with `payment_started_at` set 3 days ago the phase is not marked overdue or defaulted; set 11 days ago it is. A contract `on_hold` is skipped; after `contract.cleared` nothing defaults for 48 hours. With `HELD_PAYMENTS_ENABLED=false` and a non-fake provider (mocked) nothing is processed.
- [ ] Manual check: paying an overdue phase (`simulate_success`) before the grace ends marks it `paid` and the contract continues.

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/fund-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] `progress.md` updated
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report

**Files created/modified**
- `apps/core/crowdraise/funding/deadlines.py`: the deadline run (selection, pause rules, reminders, overdue, default) and `resume_after_hold`.
- `funding/tasks.py`: `funding.process_phase_deadlines`. `funding/management/commands/process_phase_deadlines.py`: `[--now ISO]`, prints the run counts.
- `funding/events.py`: `contract.cleared` → `resume_after_hold`.
- `funding/constants.py`: `PAYABLE_WITH_REQUEST`, `DEADLINE_STATUSES`, `REMINDER_STATUSES`, `REMINDER_POINTS`, `REMINDER_LOOKAHEAD_DAYS`, `DEFAULT_REASON`.
- `funding/services.py`, `funding/api/views.py`: an overdue phase keeps `overdue` when instructions are re-issued, and its live request is reused and shown (see deviations).
- `config/celery.py`: beat `funding-process-phase-deadlines` (every 15 minutes). `config/settings.py`, `infra/.env.example`: `ACH_PROCESSING_PAUSE_DAYS` (10), `FUNDING_TIMER_RESUME_HOURS` (48).
- `crowdraise/events/tests/test_events.py`: `funding.process_phase_deadlines` added to the pinned beat schedule.
- `docs/12-fund/architecture/fund-module.md`, `docs/12-fund/architecture/progress.md`.

**Public interface as built**
- `deadlines.process(now=None) -> RunStats(checked, reminders, overdue, defaulted, paused, errors)`; `deadlines.process_phase(phase_id, now, switch_on, stats)`; `deadlines.pause_reason(contract, phase, now, switch_on) -> str`; `deadlines.due_reminder(phase, now)`; `deadlines.grace_ends_at(phase)`, `deadlines.default_at(phase)`; `deadlines.resume_after_hold(contract_id, now=None)`.
- Task `funding.process_phase_deadlines`; `manage.py process_phase_deadlines [--now 2027-01-15T12:00Z]` → `checked=… reminders=… overdue=… defaulted=… paused=… errors=…`.
- Deviations and their reasons:
  - **Default payload:** `{"phase_seq", "refund": "remaining", "phase_id", "seq", "reason": "funding_default"}`. CNTR-F02's schema requires `phase_seq` and `refund == "remaining"`; the spec's `"refund": "full"` would be refused. "Remaining" is everything still held, which is all of it before any release.
  - **ACH pause also for `overdue` phases:** F05 records `payment_started_at` on `instructions_sent` and `overdue` phases, so a debit started after the due date also pauses default (spec acceptance "Timers pause while a confirmation is pending").
  - **Overdue stays overdue:** F04's `issue_instructions` reset any phase to `instructions_sent`, so re-issuing instructions would have hidden the overdue state and the grace countdown. It now keeps `overdue`, reuses a live request of an overdue phase, and the instructions endpoint shows it as live.
  - **Reminders stop at `due_at`:** once the due time has passed the phase gets the overdue message, not a reminder.
  - Selection only takes phases due within 4 days of `now`; anything due later cannot need a reminder, overdue or default yet.
  - `resume_after_hold` keeps the later of the stored and the new resume time.
  - **Section 7's "due −20 hours" check:** with the spec's own definition (`D` = 00:00 UTC of the due date), 20 hours before a phased due time of 23:59:59 is already on the due date, so `d0` is sent. The check was done with a due time of 15:00, where −20 hours falls on the day before.

**Commands run and results**
- `makemigrations --check --dry-run`: `No changes detected`. `ruff format` / `ruff check --fix` on funding, config and events: `All checks passed!`. `mypy crowdraise/funding config`: `Success: no issues found in 42 source files`.
- Section 7 checks (throwaway pytest file running `process_phase_deadlines --now`, deleted afterwards), `3 passed`:
  - Due in 2.5 days: `reminders=1`, `reminders_sent=["d-3"]`, 1 notification; repeated run: still 1. Due −20 hours (15:00 due time): `["d-3", "d-1"]`, 2 notifications, body "Phase 1 payment of USD 101,005.00 is due on 2026-12-18 (tomorrow)."; repeated: still 2. A phase seen first 12 hours before an 08:00 due time: one message, `["d-3", "d-1"]`.
  - 1 minute after `due_at`: `overdue=1`, phase `overdue`, investor 1 and founder 1 `phase.overdue` ("…If it is not paid by 2026-12-29, the contract will end and any money already held will be refunded."); repeated: no more. Re-issuing instructions kept `overdue`; `simulate_success` → phase `paid`, contract `COOLING_OFF`.
  - 7 days + 1 minute after `due_at`: `defaulted=1`, contract `TERMINATED`, history `funding_defaulted` with actor kind `system`; the phase is then `cancelled` by F04's TERMINATED handler. A phased contract with two overdue phases: one `funding_defaulted` transition.
  - `payment_started_at` 3 days before: `paused=1`, nothing changed; 11 days before: overdue and defaulted. Contract on hold: `paused=1`. After `clear_hold`: `timer_resume_at` 48.0 hours ahead; a run 1 hour later paused, a run 49 hours later defaulted. `HELD_PAYMENTS_ENABLED=false` with the provider mode mocked to `stripe`: `gate.enabled()` False, `paused=1`, nothing changed.
- Not measured: the 10,000-phase timing target (no large data set was built); the candidate query is one indexed filter and each phase costs one short transaction.
- Full suite (5 batches): 1,049 tests collected, 1,031 passed, 1 skipped, 5 failed, 12 errors. `test_p07` (ClamAV) and `test_auth_t51` (argon2 timing) failed, and the 12 errors are the known setup errors (AI-service and real-time venvs). The other three (`test_onbd_t39_submit_guards`, `test_pitch_t30_progress_and_next_action`, `test_pitch_t70_code_check_rules`; none touch funding) failed only under the long batch run; rerun on their own three times: `3 passed` each time. The updated beat test passes.

**Notes for the next engineer**
- F09 refunds after `funding_defaulted` by reacting to the contract becoming `TERMINATED` (payload `refund="remaining"`).
- To test deadlines, set `due_at` and run `process_phase_deadlines --now <ISO>`; the run is idempotent.
- A phase is overdue from `due_at`; the contract defaults at `due_at + FUNDING_GRACE_DAYS` (or `timer_resume_at` if later).

**Known limitations and follow-ups**
- Pauses only skip: a long hold or ACH delay that ends after the grace period can lead to a default 48 hours after a hold clears, or at the next run after an ACH pause ends, without an extra warning.
