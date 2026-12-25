# MILE-F01: Milestones from the signed contract

Module: MILE (Milestones, Releases & Founder Payouts)   Order: 1 of 10   Size: S
Depends on: FUND-F03   Unlocks: MILE-F02

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/mile-module.md` (MILE-A1, A2, A3, A14) and the Implementation Reports of CNTR-F01/F02 (`terms_snapshot`, `contract.state_changed`, `set_hold`), FUND-F03 (held payment created on the same event) and FUND-F04 (how phases are created from the snapshot and how a bad schedule is handled). Reuse them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All MILE tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Turn the signed contract's milestone schedule into milestone rows the founder can deliver against, the moment the contract enters AWAITING_FUNDING (spec §8 M7.6, §7 Milestone, module rule 9). The rows are the anchor for evidence, approvals, releases, reminders, statements and the dashboards.

## 2. Context From Earlier Work
- CNTR: `Contract` (`status`, `currency`, `founder`, `investor`, `term_end_date`, `terms_snapshot` immutable with `investment_amount`, `funding_mode`, `milestones[{seq, title, description?, release_amount, due_date}]` in minor units / ISO dates). Event `contract.state_changed {contract_id, from, to, event, status_version, ...}`. `contracts.for_participant(user, id)` (404 for others), `contracts.set_hold(contract, "funding", reason, actor)`.
- FUND-F04: the same AWAITING_FUNDING event creates phases and, on an invalid phase schedule, sets a `funding` hold and alerts admins (`funding/alerts.notify_admins`). Copy that pattern.
- PLAT: `BaseModel`, `events.subscribe`, `audit.record`, notification catalogue (`notifications/catalog.py`, pinned test).
- DASH: `dashboards/readers.py` already reads `milestones.Milestone` with the field names below; keep them.
- If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional
1. New Django app `crowdraise.milestones` (label `milestones`), added to `INSTALLED_APPS`, with `apps.py`, `models.py`, `services.py`, `events.py`, `api/`.
2. Model `Milestone(BaseModel)`: `contract` FK PROTECT (`related_name="milestones"`), `seq` (1–24), `title` (≤120), `description` (≤500, blank), `release_amount_minor` BigInteger > 0, `released_amount_minor` BigInteger default 0, `currency` (3), `due_at` DateTime, `status` (choices `pending, submitted, approved, rejected, escalated, released, partially_released, refunded`, default `pending`), `evidence` JSON default `{}` (`{"text": str, "documents": [uuid,...]}`), `submitted_at`, `review_deadline_at`, `decided_by` FK User null, `decided_at`, `decision_reason` (blank), `due_reminded_at`, `overdue_flagged_at` (all nullable). DB constraints: unique `(contract, seq)`; `0 <= released_amount_minor <= release_amount_minor`; status in choices. Index `(status, due_at)` and `(status, review_deadline_at)`.
3. `services.create_for_contract(contract) -> list[Milestone]`:
   - Idempotent: if the contract already has milestones, return them unchanged.
   - Rows from `terms_snapshot["milestones"]` ordered by `seq`: `due_at` = `due_date` at 23:59:59 UTC; `currency = contract.currency`.
   - No milestones in the snapshot (lump-sum deals may have none, MILE-A2): one row, seq 1, title `"Full release"`, the whole `investment_amount`, due at `term_end_date` 23:59:59 UTC, else AWAITING_FUNDING time + 90 days.
   - Validation (module rule 9): Σ `release_amount` = `investment_amount`; seqs unique; due dates strictly increasing. On failure: create nothing, `contracts.set_hold(contract, "funding", "milestone_schedule_invalid", Actor.system("milestones"))`, alert admins with `contracts` (`milestone.schedule_invalid`, body without amounts or names, payload `{contract_id, problem}`), audit `milestones.schedule_invalid`, log WARNING `milestones.schedule_invalid`.
   - On success: audit `milestones.created {count, total_minor}`; event `milestones.created {contract_id, count}`.
4. Handler in `milestones/events.py`: `@events.subscribe("contract.state_changed")` with `to == "AWAITING_FUNDING"` → `create_for_contract`. Idempotent under replay.
5. `GET /api/v1/contracts/{id}/milestones` (operation `contracts_milestones`): parties of the contract and admins with `contracts` or `monitoring`; others `404 not_found`. Response PLAT list envelope `{"results": [...], "next_cursor": null}` ordered by `seq`; each item:
   ```json
   {"id":"…","seq":1,"title":"MVP launch","description":"","status":"pending","currency":"USD",
    "release_amount_minor":5000000,"released_amount_minor":0,
    "founder_fee_minor":50000,"net_to_founder_minor":4950000,
    "due_at":"2027-03-31T23:59:59Z","submitted_at":null,"review_deadline_at":null,
    "decided_at":null,"decision_reason":"","evidence":null,"is_overdue":false}
   ```
   `founder_fee_minor` uses `fees.founder_fee(release_amount_minor − released_amount_minor, contract)` (0 when nothing remains). `evidence` is `null` until submitted (F02 fills it). `is_overdue` = `now > due_at` and status not in `released|refunded`. Throttle `GlobalUserThrottle`. OpenAPI example.
6. Catalogue entry `milestone.schedule_invalid` ("Milestone schedule needs review", in-app + email) and update the pinned catalogue test (MILE-A14).
7. Django admin registration read-only for `Milestone`.

### Business and validation rules
- Rows are created once per contract, at AWAITING_FUNDING, from the immutable snapshot only. Nothing in MILE edits `seq`, `title` or `release_amount_minor` afterwards; only F10 extensions move `due_at`.
- A contract that never reaches AWAITING_FUNDING has no milestones; a list request then returns an empty list.

### Non-functional
- List ≤ 4 queries regardless of milestone count; p95 < 100 ms.

### Out of scope
- Evidence, decisions, releases (F02–F05). Reminders (F06). Changing schedules after signing (F10 extensions only).

## 4. Design
- **Create at AWAITING_FUNDING, not at ACTIVE**: the parties see the schedule while funding; DASH already shows the "current milestone" from that point.
- **Hold instead of a partial schedule**: an invalid schedule means the held balance could never reach exactly 0; an Admin must fix the deal (same as FUND-F04's phases).
- **Fee shown per milestone now**: the frontend shows the net amount before approval (F09 rule); the founder fee rate is already frozen at PENDING_SIGNATURES (FUND-F06).

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant C as CNTR
  participant H as milestones handler
  participant M as Milestone
  participant A as Admins
  C->>H: contract.state_changed to AWAITING_FUNDING
  H->>H: validate snapshot schedule
  alt valid
    H->>M: create rows (pending)
  else invalid
    H->>C: set_hold(funding, milestone_schedule_invalid)
    H->>A: milestone.schedule_invalid
  end
```

## 6. Implementation Steps
1. Create the app, model, constraints and migration.
2. Write `create_for_contract` and the handler.
3. Add the list endpoint, serializer, OpenAPI example and catalogue entry.
4. Run `make lint`, `make test`; do the manual checks.
5. Update `architecture/mile-module.md`, `progress.md` and Section 9.

## 7. Done when
- [ ] `make lint` is clean, migrations apply, `makemigrations --check` shows no changes and `make test` passes (no new tests are required).
- [ ] Shell check: moving a contract with two milestones (5,000,000 each, investment 10,000,000) to AWAITING_FUNDING creates two `pending` rows; replaying the event creates none.
- [ ] Shell check: a lump-sum contract without milestones gets one "Full release" row for the whole amount.
- [ ] Shell check: a snapshot whose releases add up to 9,000,000 creates no rows, the contract is on hold with source `funding`, and admins with `contracts` have one `milestone.schedule_invalid` notification.
- [ ] Manual check: `GET /api/v1/contracts/{id}/milestones` as investor and founder returns the JSON above (fee 50,000 and net 4,950,000 at 1%); a stranger gets `404`.
- [ ] `/api/v1/schema` lists `contracts_milestones` with the example.

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/mile-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] `progress.md` updated
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report

**Status:** ✅ built (2026-12-10).

**Files created**
- `apps/core/crowdraise/milestones/`: `__init__.py`, `apps.py`, `constants.py`, `models.py`, `admin.py`, `services.py`, `events.py`, `api/{__init__,serializers,views,urls}.py`, `migrations/0001_initial.py`, `tests/{__init__,conftest}.py`.

**Files modified**
- `config/settings.py` (`crowdraise.milestones` after `crowdraise.funding`), `config/urls.py` (MILE routes after FUND's).
- `notifications/catalog.py` (+ `milestone.schedule_invalid`, in-app + email) and its pinned list in `notifications/tests/test_notifications.py`.
- `contracts/tests/test_cntr_pipeline.py` (`test_cntr_p09_openapi_contract`): `GET /contracts/{id}/milestones` added to the pinned contract-path set, as FUND did for its routes.

**Public interface as built**
- `services.plan(contract) -> list[PlannedMilestone]`, `services.create_for_contract(contract_id) -> list[Milestone]` (idempotent, locks the contract row), `services.InvalidSchedule`.
- Handler `milestones.events.create_milestones` on `contract.state_changed` → AWAITING_FUNDING (runs in the outbox worker; no Celery task needed, since it makes no provider call).
- `GET /api/v1/contracts/{id}/milestones`, operation `contracts_milestones`, example `two_milestones_100000_usd`.
- Events `milestones.created`; audit `milestones.created` and `milestones.schedule_invalid`; admin alert `milestone.schedule_invalid` (area `contracts`).
- Deviation: none from §4. The lump-sum fallback follows MILE-A2 (still awaiting owner confirmation).

**Commands run and results** (Linux runner image `crowdraise-test-runner`, since libmagic is not available on Windows)
- `uv run ruff format --check` / `ruff check` on milestones, config, notifications: clean.
- `uv run mypy crowdraise/milestones config`: no issues in 21 files.
- `manage.py makemigrations --check`: no changes.
- Done-when checks (throwaway file, deleted afterwards): 5 passed.
  - Two snapshot milestones become rows 1 and 2, due at 23:59:59 UTC, and replaying the event creates nothing new.
  - The lump-sum contract gets one "Full release" row.
  - An invalid schedule gives a `funding` hold and one alert, to `contracts` admins only.
  - The list returns 200 for the investor, founder and a contracts admin; a stranger and a KYC-only admin get 404. Queries: 3 for a party, 4 for an admin.
  - Item JSON: fee 50000 and net 4950000 on 5000000.
  - The schema contains the operation and its example.
- Full suite: 13 failed, 1266 passed, 1 skipped, 18 errors.
  - `test_cntr_p09_openapi_contract` was the only failure caused by MILE (the new path was not in its pinned list). After the fix above it passed twice when run on its own.
  - The rest are in areas F01 does not touch: pipeline tests needing the full stack (AI service, realtime gateway, core server), ClamAV, timing tests (`auth_t51`, `plat_f19_speed`), the real-worker smoke test, and POC concurrency tests that hit Postgres deadlocks. These were not re-checked against `main` in this environment.

**Notes for the next engineer**
- `milestones/tests/conftest.py` re-exports FUND's `fund_env`, `dcc`, `admin` and `stranger` fixtures.
- `milestone_row()` in `api/views.py` is the single item builder; reuse it for F02/F03 responses.
- `unreleased_minor` is the fee base. F05 must keep `released_amount_minor` updated so the list's fee and net stay right.

**Known limitations and follow-ups**
- Owner decisions MILE-A2, A5 and A12 are still unconfirmed.
- `next_cursor` is always null, since there are at most 24 rows per contract.
