# MILE-F05: Release execution with authorization

Module: MILE (Milestones, Releases & Founder Payouts)   Order: 5 of 10   Size: M
Depends on: MILE-F03, MILE-F04, FUND-F06   Unlocks: MILE-F06, MILE-F07, MILE-F10, MOB-F06

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/mile-module.md` (MILE-A4 … A9, A14) and the Implementation Reports of MILE-F03, MILE-F04, CNTR-F07 (release authorizations: consume inside `transaction.atomic()`), FUND-F01 (`ledger.post`), FUND-F06 (`fees.founder_fee`), FUND-F07 (`held.releasable_minor`, `retries`, the "transport error keeps the key, definite failure gets a new key" rule) and FUND-F09 (the same two-step provider pattern). Reuse them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All MILE tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Pay the founder for an approved milestone, exactly once, and only with the state machine's permission: issue and consume a release authorization, post the release with the 1% founder fee in the same transaction, record `milestone_approved` on the contract, then move the money at the provider (transfer to the startup's connected account, fee to the platform, manual payout) with one automatic retry per step (FR8.1.1, §8 M8.3, SEC-4, module rules 4 and 10, A-19, A-23).

## 2. Context From Earlier Work
- MILE-F03: event `milestone.approved {contract_id, milestone_id, amount_minor, actor_kind, actor_id}` (dedupe per milestone).
- MILE-F04: `PayoutAccount` (`status`, `provider_account_id`), event `payout_account.activated`.
- CNTR-F07: `contracts.issue_release_authorization(contract_id, milestone_id, amount_minor, *, actor, dispute_id=None) -> IssuedAuthorization(id, token, expires_at)`; `contracts.consume_release_authorization(contract_id, milestone_id, amount_minor, token, *, actor, dispute_id=None)` (must run in an atomic block; raises `ReleaseNotAuthorized` 409 with `reasons` such as `not_active`, `dispute_open`, `on_hold`, `invalid_or_used_token`). `contracts.transition(id, "milestone_approved", actor=, payload={"milestone_id": …})`.
- FUND: `ledger.post(kind, ref, lines, idempotency_key, *, contract_id, created_by=None)` and `ledger.account(kind, owner)`; `fees.founder_fee(amount_minor, contract)` (half up); `held.require(contract)` (`financial_account_id`, `transfer_group`), `held.balance`, `held.releasable_minor`; provider `transfer_to_connected_account`, `move_from_financial_account(..., destination="platform")`, `create_payout`; `retries.register_executor("payout", fn)`, `retries.request_retry(kind, ref_type, ref_id, *, contract_id, error)`, `retries.cancel_open`; `MONEY_RETRY_DELAY_SECONDS`; fake `simulate_payout_paid`, `fail_next`.
- PLAT: catalogue `release.completed`, `payout.sent`, `transfer.failed`; `notify`, `audit.record`, `events.emit`, Celery.
- If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional
1. Models (MILE-A1, deviations in `mile-module.md`):
   - `Release(BaseModel)`: `contract` FK, `milestone` FK (`related_name="releases"`), `dispute_id` UUID null, `gross_minor`, `fee_minor`, `net_minor` (DB check `gross = fee + net`, all ≥ 0, gross > 0), `currency`, `authorization_id` UUID null, `journal_entry` FK null, `status` (`pending|posted|transferred|paid_out|failed|reversed`), `waiting_reason` (blank), `transfer_ref`, `fee_move_ref`, `attempts` int, `last_error`, `key_version` int (new provider key after a definite failure). Partial unique `(milestone)` where `dispute_id IS NULL`; unique `(milestone, dispute_id)`.
   - `Payout(BaseModel)`: `recipient` FK User, `release` OneToOne null, `amount_minor` > 0, `currency`, `provider_ref`, `status` (`pending|sent|paid|failed|reversed`), `waiting_reason`, `idempotency_key` unique, `attempts`, `last_error`, `journal_entry` FK null, `sent_at`, `paid_at`.
2. `releases.request_release(milestone, *, actor, dispute_id=None, amount_minor=None) -> Release` (F10 reuses it for dispute-bound releases): creates the `Release` row `pending` (gross = `amount_minor` or the unreleased rest; `fee = fees.founder_fee(gross, contract)`; `net = gross − fee`) or returns the existing one (uniqueness). Then calls `post_release(release)`.
3. `releases.post_release(release)` — **one DB transaction**, contract locked first:
   - Skip (stay `pending` with `waiting_reason`) when a release blocker applies: `payout_account_change_hold` (F11 registers it, MILE-A9) or `held.releasable_minor(contract) < gross` (`funds_not_moved`, MILE-A6).
   - `issue_release_authorization(...)` then `consume_release_authorization(...)` with the same amount (and `dispute_id`); a `ReleaseNotAuthorized` leaves the release `pending` with `waiting_reason = "not_authorized:<reasons>"`, logs WARNING `milestones.release_not_authorized`, and re-raises nothing (the event handler must not fail forever). For a normal release on a contract that is no longer ACTIVE the row is marked `failed` with `last_error`.
   - `ledger.post("release", ("release", id), [held_payments(contract) −gross, founder_payable(founder) +net, platform_fees(platform) +fee], f"release:{id}", contract_id=…)`.
   - Milestone: `released_amount_minor += gross`; status `released` when fully released (F10 sets `partially_released`).
   - Normal releases only: `contracts.transition(contract_id, "milestone_approved", actor=…, payload={"milestone_id": …, "release_id": …})` (ACTIVE → ACTIVE).
   - Release `posted`, `authorization_id`, `journal_entry`; audit `release.posted {release_id, milestone_id, gross, fee, net}`; event `release.completed {contract_id, milestone_id, release_id, gross_minor, fee_minor, net_minor}`; notification `release.completed` to founder and investor (dedupe `release.completed:{id}`).
   - After commit: enqueue `milestones.execute_release(release_id)`.
4. `releases.execute(release_id, *, automatic=True)` — provider steps **outside** DB transactions, each recorded on the row in its own short transaction:
   1. Transfer net (`transfer_to_connected_account(from_financial_account_id, connected_account_id, net, currency, transfer_group, key "release-transfer:{id}[#r<n>]")`). Needs an `active` payout account; without one the release stays `posted` with `waiting_reason="no_active_payout_account"` (money sits in `founder_payable`; module rule 4).
   2. Move the fee (`move_from_financial_account(..., fee, destination="platform", key "release-fee:{id}[#r<n>]")`) when `fee > 0` (MILE-A5). Release `transferred`.
   3. Create the `Payout` row (`idempotency_key="payout:{release_id}"`) and send it unless a payout blocker applies (rule 6).
   - A transport error keeps the key (unknown outcome); a definite `failed` answer bumps `key_version`. First automatic failure: `attempts += 1`, retry after `MONEY_RETRY_DELAY_SECONDS`. Second: `failed` + `retries.request_retry("payout", "release_transfer"|"release_fee_move", id, contract_id=…, error=…)`. `automatic=False` is the Admin-confirmed attempt.
5. `payouts.send(payout_id, *, automatic=True)`: `create_payout(connected_account_id, amount, currency, key payout:{release_id}[#r<n>])` → `sent`, `provider_ref`, `sent_at`, notification `payout.sent` to the founder, event `payout.sent`; same retry rule with `request_retry("payout", "payout", id, …)` and event/notification `payout.failed` (new catalogue entry, mandatory, founder + admins with `payouts`; MILE-A14).
6. `payouts.blockers(founder, release) -> list[str]` and `payouts.register_blocker(fn)` (MILE-A8): built-in reasons `no_active_payout_account`, `founder_suspended` (user status `suspended`); F10 adds `release_dispute_open`, F11 adds `payout_account_change_hold`. A blocked payout stays `pending` with the first reason in `waiting_reason`.
7. Provider payout webhooks: `register_type("payout.", handle_payout_event)`: `payout.paid` → `paid`, `paid_at`, ledger `payout` entry `[founder_payable(founder) −net, provider_clearing(platform) +net]` key `payout:{payout_id}`, release `paid_out`; `payout.failed` (from the provider after `sent`) → `failed`, ledger untouched, one automatic resend after the delay, then `request_retry`. Unknown payout → `ignored`. Fake: `payments/testing.py` gains `simulate_payout_failed(payout_id, failure_code="account_closed")`.
8. Resume paths: `payout_account.activated` and `user.status_changed` (to active) → resume that founder's waiting releases/payouts; beat `milestones.process_pending_releases` every 15 minutes (and `manage.py process_pending_releases`, prints `posted=<n> executed=<n> sent=<n>`) retries `pending` releases, `posted` releases with a cleared `waiting_reason`, and `pending` payouts whose blockers cleared. Executor `payout` registered in `MilestonesConfig.ready()` (dispatch on `ref_type`, MILE-A7).
9. Event handler `@events.subscribe("milestone.approved")` → `request_release(milestone, actor=…)`. Idempotent.
10. `GET /api/v1/payouts?cursor=&limit=` (`payouts_list`): the founder's own payouts, newest first: `{id, amount_minor, currency, status, waiting_reason, contract_id, milestone_seq, sent_at, paid_at}`. Admins: `GET /api/v1/admin/payouts?status=` with `HasAdminPermission("payouts")`.
11. The F01 list item gains `release: {id, gross_minor, fee_minor, net_minor, status, waiting_reason, payout_status} | null` (the normal release).

### Business and validation rules
- Fee: `fees.founder_fee(gross)` per release, half up (FUND-F06); Σ net + Σ fees = investment; held balance exactly 0 after the last release (module rule 10, A-19).
- Exactly once under duplicate events and concurrent calls: the partial unique index on `(milestone)` plus `ledger.post` idempotency plus single-use authorizations.
- Only an ACTIVE contract with no open dispute and no hold can release (CNTR `release_blockers`); F10's dispute-bound releases are the only exception.
- Payout rule (module rule 4): key `payout:{release_id}`; one automatic retry after 5 minutes, then `MoneyRetryRequest`; payouts wait while the founder has no active account, is suspended, has a release dispute open or a payout-account change hold.

### Non-functional
- `post_release` ≤ 25 queries; provider calls never inside a DB transaction; every step safe to rerun.

### Out of scope
- Dispute-bound releases and reversals (F10). Bank-change hold (F11). Completion (F07). Admin money-retry screen (ADMN-F14).

## 4. Design
- **Ledger first, provider after**: the authorization and posting are atomic with the state machine; provider steps are idempotent and retried, so a provider outage delays money but never double-pays or loses the record.
- **Waiting reasons instead of failures**: missing funds, a missing payout account or a hold are normal states the sweep resolves; only provider failures reach Admins.
- **Fee move**: keeps the contract's financial account equal to its ledger balance (MILE-A5).

## 5. Architecture Diagrams

```mermaid
stateDiagram-v2
  [*] --> pending: milestone.approved
  pending --> pending: waiting (funds_not_moved, payout_account_change_hold, not_authorized)
  pending --> posted: authorization consumed + ledger release
  posted --> transferred: transfer net + move fee
  transferred --> paid_out: payout.paid
  posted --> failed: second provider failure (MoneyRetryRequest)
  failed --> posted: Admin confirms
```

## 6. Implementation Steps
1. Add `Release`, `Payout` and migrations.
2. Write `request_release`, `post_release`, `execute`, `payouts.send`, `payouts.blockers`.
3. Register the `milestone.approved` handler, the `payout.` webhook handler, the retry executor and the beat entry; add the command.
4. Extend the fake test helpers; add the catalogue entry; add the endpoints.
5. Run `make lint`, `make test`; do the manual checks.
6. Update `architecture/mile-module.md`, `progress.md` and Section 9.

## 7. Done when
- [ ] `make lint` is clean, migrations apply and `make test` passes (no new tests are required).
- [ ] Shell check ($100,000.00 contract, two milestones of 5,000,000, ACTIVE, payout account active): approve milestone 1 → one `Release` (gross 5,000,000, fee 50,000, net 4,950,000), one `release` ledger entry, one consumed authorization, contract `status_version` +1 with `milestone_approved`, transfer and fee move recorded by the fake, payout `sent`; `simulate_payout_paid` → payout `paid`, ledger `payout` entry, release `paid_out`; `ledger_check` balanced.
- [ ] Shell check: emitting `milestone.approved` twice and calling `request_release` from two threads → still one release, one ledger entry.
- [ ] Shell check: after both releases the held balance is 0 and `fees.collected(contract).founder_minor == 100_000`.
- [ ] Shell check: contract with an open dispute → release `pending` with `waiting_reason` starting `not_authorized`, no ledger entry.
- [ ] Shell check: founder without a payout account → release `posted`, `waiting_reason=no_active_payout_account`, money in `founder_payable`; after onboarding the sweep transfers and pays out.
- [ ] Shell check: `fail_next("create_payout", times=2)` → one automatic retry, then payout `failed`, one `MoneyRetryRequest(kind="payout")`, admins alerted; `retries.confirm` sends it once.
- [ ] `/api/v1/schema` lists `payouts_list` and the admin payouts list.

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
  - models and migrations: `models.py` (`Release`, `Payout`), migration `0004_release_payout.py`;
  - `constants.py` (release/payout statuses, waiting reasons, retry ref types);
  - new `releases.py`; `payouts.py` (blockers, `send`, `payout.*` webhooks);
  - wiring: `events.py` (three handlers), `tasks.py` (three tasks), new `management/commands/process_pending_releases.py`, `apps.py` (`payout.` webhook, retry executor for `payout`);
  - API and admin: `api/views.py`, `api/serializers.py`, `api/urls.py`, `admin.py` (read-only `Release`, `Payout`).
- `crowdraise/payments/testing.py`: `simulate_payout_failed`.
- `config/celery.py`: beat `milestones-process-pending-releases` (every 15 minutes).
- `crowdraise/notifications/catalog.py`: `payout.failed` (in-app + email, mandatory).
- Pinned tests updated: `notifications/tests/test_notifications.py` (catalogue and mandatory sets) and `events/tests/test_events.py` (beat tasks).

**Public interface as built**
- `releases.request_release(milestone, *, actor=None, dispute_id=None, amount_minor=None) -> Release`.
- `releases.post_release(release_id, *, actor=None) -> Release`: takes the release **id**, not the row, because it re-reads it under lock.
- `releases.execute(release_id, *, automatic=True) -> bool`.
- `releases.register_release_blocker(fn(release, contract) -> str | None)`, for F11's change hold (MILE-A9).
- `releases.process_pending() -> {"posted", "executed", "sent"}`, `releases.resume_founder(user_id)` and `releases.retry_executor`.
- `payouts.blockers(founder, release) -> list[str]`, `payouts.register_blocker(fn(founder, release) -> str | None)`, `payouts.send(payout_id, *, automatic=True) -> bool`, `payouts.ensure_for_release(release)`.
- `payouts.handle_payout_event` for `payout.paid` and `payout.failed`.
- Endpoints:
  - `GET /api/v1/payouts` (`payouts_list`) → `{id, amount_minor, currency, status, waiting_reason, contract_id, milestone_seq, sent_at, paid_at}`.
  - `GET /api/v1/admin/payouts?status=` (`admin_payouts_list`) adds `recipient_id, release_id, attempts, last_error`.
- The milestone item gains `release` (`null` until approved).
- Deviations, recorded in `mile-module.md`:
  1. `Payout.key_version`: the provider key is `payout:<release id>#r<n>` after a definite failure, and `attempts` restarts at 0 once a payout is accepted. A later bank refusal therefore gets its own automatic retry without reusing a key.
  2. "No longer ACTIVE" is read as COMPLETED/TERMINATED (→ `failed`); a DISPUTED contract keeps the release waiting.
  3. `post_release` takes the id.

**Commands run and results** (Linux runner image)
- Migration, lint and types:
  - `makemigrations milestones` created `0004_release_payout`; `makemigrations --check` then reported no changes.
  - `ruff format --check` and `ruff check` on milestones, payments, notifications, events and config: clean.
  - `mypy crowdraise/milestones crowdraise/payments config`: no issues in 53 files.
- Done-when checks (throwaway file, 8 passed, then deleted), on a $100,000.00 contract with two milestones of 5,000,000, paid and ACTIVE:
  - **Approve milestone 1:**
    - one `Release` (gross 5,000,000, fee 50,000, net 4,950,000), status `transferred`;
    - one `release` ledger entry and one consumed authorization;
    - `status_version` +1 and the contract still ACTIVE;
    - the fake recorded one transfer and the fee move;
    - payout `sent` (4,950,000); `release.completed` to both parties and `payout.sent` to the founder.
  - **Payout paid:** `simulate_payout_paid` → payout `paid`, one `payout` ledger entry, release `paid_out`. `GET /payouts` and the milestone list show it.
  - **Milestone 2:** held balance 0, `fees.collected(contract).founder_minor == 100000`, financial account 0. `ledger_check`: `USD: entries=4 postings=12 sum_minor=0`, `ok: every entry balances`.
  - **Duplicates:** emitting `milestone.approved` again plus a direct `request_release` → one release, one entry. Two threads calling `request_release` → one release, one entry, no errors.
  - **Open dispute:** release `pending`, `waiting_reason` `not_authorized:dispute_open`, no ledger entry.
  - **No payout account:**
    - release `posted` with `no_active_payout_account`, and `founder_payable` = 4,950,000.
    - Then onboarding with the activation event held back, and `manage.py process_pending_releases` → `posted=0 executed=1 sent=0`: the release is `transferred` and its payout `sent` (sent inside `execute`).
  - **Payout failures:**
    - `fail_next("create_payout", times=2)` → 2 calls, payout `failed`, one `MoneyRetryRequest(kind="payout")`, `payout.failed` to the founder and to the `payouts` admin.
    - `retries.confirm` → `sent` (3rd call).
    - `simulate_payout_failed` → one automatic resend with `key_version=1` (4th call), `sent` again, no open request.
  - **Schema:** has `payouts_list` and `admin_payouts_list`.
- Full suite: 13 failed, 1266 passed, 1 skipped, 18 errors.
  - None of the failures are in milestones, funding, payments, ledger, dashboards, notifications or events.
  - Three tests failed that had not failed in the F03/F04 runs (`onbd_t03`, `pitch_t27`, `pitch_t66`). All 3 passed when rerun alone.
  - The rest are the environment-only failures of F01–F04.

**Notes for the next engineer**
- F10:
  - call `request_release(milestone, dispute_id=…, amount_minor=…)`, which posts against a DISPUTED contract in `applying` and skips `milestone_approved`;
  - set `partially_released` yourself (`post_release` sets `released` only when fully released);
  - register `release_dispute_open` through `payouts.register_blocker`.
- F11: register the change hold with both `releases.register_release_blocker` (releases wait, MILE-A9) and `payouts.register_blocker`, and call `releases.resume_founder` when the hold ends (or rely on the sweep).
- F07: every release ends `paid_out` (or `transferred` while the bank payout is pending). The held balance is 0 after the last release.

**Known limitations and follow-ups**
- Query budget: `post_release` makes 76 statements, 52 of them not savepoints, against the 25 target.
  - MILE's own share is about 12: three row locks, the held-payment and treasury reads, the ledger account lookups, and the two updates.
  - The rest is shared code: CNTR's issue/consume (contract lock and dispute check twice each), five audit rows at three statements each (hash chain), and the outbox inserts for the contract transition, the event and two notifications.
  - Recorded as a known gap, like F02's.
- The schema has one more "multiple names for the same choice set" warning (`PayoutStatusEnum`), as several other modules already do; the project has no `ENUM_NAME_OVERRIDES`.
- `process_pending` runs every row synchronously in the beat task; fine for test-mode volumes, worth batching later.
