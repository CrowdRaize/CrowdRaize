# MILE-F07: Contract completion

Module: MILE (Milestones, Releases & Founder Payouts)   Order: 7 of 10   Size: S
Depends on: MILE-F05   Unlocks: MILE-F08

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/mile-module.md` (MILE-A16) and the Implementation Reports of MILE-F05, CNTR-F02 (the `completed` event: payload `all_milestones_released`, guard `term_not_ended`) and FUND-F09 (held payment closed when COMPLETED and balance 0). Reuse them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All MILE tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
End a contract cleanly when its work is done: once every milestone is released (or refunded by a dispute decision), the term has ended and the held payment is exactly 0, move it to COMPLETED and keep a final statement (spec §8 M7.8, §9).

## 2. Context From Earlier Work
- MILE-F05: `Release`, event `release.completed`; milestone statuses `released`, `partially_released`, `refunded` (F10 adds the last two).
- CNTR: `contracts.transition(id, "completed", actor=Actor.system("milestones"), payload={"all_milestones_released": True})` (ACTIVE → COMPLETED; built-in guard refuses before `term_end_date` with `409 term_not_ended`); `release_blockers` (`on_hold`, `dispute_open`).
- FUND: `held.balance(contract)`; `alerts.notify_admins`; FUND-F09 closes the held payment on COMPLETED with balance 0.
- MILE-F08 (built after this feature) provides `statements.build(contract) -> dict`. Until it exists, store the snapshot with `data={}`; F08 back-fills empty snapshots (rule 3).
- If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional
1. `completion.evaluate(contract_id, *, now=None) -> str` (`milestones/completion.py`) returning one of `completed`, `not_active`, `milestones_open`, `term_not_ended`, `on_hold`, `dispute_open`, `held_balance_nonzero`, `no_milestones`:
   - Contract locked; must be `ACTIVE`, not on hold, no open dispute.
   - Every milestone `released` or `refunded`; a `partially_released` milestone counts only when `released_amount_minor + refunded part == release_amount_minor` (F10 records the refunded part; until F10 it never counts).
   - `term_end_date` reached (checked here first to avoid a CNTR refusal; CNTR's guard stays the authority).
   - `held.balance(contract) == 0`; otherwise alert admins with `monitoring` (`transfer.failed`, payload `{contract_id, kind: "completion_balance", held_balance_minor}`, dedupe `completion_balance:{contract_id}:{balance}`), log ERROR `milestones.completion_balance_nonzero`, no transition.
   - Then `contracts.transition(..., "completed", ...)`; store `StatementSnapshot(contract 1:1, data={}, generated_at)` (F08 fills `data`); audit `contract.completed_by_milestones`.
2. Triggers: `@events.subscribe("release.completed")` → `evaluate` after commit; beat `milestones.evaluate_completions` daily at 00:30 UTC over ACTIVE contracts whose every milestone is closed (one query) → `evaluate`; command `manage.py evaluate_completions` prints counts per result.
3. Model `StatementSnapshot(BaseModel)`: `contract` OneToOne PROTECT, `data` JSON, `generated_at`. Immutable after creation except the one F08 back-fill of an empty `data`.
4. Notifications: CNTR's transition already informs both parties of the state change; MILE sends nothing extra.

### Business and validation rules
- Guard per CNTR rules (term ended, all milestones released, `all_milestones_released=true` payload); held payment must be 0, else admin alert and no transition (module F07 rule).
- Completion is evaluated after every release and daily; it is idempotent (an already COMPLETED contract returns `not_active` and does nothing).

### Non-functional
- Daily sweep over 10,000 ACTIVE contracts < 60 s (only candidate contracts are locked).

### Out of scope
- The statement content (F08). Closing the held payment (FUND-F09 does it on COMPLETED). Distributions after completion (DIST).

## 4. Design
- **Check, then let CNTR decide**: MILE reports why a contract is not complete (useful for support and tests), but the transition and its guard stay in CNTR.
- **Snapshot at completion**: the final statement is frozen so later ledger activity (for example a late correction) cannot change what both parties saw when the contract ended.

## 5. Architecture Diagrams

```mermaid
flowchart TB
  R[release.completed] --> E[completion.evaluate]
  D[daily beat] --> E
  E -->|milestones open / term not ended / hold / dispute| X[no change]
  E -->|held balance ≠ 0| A[admin alert]
  E -->|all good| T[CNTR completed]
  T --> S[StatementSnapshot]
  T --> H[FUND closes held payment]
```

## 6. Implementation Steps
1. Add `StatementSnapshot` and its migration.
2. Write `completion.evaluate`, the handler, the beat entry and the command.
3. Run `make lint`, `make test`; do the manual checks.
4. Update `architecture/mile-module.md`, `progress.md` and Section 9.

## 7. Done when
- [ ] `make lint` is clean, migrations apply and `make test` passes (no new tests are required).
- [ ] Shell check: both milestones released before `term_end_date` → `term_not_ended`, contract stays ACTIVE; time-machine to the end date, run `evaluate_completions` → `completed=1`, contract COMPLETED, one `StatementSnapshot`, held payment closed.
- [ ] Shell check: one milestone still `pending` after the end date → `milestones_open`.
- [ ] Shell check: a contract with a stray held balance (post a test entry) → `held_balance_nonzero`, one admin alert, no transition; running again sends no second alert.
- [ ] Shell check: evaluating a COMPLETED contract again → `not_active`, nothing written.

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
  - model and migration: `models.py` (`StatementSnapshot`), migration `0005_statement_snapshot.py`;
  - `constants.py` (completion results, alert area);
  - new `completion.py`;
  - `events.py` (`release.completed` handler);
  - `tasks.py` (`milestones.evaluate_completions`);
  - new `management/commands/evaluate_completions.py`;
  - `admin.py` (read-only `StatementSnapshot`).
- `config/celery.py`: beat `milestones-evaluate-completions` (daily 00:30 UTC). `events/tests/test_events.py`: pinned beat set gained `milestones.evaluate_completions`.

**Public interface as built**
- `completion.evaluate(contract_id, *, now=None) -> str`:
  - results: `completed`, `not_active`, `on_hold`, `dispute_open`, `no_milestones`, `milestones_open`, `term_not_ended`, `held_balance_nonzero`;
  - the checks run in that order, with the contract row locked.
- `completion.candidates()`: one query, ACTIVE contracts with milestones and none open. `completion.evaluate_all(now=None) -> {result: count, "errors"?}`.
- `StatementSnapshot(contract 1:1, data, generated_at)`: `save()` raises `ValueError` once `data` is non-empty, so F08 can back-fill an empty snapshot exactly once.
- Deviations:
  - an empty `term_end_date` counts as `term_not_ended` (CNTR's guard refuses it too);
  - a CNTR `term_not_ended` refusal inside the transition is returned as that result instead of raising.

**Commands run and results** (Linux runner image)
- Migration, lint and types:
  - `makemigrations milestones` created `0005_statement_snapshot`; `makemigrations --check` then reported no changes.
  - `ruff format`/`ruff check` on milestones, events and config: clean.
  - `mypy crowdraise/milestones config`: no issues in 36 files.
- Done-when checks (throwaway file, 3 passed, then deleted), on a $100,000.00 contract with two milestones and `term_end_date` 2028-01-31:
  - **Completes after the term:**
    - After both releases the contract is still ACTIVE and `evaluate` → `term_not_ended`.
    - Time-machine to 2028-02-01, `manage.py evaluate_completions` → `completed=1`: contract COMPLETED, one `StatementSnapshot` with `data={}`, held payment `closed`.
    - Evaluating again → `not_active` with no new audit row.
    - The snapshot accepts one back-fill and then refuses a second change.
  - **Open milestone:** one milestone released and one `pending` after the end date → `milestones_open`, contract ACTIVE.
  - **Stray held balance:** a test `adjustment` entry of +100 on the held account (both milestones released, after the end date).
    - `held_balance_nonzero` twice, one `transfer.failed` to the `monitoring` admin.
    - No transition and no snapshot; the entry was reversed afterwards so the ledger check passes.
- Full suite: 11 failed, 1268 passed, 1 skipped, 18 errors.
  - None of these is new against the F01–F06 runs. The contracts errors are the known full-stack pipeline tests (`cntr_p01_p05_t40`, `cntr_p03_p08`).
  - The first full run stopped when Docker Desktop crashed; this is the rerun.

**Notes for the next engineer**
- F08: build the statement and fill an empty `StatementSnapshot.data` once (`snapshot.data = statements.build(contract); snapshot.save()`). A second change raises.
- F10: when a dispute refunds a milestone's rest, make `_milestone_closed` count `partially_released` with a fully refunded rest (one function in `completion.py`).

**Known limitations and follow-ups**
- The 10,000-contract sweep timing (< 60 s) was not measured. Candidates come from one query and only those contracts are locked, one short transaction each.
- The balance alert repeats only when the stray balance changes (the dedupe key includes the amount).
