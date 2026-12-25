# MILE module: test README

Give this file to the Implementer **after MILE-F11 is ✅** and before `mile.module.prompt.md`. It replaces per-feature test plans (A-33): every MILE test is written and run from here, in one pass, against the features as built.

Anyone checking the work can also use Section 8 on its own: a copy-paste smoke run of the whole module with `curl`, no test code needed.

## 0. Instructions to the Implementer
1. Read `02-implementer-instructions.md` §6, `architecture/mile-module.md` and the Implementation Reports (Section 9) of MILE-F01 … MILE-F11. Test the interface **as built and reported**; list every deviation from the feature files in Section 10.
2. Write the tests of Sections 2–7 in `apps/core/crowdraise/milestones/tests/`, one file per section as named. Put the test ID in each test name, e.g. `test_mile_t31_duplicate_approval_releases_once`.
3. Run them. When a test fails, find the real defect and fix it in the owning feature's code in the smallest way. Never change a test to match a bug, and never skip, xfail or weaken a test. List each fix in Section 10.
4. Run the whole backend suite (`make test`) and the smoke run in Section 8.
5. Update `progress.md` (the "MILE test README" row and counts) and fill Section 10.
6. Stop and report. Do not start `mile.module.prompt.md` until the gate in Section 9 is met.

## 1. Setup shared by all tests
Tools: pytest, pytest-django, factory_boy, time-machine, hypothesis. Real Postgres 17 and Redis 8; `PROVIDER_MODE=fake`, `FAKE_PAYMENTS_STORE=memory`, eager Celery. Never SQLite.

Reuse FUND's `funding/tests/support.py` (contract fixture built from a real deal, `pay`, `drain`, `fake`, `assert_balanced`, `assert_no_forbidden_words`). Add `milestones/tests/support.py`:

| Fixture / helper | What it gives |
|---|---|
| `active_contract(milestones=[5_000_000, 5_000_000], term_days=365)` | contract funded through FUND (lump sum paid, treasury move succeeded), cooling-off elapsed → ACTIVE; milestones created by F01 |
| `onboarded(founder)` | founder with an `active` `PayoutAccount` (F04 through the fake) |
| `submit(m)`, `approve(m)`, `reject(m, reason)` | API calls with fresh `Idempotency-Key`s; return the refreshed milestone |
| `admin(perms)` | active admin with 2FA satisfied |
| `run_sweeps(now)` | escalation, reminders, pending releases, completions at `now` |
| `raise_dispute(subject, obj, by)` / `set_applying(dispute)` | real `disputes.raise_`; sets status `applying` as ADMN will |
| `notifications_for(user, type)` | in-app `Notification` rows |

Rules: assert status **and** `error.code`; every test ends with `assert_balanced()` and `assert_no_forbidden_words()` ("escrow", "custody"); no bank number or `bank_last4` in any notification, audit row or log message.

## 2. Milestones and evidence (F01, F02): `test_milestones.py`

| ID | Scenario | Expected |
|---|---|---|
| MILE-T01 | Contract to AWAITING_FUNDING with two milestones; replay the event | two `pending` rows (seq, amounts, due 23:59:59 UTC); no duplicates |
| MILE-T02 | Lump-sum snapshot without milestones (with and without `term_end_date`) | one "Full release" row; due at term end / +90 days |
| MILE-T03 | Sum ≠ investment; repeated seq; decreasing dates | no rows, `funding` hold, one `milestone.schedule_invalid` per admin with `contracts` |
| MILE-T04 | `GET milestones` as investor, founder, admin (`contracts`), stranger | 200 with fee/net per milestone; 200; 200; 404 |
| MILE-T05 | Submit: text 40 chars + 2 clean docs | `submitted`, deadline +7 d, investor notified once, investor can read the docs |
| MILE-T06 | Submit as investor / stranger | 403 `forbidden_role` / 404 |
| MILE-T07 | Text 19 / 5001 chars; 11 docs; duplicate ids; infected doc; someone else's doc; wrong kind | 400 `validation_error` with the field |
| MILE-T08 | Contract COOLING_OFF; on hold; open dispute | 409 `contract_not_active` / `contract_on_hold` / `dispute_open` |
| MILE-T09 | Submit a `submitted` / `approved` milestone | 409 `invalid_status_transition` |
| MILE-T10 | Same key twice; no key | same body, one notification; 400 `idempotency_key_required` |
| MILE-T11 | Evidence text absent from audit rows, events, logs | assert |

## 3. Decisions and escalation (F03): `test_decisions.py`

| ID | Scenario | Expected |
|---|---|---|
| MILE-T12 | Reject with reason; founder resubmits | `rejected`, founder sees reason; `submitted` with new deadline |
| MILE-T13 | Reject without reason / 9 chars / 1001 chars | 400 `validation_error` (`reason`) |
| MILE-T14 | Approve | `approved`, both notified, one `milestone.approved` outbox event |
| MILE-T15 | Approve twice same key / new key | same body / 409 `invalid_status_transition`; still one event |
| MILE-T16 | Founder approves; stranger approves | 403 `forbidden_role`; 404 |
| MILE-T17 | 7 d + 1 min after submit, sweep twice | `escalated` once; admins (`contracts`) notified once; parties informed |
| MILE-T18 | Investor decides an escalated milestone | 409 `milestone_escalated` |
| MILE-T19 | Admin decision approve / reject without reason / without `contracts` | approved + audit with reason / 400 / 403 |
| MILE-T20 | `GET /admin/milestones/escalated` ordering and fields | oldest deadline first; PLAT envelope |

## 4. Payout accounts and releases (F04, F05): `test_payouts.py`, `test_releases.py`

| ID | Scenario | Expected |
|---|---|---|
| MILE-T21 | Onboarding as founder twice | one connected account, same row, `active`, URL returned |
| MILE-T22 | Onboarding as investor; unsupported country | 403 `forbidden_role`; ONBD 403 code |
| MILE-T23 | `account.updated` restricted → enabled; replay | `restricted` → `active`, one `payout_account.activated`; replay `duplicate` |
| MILE-T24 | `account.updated` with a new external account | one `payout_account.bank_changed` (ids only) |
| MILE-T25 | `GET /payouts/account` with / without account | 200 with `bank_last4`; 404 |
| MILE-T26 | Approve milestone 1 ($100,000 contract, 2 × 5,000,000) | release gross 5,000,000 / fee 50,000 / net 4,950,000; ledger `release` lines exactly as MILE-A4; authorization consumed; `milestone_approved` in the transition log; transfer + fee move at the fake; payout `sent`; `release.completed` to both |
| MILE-T27 | `simulate_payout_paid` | payout `paid`, ledger `payout` entry, release `paid_out` |
| MILE-T28 | Both milestones released and paid | held balance 0; founder fees 100,000; fake financial account balance 0 |
| MILE-T29 | Fee rounding: 3 milestones 3,333,333 / 3,333,333 / 3,333,334 at 1% | fees 33,333 / 33,333 / 33,333; Σ net + Σ fee = 10,000,000; held 0 |
| MILE-T30 | Hypothesis: 1–10 milestones with random amounts summing to the investment, rate 0.00–10.00 | each fee = half-up per release; Σ fees = Σ per-release fees; held ends at 0 |
| MILE-T31 | 10 concurrent `request_release` calls + duplicate `milestone.approved` events (`transaction=True`) | exactly one release, one entry, one consumed authorization |
| MILE-T32 | Contract DISPUTED / on hold / not ACTIVE at release time | no ledger entry; `waiting_reason` `not_authorized:…` or `failed` (not ACTIVE) |
| MILE-T33 | Releasable < gross (move still pending) then move succeeds; sweep | `funds_not_moved`, then posted |
| MILE-T34 | Founder without payout account; onboards; sweep | `posted` + `no_active_payout_account`, money in `founder_payable`; then transferred and paid out |
| MILE-T35 | Founder suspended; reactivated | payout `pending` `founder_suspended`; sent after reactivation |
| MILE-T36 | `fail_next("transfer_to_connected_account")` once / twice | succeeds after the delayed retry / `failed` + one `MoneyRetryRequest(payout, release_transfer)`; `confirm` transfers once |
| MILE-T37 | `fail_next("create_payout", times=2)`, then a third time via `confirm` failing | one auto retry, one request, no third automatic attempt; confirm failure opens a new request (`auto_retried=False`) |
| MILE-T38 | Provider `payout.failed` after `sent` | `failed`, ledger untouched, one resend, then request |
| MILE-T39 | Transport error (unknown outcome) on transfer | retry reuses the same key; fake records one transfer |
| MILE-T40 | `GET /payouts` founder / investor; admin list with `payouts` / without | own rows / empty; 200 / 403 |

## 5. Reminders, completion, statement (F06, F07, F08): `test_reminders.py`, `test_completion.py`, `test_statement.py`

| ID | Scenario | Expected |
|---|---|---|
| MILE-T41 | due − 2 d; rerun | one `milestone.due` to founder |
| MILE-T42 | due + 1 min pending; rerun | one `milestone.overdue` to each party; detail `has_overdue_milestone=true` |
| MILE-T43 | Released before due | no overdue notice; flag false |
| MILE-T44 | Submitted but past due | overdue notice with the "decision pending" text |
| MILE-T45 | Extension (F10) then new dates | reminder and overdue once more for the new date |
| MILE-T46 | All released before term end; at term end | `term_not_ended`; then COMPLETED, `StatementSnapshot`, held payment closed |
| MILE-T47 | One milestone open after term end | `milestones_open` |
| MILE-T48 | Stray held balance | `held_balance_nonzero`, one admin alert, no transition |
| MILE-T49 | Hold / open dispute at completion time | `on_hold` / `dispute_open` |
| MILE-T50 | Evaluate a COMPLETED contract | `not_active`, nothing written |
| MILE-T51 | Statement after funding + one release + payout | numbers equal sums over postings (asserted with raw SQL sums) |
| MILE-T52 | Statement after ACH return and after refund | `funded` and `refunded` follow the ledger; invariant holds |
| MILE-T53 | Statement access: investor, founder (investor fees null), admin, stranger | 200 / 200 / 200 / 404 |
| MILE-T54 | Entries pagination and labels; no personal data | cursor works; fixed labels only |
| MILE-T55 | COMPLETED contract | `final=true`, totals from snapshot; ledger activity after completion does not change totals |

## 6. Disputes and outcomes (F10): `test_disputes.py`

| ID | Scenario | Expected |
|---|---|---|
| MILE-T56 | `milestone` dispute within / after 14 days of the decision; on a pending milestone | 201 DISPUTED / 422 `dispute_window_closed` / 422 |
| MILE-T57 | `release` dispute within / after 14 days; payout not yet sent | 201 and payout waits (`release_dispute_open`) / 422 |
| MILE-T58 | Normal release attempted while DISPUTED | no release (`not_authorized`) |
| MILE-T59 | `full_release` (milestone subject) | dispute-bound authorization consumed, fee applied, milestone `released` |
| MILE-T60 | `partial_release` 2,000,000 then founder resubmits after ACTIVE, investor approves | `partially_released`; second normal release of 3,000,000; Σ fees half-up per release |
| MILE-T61 | `refund` of the unreleased rest | FUND refund row, milestone `refunded`; no founder fee on it |
| MILE-T62 | `extension` | `MilestoneExtension`, new `due_at`, status `pending` |
| MILE-T63 | `apply_outcome` twice; dispute not `applying`; wrong subject | same `OutcomeApplication`, no second entry / 409 `dispute_not_applying` / 422 `outcome_not_supported` |
| MILE-T64 | `release` dispute `refund` before payout | transfer reversed, fee moved back, ledger reversal, release `reversed`, then refunded; held ≥ 0 throughout |
| MILE-T65 | `release` dispute `refund` after payout sent | 422 `release_already_paid_out` |
| MILE-T66 | Provider failure during an outcome, twice; confirm | one `MoneyRetryRequest(dispute_apply)`; confirm finishes; no step done twice |

## 7. Payout-account change hold (F11): `test_payout_hold.py`

| ID | Scenario | Expected |
|---|---|---|
| MILE-T67 | Bank change | one `PayoutAccountChange`, hold = now + 72 h; investors on active contracts notified once (no digits); founder `payout.held` |
| MILE-T68 | Approve during hold | release `pending` `payout_account_change_hold`, no ledger entry |
| MILE-T69 | Hold ends; sweep | release posted, payout sent, founder `payout.released` once |
| MILE-T70 | Second change during the hold | hold extended to the later time; one more investor notice |
| MILE-T71 | `payout_change_hold_hours = 0` | recorded and notified, no hold |
| MILE-T72 | Replay the same `account.updated` | no second change row or notice |
| MILE-T73 | `hold_until` / `payout_hold_until` in responses during and after | time / null |

## 8. Smoke run with curl (no test code)
With the dev stack and fake provider: (1) log in as demo investor and founder; (2) bring a seeded contract to ACTIVE (FUND smoke steps 2–5 plus cooling-off elapsed through `manage.py shell`); (3) founder `POST /api/v1/payouts/onboarding`; (4) founder uploads a PDF and `POST /api/v1/milestones/{id}/submit`; (5) investor `POST /api/v1/milestones/{id}/approve` with an `Idempotency-Key`; (6) `GET /api/v1/payouts` (founder): `sent`; `POST /api/v1/dev/…` or shell `simulate_payout_paid`; (7) `GET /api/v1/contracts/{id}/statement`: released and paid out; (8) repeat for the last milestone, time-machine or shell to term end, `manage.py evaluate_completions`: COMPLETED; (9) `manage.py ledger_check` prints Σ 0.

## 9. Gate
MILE-T01 … MILE-T73 written and passing; `make test` green apart from known environment-only failures; smoke run done; `ledger_check` exits 0.

## 10. Report (left blank; the Implementer fills this in)
- Test counts per file and the real summary line of `make test`
- Defects found and the smallest fixes applied, per feature
- Deviations from the feature files as built
- Smoke-run output

### Filled in after the run (2026-12-11)

**Test counts per file** (73 IDs; parametrized cases counted separately: 80 tests, all passing). Files are in `apps/core/crowdraise/milestones/tests/`.

| File | IDs | Tests |
|---|---|---|
| `test_milestones.py` | MILE-T01 … T11 | 13 (T03 × 3 invalid schedules) |
| `test_decisions.py` | MILE-T12 … T20 | 11 (T13 × 3 bad reasons) |
| `test_payouts.py` | MILE-T21 … T25 | 5 |
| `test_releases.py` | MILE-T26 … T40 | 18 (T32 × 4 contract states; T30 is one hypothesis test) |
| `test_reminders.py` | MILE-T41 … T45 | 5 |
| `test_completion.py` | MILE-T46 … T50 | 5 |
| `test_statement.py` | MILE-T51 … T55 | 5 |
| `test_disputes.py` | MILE-T56 … T66 | 11 |
| `test_payout_hold.py` | MILE-T67 … T73 | 7 |

Shared setup: `milestones/tests/support.py` builds on FUND's `funding/tests/support.py`. Contracts are funded through FUND, then cooling-off elapses through the real CNTR transition. Every test runs with eager Celery and the in-memory fake, and FUND's `fund_env` fixture checks at teardown that the ledger balances and that no response, log or notification says "escrow" or "custody". MILE run alone: `80 passed in 248.88s`. ruff, ruff format and mypy are clean on `crowdraise/milestones`.

**Whole backend suite** (one run in the Linux test runner): `10 failed, 1349 passed, 1 skipped, 18 errors in 1864.23s`.
- 9 failed and 18 errors are on the known environment-only list from F07–F11: ClamAV not reachable, argon2/timing limits, AI-service and real-time setup errors, and the CNTR pipeline p01_p05_t40 / p03_p08 checks.
- The 10th is `test_mile_t55_completed_statement_is_frozen`, which failed with FUND's `phase_not_open` in `pay()`. That can only happen if the wall clock steps backwards between creating the phase (`opens_at = now`) and paying it. MILE-T05 caught the same thing during this run: a server-side `now()` was about 0.5 s later than a test `now()` taken after it, so T05 now compares `review_deadline_at` with `submitted_at`. The clock of the Docker Desktop VM steps on this machine. `test_statement.py` passed in two reruns (`5 passed` both times).

**Defects found and the smallest fixes applied**
- **F03, OpenAPI** (found by T19): the admin decision endpoint documented 403 `forbidden`, but `HasAdminPermission` always answers `forbidden_role`. The two examples in `milestones/api/views.py` were corrected.
- **F03, audit** (T19): an admin decision's `reason` never reached the audit row. `audit.record` with `before`/`after` rewrites `data["reason"]` from its own `reason` argument (None). `services.py` now passes `reason=` for admin decisions.
- **F05, payout resend** (T38): every successful send reset `Payout.attempts` to 0, including the automatic resend after a bank refusal. Each `payout.failed` webhook therefore earned another automatic resend, and the payout never reached `failed` with an Admin request. `payouts.send` now resets the count only on the payout's first send (`sent_at` empty).
- **F06 / F10, due reminder after an extension** (T45): the extension cleared `due_reminded_at`, but the notification dedupe key `milestone.due:{id}` was already used, so the second reminder was dropped silently. The key now includes `due_at`, as the overdue key already did.

**Deviations from the feature files and this README, as built**
- MILE-T02: FUND's contract helper sets the status without a CNTR transition row, so "AWAITING_FUNDING entry + 90 days" is checked as test start + 90 days ≤ `due_at` ≤ now + 90 days.
- MILE-T08, T49 (dispute open): a contract-subject `Dispute` row is created directly, so the contract stays ACTIVE while the dispute is open. The real `disputes.raise_` moves the contract to DISPUTED, which answers `contract_not_active` / `not_active` first.
- MILE-T31: run with `transaction=True` and 10 threads calling `releases.request_release`, then two duplicate `milestone.approved` events. Exactly one release, journal entry and consumed authorization result.
- MILE-T35: suspending a founder also places CNTR's `suspension` hold, so an approval during the suspension leaves the *release* waiting (`not_authorized:on_hold`). The payout-level `founder_suspended` reason shows when the release was posted before the suspension. The test does this with a founder who has no payout account yet, then onboards during the suspension. Reactivation sends the payout.
- MILE-T45, T60–T66: ADMN does not exist yet. The tests put the dispute in `applying` with its outcome (`set_applying`) and call `milestones.apply_outcome`, as ADMN will. "Resolved, contract back to ACTIVE" is set by hand (`close_dispute`).
- MILE-T55: "ledger activity after completion" is the two founder payouts confirmed paid after COMPLETED. The statement totals stay the frozen snapshot (`paid_out_minor` 0).
- MILE-T56/T57: a pending milestone answers 422; the code is the generic window/subject refusal from DISP.
- MILE-T67: FUND's helper names each startup after its founder, so the founder's first startup slug is renamed before a second contract with the same founder is made.

**Smoke run** (own stack in Docker on the test network, built for the run and removed afterwards: API on `runserver`, a Celery worker with beat, fake processor in its own Redis, `FAKE_PAYMENTS_DELIVERY=task`, a fresh `crowdraise_smoke` database seeded with `seed --profile test`). There is no contract seeder or LEGAL signing in this stack, and the clock can't be moved. So creating the contract, ending cooling-off, confirming payouts paid (`simulate_payout_paid`) and moving `term_end_date` into the past ran through `manage.py shell`. Every other step used `curl`.
```
(1) logged in: investor token 337 chars, founder token 337 chars
(2) CONTRACT_ID=aca7fd8e-5488-4334-ac52-ae589989ab44 amount_due_minor 10100500; simulate → {"payment_request_id":"pr_1","status":"succeeded"}; status COOLING_OFF; status ACTIVE
(3) POST /payouts/onboarding → active; GET /payouts/account → ('active', '6789', None)
(4) upload HTTP 204, scan clean; POST /milestones/1/submit → submitted
(5) POST /milestones/1/approve → approved
(6) GET /payouts → [(4950000, 'sent')]; payout paid 4950000
(7) GET statement → {'funded_minor': 10000000, 'released_gross_minor': 5000000, 'paid_out_minor': 4950000, 'held_balance_minor': 5000000, 'fees': {'investor_minor': 100000, 'founder_minor': 50000, 'investor_refunded_minor': 0}, 'final': False}
(8) milestone 2 released and paid; evaluate_completions → completed=1; contract COMPLETED; statement final (True, 0, 9900000)
(9) manage.py ledger_check →
USD: entries=5 postings=14 sum_minor=0
ok: every entry balances
exit 0
```

**Gate (§9):** MILE-T01 … MILE-T73 are written and pass. The suite is green apart from the known environment-only failures and the clock-step flake, which passes on rerun. The smoke run is done and `ledger_check` exits 0.
