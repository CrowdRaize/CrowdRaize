# DIST module: test README

Give this file to the Implementer **after DIST-F07 is ✅** and before `dist.module.prompt.md`. It replaces per-feature test plans (A-33): every DIST test is written and run from here, in one pass, against the features as built.

Anyone checking the work can also use Section 10 on its own: a smoke run of the module without writing test code.

## 0. Instructions to the Implementer
1. Read `02-implementer-instructions.md` §6, `architecture/dist-module.md` and the Implementation Reports (Section 9) of every DIST feature. Test the interface **as built and reported**; list every deviation from the feature files in Section 12.
2. Write the tests of the sections below in `apps/core/crowdraise/distributions/tests/`, one file per section as named. Put the test ID in each test name, e.g. `test_dist_t51_two_investor_batch_sends_each_once`.
3. Run them. When a test fails, find the real defect and fix it in the owning feature's code in the smallest way. Never change a test to match a bug, and never skip, xfail or weaken a test. List each fix in Section 12.
4. Run the whole suite with fakes forced, then the smoke run in Section 10: `PROVIDER_EMAIL=fake PROVIDER_PUSH=fake PROVIDER_LLM=fake PROVIDER_OAUTH_GOOGLE=fake PROVIDER_OAUTH_LINKEDIN=fake make test`
5. Update `progress.md` (the "DIST test README" row and the counts) and fill Section 12.
6. Stop and report. Do not start `dist.module.prompt.md` until the gate in Section 11 is met.

## 1. Setup shared by all tests
Tools: pytest, pytest-django, factory_boy, time-machine, hypothesis. Real Postgres 17 and Redis 8; `PROVIDER_MODE=fake`, `FAKE_PAYMENTS_STORE=memory`, eager Celery. Never SQLite.

Reuse `funding/tests/support.py` and `milestones/tests/support.py`. Add `distributions/tests/support.py`:

| Fixture / helper | What it gives |
|---|---|
| `entitled_contract(startup, instrument, terms, investor)` | ACTIVE contract funded through FUND, with the given distribution terms in its signed snapshot |
| `report(startup, period, revenue, expenses, **kw)` | `POST /startups/{id}/pnl` with a fresh `Idempotency-Key`, then `drain()` |
| `computed(n_investors=2)` | startup, contracts and a `computed` distribution |
| `funded(distribution)` | approve plus `simulate_success` → `executing`, without running the batch |
| `onboarded(user)` | active `PayoutAccount` for a founder or an investor |
| `admin(perms)` | active admin with 2FA satisfied |
| `run_daily(now)` | pending allocations, reminders, reconciliation at `now` |

Rules: assert status **and** `error.code`. Every test that touches money ends with `assert_balanced()`. No response, notification or log says "escrow" or "custody". No revenue, expense or bank data in audit rows, outbox payloads or logs.

## 2. P&L reports and reminders (F01): `test_pnl.py`

| ID | Scenario | Expected |
|---|---|---|
| DIST-T01 | Founder submits a whole quarter for a quarterly contract | 201 `accepted`; net = revenue − expenses; `pnl.accepted` once; entitled investors notified once |
| DIST-T02 | Same key twice; new key for the same period | same body; 409 `pnl_period_exists` |
| DIST-T03 | Period of 45 days; not ended yet; monthly period with only quarterly contracts | 400 `validation_error`; 400; 409 `no_distribution_contract` |
| DIST-T04 | Startup with only SAFE and note contracts; equity contract without distribution terms | 409 `no_distribution_contract` in both cases |
| DIST-T05 | Monthly and quarterly contracts on one startup: report March and Q1 | both accepted, separate series |
| DIST-T06 | Wrong currency; negative or float amounts; notes of 2,001 characters; infected, foreign or wrong-kind attachment | 400 with the field |
| DIST-T07 | Investor on the startup, investor whose contract was terminated, stranger, another founder | 200; 404; 404; 404 |
| DIST-T08 | `PNL_ADMIN_REVIEW=true`: accept, reject without reason, reject, resubmit | `pnl.accepted` only after accept; 400; `rejected`; replacement allowed |
| DIST-T09 | Reminder sweep at due −8, −7, −1 days, twice each; again after a report exists | none; one; one; none |
| DIST-T10 | Admin without `payouts` decides; audit and outbox content | 403 `forbidden_role`; no figures anywhere |

## 3. Calculator (F02): `test_calculator.py`

| ID | Scenario | Expected |
|---|---|---|
| DIST-T11 | hypothesis: `allocate` and `split_exact` on random totals and weights | sum always exact, each share within 1 cent of its exact value, deterministic |
| DIST-T12 | 100 cents over three equal weights; ties | 34, 33, 33; the earlier index wins |
| DIST-T13 | Priced round with and without shares | post-money, percentage, price and new shares match a hand calculation |
| DIST-T14 | SAFE where the cap wins, the discount wins, neither is given | rule reported `cap`, `discount`, `round_price`; shares floored |
| DIST-T15 | Cap table before and after issuance | both sets of percentages sum to 100 within rounding |
| DIST-T16 | Distribution mode with carry forward larger than profit | zeros; `carry_forward_after` correct |
| DIST-T17 | Float input, 201 holders, duplicate ids, percentages over 100, cap without `pre_money_shares`, unknown mode | 400 with the field; 404 for the mode |
| DIST-T18 | Query count and tables before and after; signed-out call | no write; 401 |

## 4. Computation (F03): `test_compute.py`

| ID | Scenario | Expected |
|---|---|---|
| DIST-T19 | Two investors, equity 10% and 5%, ratio 50%, net 1,000,000 | 50,000 and 25,000; total 75,000 equals the sum |
| DIST-T20 | Three investors with a third each | sums exactly to the total |
| DIST-T21 | Loss 400,000, then profit 300,000, then profit 500,000 | no distribution, no distribution, base 400,000; carry 400,000 → 100,000 → 0 |
| DIST-T22 | Revenue share in a loss period | revenue × share is paid although net is negative; the carry still grows |
| DIST-T23 | Mixed equity (different ratios), revenue share and SAFE | each by its own formula; SAFE has no row |
| DIST-T24 | `pnl.accepted` replayed three times, also for a loss-only report | one distribution; the carry moved once |
| DIST-T25 | Two reports accepted concurrently (`transaction=True`) | carry applied in period order, no lost update |
| DIST-T26 | Earlier period submitted after a later one was computed | 409 `later_period_computed` |
| DIST-T27 | Contract activated after the period ended; contract terminated before compute | neither gets a row |
| DIST-T28 | Detail as founder, investor A, investor B, admin (`payouts`), stranger | everything; own row only; own row only; everything; 404 |

## 5. Checks, challenges and holds (F04): `test_holds.py`

| ID | Scenario | Expected |
|---|---|---|
| DIST-T29 | Net mismatch; +51% without notes; revenue above the limit without attachment | matching flag; every allocation `held`; founder and investors notified |
| DIST-T30 | Exactly +50%; +80% with notes; first period ever | no flag |
| DIST-T31 | Investor A challenges | only A `held`; `payout.held` to A and the founder |
| DIST-T32 | Challenge after 14 days, a sent allocation, someone else's allocation, twice, reason of 19 characters | 409 `challenge_window_closed`; 409 `allocation_not_challengeable`; 404; 409 `already_challenged`; 400 |
| DIST-T33 | `payout` dispute through `POST /disputes`; by another investor or the founder; a second one; on a sent allocation | raised, contract status unchanged, allocation `held`; 404; 409 `dispute_already_open`; refused |
| DIST-T34 | Two holds on one allocation, release one, then the other | still `held`; then `pending` |
| DIST-T35 | Correct before funding | allocation and total updated; audit has before, after and reason |
| DIST-T36 | Correct to 0; correct every allocation to 0 | `cancelled`; the distribution becomes `cancelled` |
| DIST-T37 | Correct above the original after funding | 409 `correction_exceeds_funded` |
| DIST-T38 | Release or correct a closed hold; reason of 9 characters | 409 `hold_not_active`; 400 |
| DIST-T39 | Active `user` and `release_payout` holds in MILE | `payouts.blockers` includes `payout_hold`; a release payout waits, then goes out |
| DIST-T40 | What the investor sees on a flagged allocation | "Under review"; no flag code and no figures |

## 6. Approval and funding (F05): `test_funding.py`

| ID | Scenario | Expected |
|---|---|---|
| DIST-T41 | Approve, pay | `funding` with a link, then `executing`; one `distribution_in` entry per allocation with its contract id; the processing cost in its own entry |
| DIST-T42 | Approve as investor, twice, a `cancelled` one, funding gate off | 404 or 403 as built; same body or 409 `invalid_status_transition`; 409; gate error |
| DIST-T43 | Success webhook replayed five times | one set of entries |
| DIST-T44 | Wrong amount, superseded request, unknown distribution | one `UnmatchedPayment` each; status unchanged |
| DIST-T45 | ACH fails, new link, then success | founder notified; second attempt funds it |
| DIST-T46 | Provider down at approval | stays `approved`; `funding-link` later succeeds |
| DIST-T47 | Correction between approval and payment | back to `computed`, old request unusable, new approval needed |
| DIST-T48 | Correction after payment, refund failing twice; refund webhook for a pending row, replayed, and `failed` after success | difference refunded once after the Admin confirms; statement shows the corrected amount; completed once; admin alert only |
| DIST-T49 | ACH return before any transfer, then paid again; after one transfer | entries reversed and back to `funding`, and after the second payment the contract statement shows the amount once; `admin` holds on the rest and an admin alert, ledger untouched |
| DIST-T50 | Unpaid for 14 and 30 days; retry dispatch | one reminder, one admin alert; FUND's `refund` executor and DIST's each get only their own ref type |

## 7. Batch and completion (F06): `test_batch.py`

| ID | Scenario | Expected |
|---|---|---|
| DIST-T51 | Two onboarded investors | both `sent`; Σ transfers = total; `completed`; clearing 0 |
| DIST-T52 | Replay `distribution.funded`, run the batch concurrently (`transaction=True`) | each allocation transferred once, by provider effects and by entries |
| DIST-T53 | One transfer fails once | automatic retry with the same or next key as designed; completed; no admin request |
| DIST-T54 | One transfer fails twice | that allocation `failed`; `partially_failed`; one `MoneyRetryRequest`; `transfer.failed` to admins; others `sent` |
| DIST-T55 | Admin confirms T54's request | `sent`, `completed`, one transfer in total |
| DIST-T56 | Transport error after the provider really moved the money | retry reuses the key; money moved once |
| DIST-T57 | Investor without a payout account, then onboarded | `pending` with a reason, notified once a week at most; paid by the next run |
| DIST-T58 | Challenged allocation | skipped; the rest is paid; distribution `completed` |
| DIST-T59 | T58's hold released after completion | paid by the next run; its contract transitions then |
| DIST-T60 | Contracts after completion | each ACTIVE contract has one `distribution_completed` transition with the id |
| DIST-T61 | Contract DISPUTED or COMPLETED at send time | investor paid if not held; transition skipped and audited |
| DIST-T62 | Dashboards of founder and investor | both show the completed distribution; `dashboard.invalidate` published |
| DIST-T63 | Investor onboarding, account view and bank-change hold; `payout.paid` for a distribution payout | allowed; 72 h block; no second ledger entry |
| DIST-T64 | MILE regression: founder payout with `source=release` | ledger entry posted exactly as before |

## 8. Reconciliation (F07): `test_reconcile.py`

| ID | Scenario | Expected |
|---|---|---|
| DIST-T65 | Full journey, then run | `ok`, no alert |
| DIST-T66 | Pending treasury move; release posted but not transferred; fee not moved; payout not confirmed | `ok` in each state |
| DIST-T67 | Injected difference of 1 cent on a financial account, then on the platform balance | `mismatches` with both values; one alert per monitoring admin |
| DIST-T68 | Provider error on one account | recorded; the others are still checked |
| DIST-T69 | Movement 5 minutes old | counted in `skipped` |
| DIST-T70 | Rerun on the same date; command exit codes | a second row; 0 for ok and 1 for mismatches |
| DIST-T71 | `GET /admin/reconciliation` with and without `monitoring` | 200 newest first; 403 `forbidden_role` |

## 9. Security and cross-cutting: `test_security.py`

| ID | Scenario | Expected |
|---|---|---|
| DIST-T72 | Every DIST route signed out, with the wrong role, with another user's id | 401; 403 or 404; never another person's data |
| DIST-T73 | Every money POST without `Idempotency-Key` | 400 `idempotency_key_required` |
| DIST-T74 | SEC-4: search for code that moves money outside `batch` and the refund path | only those modules call the provider |
| DIST-T75 | Logs, audit and outbox of a full journey | no revenue, expenses, notes, bank data, names or emails |
| DIST-T76 | Wording of responses, notifications and OpenAPI | no "escrow", no "custody" |
| DIST-T77 | hypothesis: random reports, corrections and failures | funded = sent + held + refunded, always |
| DIST-T78 | OpenAPI | validates; every DIST operation id is present with its error codes |

Acceptance criteria covered: exact sums T19, T20; no double transfer T43, T52, T56; loss carry-forward T21; `partially_failed` and later retry T54, T55; transitions and dashboards T60, T62; challenge T58.

## 10. Smoke run (curl)
With the stack up (`make up-app`, fakes on) and two investors on one startup:
1. Log in as the founder; `POST /api/v1/startups/$S/pnl` for the last full period → `accepted`.
2. `GET /api/v1/distributions?startup_id=$S&role=founder` → one `computed` row. Check that the allocations add up.
3. As investor B, challenge B's allocation → `held`.
4. As the founder, `POST /api/v1/distributions/$D/approve`; simulate the payment with the fake provider's helper in `manage.py shell` → `executing`.
5. Wait for the worker: A is `sent`, B is `held`, the distribution is `completed`.
6. In `manage.py shell`, release B's hold, then run `distributions.run_pending` → B is `sent`.
7. `manage.py ledger_check` and `manage.py reconcile` → both exit 0.

## 11. Gate
- [ ] DIST-T01 … DIST-T78 written and passing, no skips
- [ ] The whole suite is green (list environment-only failures with their cause)
- [ ] The smoke run in Section 10 was done and its output pasted below
- [ ] `make lint` clean; `manage.py ledger_check` and `manage.py reconcile` exit 0 at the end of the smoke run

## 12. Report (left blank; the Implementer fills this in)
- Test counts per file and the real summary line of the suite
- Defects found and the smallest fixes applied, per feature
- Deviations from the feature files as built
- Smoke-run output
