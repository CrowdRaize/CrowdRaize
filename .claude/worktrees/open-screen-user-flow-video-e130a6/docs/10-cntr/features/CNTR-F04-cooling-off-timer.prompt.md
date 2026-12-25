# CNTR-F04: Cooling-off timer

Module: CNTR (Contract Core & State Machine)   Order: 4 of 8   Size: M
Depends on: CNTR-F02   Unlocks: CNTR-F05

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/cntr-module.md` (including "Rules from spec v1.5", "Module assumptions" and "Assumptions about other modules") and the Implementation Reports of CNTR-F01, CNTR-F02, CNTR-F03 and PLAT-F16. Reuse `contracts.transition`, `register_enter_hook`, `Actor.system()`, `notify`, `events.emit` and the Celery beat registry in `config/celery.py`. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All CNTR tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Give every funded contract its cooling-off period (14 days by default, A-12) and end it automatically: when a contract enters `COOLING_OFF` the end time is fixed and both parties are told; a beat task moves due contracts to `ACTIVE` unless a dispute is open or the contract is on hold (FR7.1.4, module rule 6, spec §9). No money can be released during cooling-off; that is enforced by `can_release` (CNTR-F07) because it requires `ACTIVE`.

## 2. Context From Earlier Work
- CNTR-F01: `Contract.cooling_off_days`, `cooling_off_started_at`, `cooling_off_ends_at` (null until now), partial index on `(cooling_off_ends_at)` for `COOLING_OFF`.
- CNTR-F02: `transition`, `register_enter_hook(status, fn)` (runs in the transition's transaction after the status update), `Actor.system()`, guards for `cooling_off_elapsed` (hold, time, open dispute), `EVENT_LABELS`.
- PLAT-F07: `events.emit`; PLAT-F16: `notify` and catalogue entries `cooling_off.started` and `cooling_off.ended` (I, P, not mandatory, spec §11). PLAT beat registry in `config/celery.py`; `time-machine` in tests.
- If any of these is missing or named differently, stop and report (for names owned by NEGO, AUTH or ONBD that were planned in parallel, adapt the call site, record the difference in your report and do not change the other module).

## 3. Requirements

### Functional (FR7.1.4, module rules 4 and 6, D-18)
1. Enter hook for `COOLING_OFF` (registered in `AppConfig.ready()`; runs inside the transition):
   - If `cooling_off_started_at` is null (first entry): set `cooling_off_started_at = now` and `cooling_off_ends_at = now + timedelta(days=contract.cooling_off_days)`. The value of `cooling_off_days` is the snapshot value from F01 (default 14).
   - If it is already set (re-entry after a dispute returns the contract to `COOLING_OFF`, CNTR-A8): change nothing; the timer is wall-clock and is **not** paused or extended by a dispute.
   - On first entry only: `events.emit("cooling_off.started", {"contract_id", "ends_at"}, dedupe_key=f"cooling_off.started:{id}")` and `notify` both parties (`cooling_off.started`, body "Cooling-off period started. It ends on {date}. Your payment stays held and nothing is released during this time.", `path=/contracts/{id}`, `dedupe_key=f"cooling_off.started:{id}"`). The date is written as `Month D, YYYY` in UTC.
2. Enter hook for `ACTIVE` when the transition event is `cooling_off_elapsed`: `events.emit("cooling_off.ended", {"contract_id", "ended_at"}, dedupe_key=f"cooling_off.ended:{id}")` and `notify` both parties (`cooling_off.ended`, "Cooling-off ended. The contract is now active and milestones are unlocked.").
3. Beat task `contracts.fire_cooling_off_elapsed` (Celery, queue default, **every 60 seconds**, one beat scheduler only):
   - Select ids of contracts with `status = 'COOLING_OFF'`, `on_hold = false`, `cooling_off_ends_at <= now`, ordered by `cooling_off_ends_at`, limit 200 per run.
   - For each id call `transition(id, "cooling_off_elapsed", actor=Actor.system("cooling_off_timer"))` in its **own** transaction. Catch `DomainError` codes `illegal_transition`, `contract_on_hold`, `cooling_off_not_elapsed` and `dispute_open` (another worker or a user got there first): log at info and continue. Any other exception is logged at error with the contract id and the loop continues.
   - Return `{"due": n, "advanced": m}` for monitoring; log it at info.
   - Holds (CNTR-F09) are not skipped forever: once the hold is cleared the next run picks the contract up.
4. `GET /contracts/{id}` already exposes `countdowns.cooling_off_ends_at`; this feature also adds `countdowns.cooling_off_started_at` and `cooling_off_days` to that block so the frontend can show the countdown and progress. The `ContractSummary` list item keeps only `cooling_off_ends_at`.
5. Service helper `contracts.cooling_off_open(contract, now=None) -> bool` (status `COOLING_OFF` and `now < cooling_off_ends_at`), used by CNTR-F05 for the cancellation window.
6. The cancellation request endpoint is **not** here: it is `POST /contracts/{id}/withdraw` in CNTR-F05, because it opens a dispute (D-18).

### Business and validation rules
- Default cooling-off is 14 days (A-12, D-10 default); the contract uses its snapshot value (0–60).
- A contract becomes `ACTIVE` only when the time has passed **and** there is no open contract-level dispute **and** it is not on hold (spec §9 row "Timer elapsed").
- The timer end time is set once and is never recomputed.
- The scheduler acts as the system actor; the history shows "Automatic".

### Non-functional
- The beat task handles 200 due contracts in < 10 s on the dev stack; each contract is advanced in its own transaction so one failure does not block the rest.
- Exactly one beat scheduler exists (PLAT-F07); the task is also safe if two run at once (the row lock and the guard make the second a no-op).

### Out of scope
- Cancellation or fraud reports (CNTR-F05), the contract page countdown (frontend), reminders before the end (not in the spec).

## 4. Design
- **Hooks, not event handlers, set the timestamps.** A handler on `contract.state_changed` would run after commit, leaving a window where a `COOLING_OFF` contract has no end time. The enter hook runs in the same transaction.
- **Timer is not paused by disputes.** The spec's DISPUTED → COOLING_OFF rule says "if the timer has not elapsed", which only makes sense with a fixed end time (CNTR-A8). If a dispute outlasts the timer, the contract returns to `ACTIVE` instead.
- **One transaction per contract in the beat task** keeps a bad row from blocking everyone else.

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant F as FUND (payment webhook)
  participant T as transition
  participant H as enter hook COOLING_OFF
  participant B as beat every 60 s
  participant N as notify
  F->>T: lump_sum_paid or final_phase_paid
  T->>H: status now COOLING_OFF
  H->>H: set started_at, ends_at = now + days
  H->>N: cooling_off.started (both parties)
  B->>T: cooling_off_elapsed (system) for due rows
  T->>N: cooling_off.ended + state_changed
```

## 6. Implementation Steps
1. Write the two enter hooks and register them in `AppConfig.ready()`.
2. Write the beat task, add it to the beat schedule (60 s) and the task docstring explaining the guards it relies on.
3. Add `cooling_off_open` and the extra `countdowns` fields to the detail serializer.
4. Add OpenAPI description of the countdown fields.
5. Run `make lint`, `make test`; do the manual checks in Section 7 (use a shell with `time-machine` or set `cooling_off_ends_at` in the past).
6. Update `architecture/cntr-module.md`, `progress.md` and Section 9.

## 7. Done when
- [ ] `make lint` is clean and `make test` passes (no new tests are required for this feature).
- [ ] Manual check: moving a seeded `AWAITING_FUNDING` contract with `transition(..., 'lump_sum_paid', payload={'phase_seq': 1})` sets `cooling_off_started_at` and `cooling_off_ends_at = started + 14 days`, emits `cooling_off.started` once and creates two notifications.
- [ ] Manual check: set `cooling_off_ends_at` to one minute ago, run `fire_cooling_off_elapsed.apply()`: the contract becomes `ACTIVE`, `cooling_off.ended` is emitted once, the history row has actor kind `system`.
- [ ] Manual check: with `on_hold=True` the same run advances nothing; after clearing the flag in the shell the next run advances it.
- [ ] Manual check: running the task twice in a row advances the contract once and raises no error.
- [ ] Manual check: `GET /api/v1/contracts/{id}` shows `countdowns.cooling_off_started_at`, `cooling_off_ends_at` and `cooling_off_days`.
- [ ] The beat schedule lists `contracts.fire_cooling_off_elapsed` at 60 s.

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/cntr-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] `progress.md` updated
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report (left blank; the Implementer fills this in)
- Files created/modified (with one-line purpose each)
- Public interface as actually built (signatures/routes), including any deviations from Section 4 and why
- Commands run and real results (`make lint`, `make test` summary line, manual checks)
- Notes for the next engineer: how to call and extend this feature, pitfalls
- Known limitations and follow-ups
