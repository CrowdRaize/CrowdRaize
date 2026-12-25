# FUND module: test README

Give this file to the Implementer **after FUND-F09 is ✅** and before `fund.module.prompt.md`. It replaces per-feature test plans (A-33): every FUND test is written and run from here, in one pass, against the features as built.

Anyone checking the work can also use Section 7 on its own: a copy-paste smoke run of the whole module with `curl`, no test code needed.

## 0. Instructions to the Implementer
1. Read `02-implementer-instructions.md` §6, `architecture/fund-module.md` and the Implementation Reports (Section 9) of FUND-F01 … FUND-F09. Test the interface **as built and reported**; list every deviation from the feature files in Section 9.
2. Write the tests of Sections 2–6 in `apps/core/crowdraise/ledger/tests/`, `…/payments/tests/` and `…/funding/tests/`, one file per section as named. Put the test ID in each test name, e.g. `test_fund_t12_duplicate_webhook_applies_once`.
3. Run them. When a test fails, find the real defect and fix it in the owning feature's code in the smallest way. Never change a test to match a bug, and never skip, xfail or weaken a test. List each fix in Section 9.
4. Run the whole backend suite (`make test`) and the smoke run in Section 7.
5. Update `progress.md` (the "FUND test README" row and counts) and fill Section 9.
6. Stop and report. Do not start `fund.module.prompt.md` until the gate in Section 8 is met.

## 1. Setup shared by all tests
Tools: pytest, pytest-django, factory_boy, time-machine, hypothesis. Real Postgres 17 and Redis 8; `PROVIDER_MODE=fake`, `FAKE_PAYMENTS_STORE=memory`. Never SQLite.

| Fixture / helper | What it gives |
|---|---|
| `investor`, `founder`, `admin(perms)`, `stranger` | active users; investor is US-eligible with a current accreditation (toggle helpers `expire_accreditation`, `set_country`) |
| `contract(status, mode, amount, phases)` | CNTR contract in the given state (default AWAITING_FUNDING, lump-sum 10,000,000 minor USD) with `terms_snapshot` filled; moving it to AWAITING_FUNDING runs the real events |
| `api(user)` | authenticated `APIClient` |
| `drain` | `events.testing.drain()` |
| `fake` | `fake_payments` helpers (`simulate_*`, `fail_next`, `signed_webhook`, `reset`) with `FAKE_PAYMENTS_DELIVER` switchable |
| `pay(phase)` | `simulate_success` then `drain()`; returns the refreshed phase |
| `freeze_time` | time-machine helper; `run_deadlines(now)` runs `process_phase_deadlines` |
| `notifications_for(user)` | in-app `Notification` rows |
| `assert_balanced()` | runs `ledger_check` logic; every test ends with it |

Rules: assert status **and** `error.code`; no string containing "escrow" or "custody" appears in any response, notification or log message (`assert_no_forbidden_words`).

## 2. Ledger and provider (F01, F02): `test_ledger.py`, `test_provider.py`

| ID | Scenario | Expected |
|---|---|---|
| FUND-T01 | Post a balanced two-line entry; read balances | balances +x/−x; one `ledger.posted` audit row |
| FUND-T02 | Unbalanced lines, one line, zero amount, float, Decimal | `LedgerImbalance` / `ValueError` / `TypeError`; nothing written |
| FUND-T03 | Mixed currency accounts | `LedgerCurrencyMismatch` |
| FUND-T04 | Same key same lines; same key different lines | same entry, one audit row; `409 ledger_idempotency_conflict` |
| FUND-T05 | 20 concurrent posts, same key | exactly one entry |
| FUND-T06 | UPDATE/DELETE on entries and postings; direct unbalanced insert | rejected by triggers |
| FUND-T07 | `reverse` then reverse again with another key | balances 0; `409 already_reversed` |
| FUND-T08 | Hypothesis: random valid entries across accounts | Σ all postings = 0; each balance = Σ its postings |
| FUND-T09 | `statement_lines` running balance; `sum_postings` by contract and kind | matches manual sums |
| FUND-T10 | Fake provider idempotency: same key twice; same key different args | same result; `409 idempotency_conflict` |
| FUND-T11 | `create_payment_request` with card for `kind=funding`; ACH; non-USD | `422 method_not_allowed`; ok; `422 currency_not_supported` |
| FUND-T12 | Processing cost estimate for 100,000 / 10,000,000 minor | 800 / 500 |
| FUND-T13 | Webhook signing: valid, tampered, 6-minute-old, missing header | accepted; `invalid_signature`; `stale_webhook`; `invalid_signature` |
| FUND-T14 | Financial account move, refund within and beyond balance, `fail_next` | balances right; `failed` with `insufficient_funds`; `ProviderError` |
| FUND-T15 | `PROVIDER_PAYMENTS=real` | `503 provider_not_configured` |
| FUND-T16 | Dev simulate endpoint: investor, stranger, admin, production env | 200; 404; 200; URL not registered |

## 3. Held payment and phases (F03, F04): `test_held_phases.py`

| ID | Scenario | Expected |
|---|---|---|
| FUND-T17 | Contract to AWAITING_FUNDING; replay the event | one `HeldPayment` (open, ids set), one ledger account, `held_payment.created` once |
| FUND-T18 | `fail_next("create_held_payment")` 2× / 6× | recovers / task fails, error logged |
| FUND-T19 | `GET held-payment` as investor, founder, stranger, admin with/without permission | 200 `ready=true` balance 0; 200; 404; 200 / 404; no processor ids in body |
| FUND-T20 | Held balance after a payment | equals the phase amount |
| FUND-T21 | Terminate with balance 0 / with balance | held `closed` / stays `open` |
| FUND-T22 | Lump-sum phase creation | one phase, due = +14 days, fee 100,000, status `instructions_sent` after drain |
| FUND-T23 | Phased 3 phases | rows scheduled; phase 1 opened; 2–3 `opens_at = due − 7 d`; open task opens them when due |
| FUND-T24 | Phase sums wrong / due dates not increasing | no rows, contract on hold, admin notified |
| FUND-T25 | `GET funding-instructions` as investor / founder / stranger | exact JSON ($100,000 → fee 100,000, cost 500, total_charged 10,100,000, amount_due 10,100,500, `us_bank_account`); 403 `forbidden_role`; 404 |
| FUND-T26 | Investor without accreditation, non-US, no state | 403 `accreditation_required`, `country_not_supported`, `state_required` |
| FUND-T27 | POST twice same key / no key / `method=card` | one provider request; `400 idempotency_key_required`; `422 method_not_allowed` |
| FUND-T28 | POST on scheduled before `opens_at`; paid; cancelled | `409 phase_not_open`; `409 invalid_status_transition` |
| FUND-T29 | POST with contract on hold; contract DRAFT | `409 contract_on_hold`; `409 invalid_status_transition` |
| FUND-T30 | Gate: switch off with fake provider; switch off with non-fake provider | works; `409 held_payments_disabled` |
| FUND-T31 | Automatic issue with expired accreditation | phase stays `scheduled`, `blocked_reason=accreditation_required`, opens after `accreditation.verified` |
| FUND-T32 | Pass-through off | `processing_cost_minor = 0` |
| FUND-T33 | Termination cancels unpaid phases | status `cancelled` |
| FUND-T34 | `GET phases` shape and grace date | fields incl. `grace_ends_at = due + 7 d`; stranger 404; PLAT envelope |

## 4. Webhooks, fees, moves, returns (F05, F06, F07): `test_webhooks.py`, `test_fees.py`, `test_money_flow.py`

| ID | Scenario | Expected |
|---|---|---|
| FUND-T35 | Success on lump-sum | one `payment_in` entry (−10,100,500 / +10,000,000 / +100,000 / +500), phase paid, contract COOLING_OFF, both notified |
| FUND-T36 | Same signed body 3× concurrently | one entry, one transition, others `200 duplicate` |
| FUND-T37 | Phased 3 phases in order; one-phase "phased" contract | PARTIALLY_FUNDED, self, COOLING_OFF; straight to COOLING_OFF |
| FUND-T38 | `processing` event | `payment_started_at` set, nothing else; not counted |
| FUND-T39 | Failure event, then new request and success | phase `failed` with reason, both notified; later `paid` |
| FUND-T40 | Wrong amount, wrong currency | `mismatch`, no ledger, no state change, `UnmatchedPayment` + admin alert |
| FUND-T41 | Superseded request; second charge on a paid phase; unknown phase | `unmatched` reasons `superseded_request`, `already_paid`, `unknown_reference` |
| FUND-T42 | Late payment after TERMINATED | ledger posted, `late_accepted`, state unchanged, auto-refunded |
| FUND-T43 | Bad signature / stale / handler exception | 400 / 400 / 500 and no `PaymentEvent` row |
| FUND-T44 | CNTR `illegal_transition` during apply | money kept, `applied_no_transition`, admin alert |
| FUND-T45 | Rates 1.00/1.00 frozen at PENDING_SIGNATURES; rate changed afterwards | old contract keeps 1.00 `frozen=true`; new contract uses new rate |
| FUND-T46 | Fee calculators: 10,000,000; 3,333,333 at 1.5%; 3,333 at 1.5%; three phases 33,333.33 | 100,000; 50,000; 50; 33,333 each (total 99,999) |
| FUND-T47 | `investor_fee_refund` partial then remainder | 40,000 then exactly 60,000 |
| FUND-T48 | `GET fees` DRAFT / frozen / after payment / after refund; stranger | live then frozen; paid and refunded fields from ledger; 404 |
| FUND-T49 | `fees.preview` and `fees.collected` | per-item half up; collected equals postings |
| FUND-T50 | Treasury move success; only phase amount moves | financial account = phase amount; `releasable_minor` = balance |
| FUND-T51 | Move fails once / twice | retried after delay; `MoneyRetryRequest(transfer)` + alert; `confirm` runs one attempt |
| FUND-T52 | ACH return after success | negated entry, held back to 0, phase `failed/returned`, move reversed, three notifications |
| FUND-T53 | Return after COOLING_OFF / balance would go negative | contract on hold, no transition |
| FUND-T54 | Replayed return and unapplied events | no second reversal, no second unmatched row |
| FUND-T55 | `apply_to_phase` exact / wrong amount; `dismiss` | applies once; `422 cannot_apply`; dismiss only for zero-money items |

## 5. Reminders and default (F08): `test_deadlines.py`

| ID | Scenario | Expected |
|---|---|---|
| FUND-T56 | Reminders at due −3 d, −1 d, 0; repeated runs | each sent once; `reminders_sent` grows; no duplicates |
| FUND-T57 | Phase opened 12 h before due | one reminder, earlier points recorded |
| FUND-T58 | 1 minute after due | `overdue`, investor and founder notified once |
| FUND-T59 | Due + 7 d + 1 min | `funding_defaulted`, TERMINATED; two overdue phases → one transition |
| FUND-T60 | ACH processing for 3 days / 11 days | paused / proceeds |
| FUND-T61 | Contract on hold; hold cleared; switch off | skipped; no default for 48 h; skipped |
| FUND-T62 | Paid while overdue, inside grace | `paid`, contract continues |
| FUND-T63 | Time-machine sweep over a 30-day life | state matches the model in the diagram |

## 6. Refunds (F09): `test_refunds.py`

| ID | Scenario | Expected |
|---|---|---|
| FUND-T64 | Terminate paid lump-sum | one refund 10,000,000 + 100,000 fee share; ledger balanced; held 0; phase `refunded`; held payment closed; both notified |
| FUND-T65 | Partial refund 7,000,000 over two phases; same key again; above balance | newest-first split, fee shares; no new rows; `422 refund_exceeds_held_balance` |
| FUND-T66 | Default with phase 1 paid, phase 2 overdue | only phase 1 refunded |
| FUND-T67 | Termination after all released (balance 0) | no refund rows |
| FUND-T68 | Reason mapping (default, mutual, admin, cooling-off cancel, dispute) | reasons per F09 |
| FUND-T69 | Provider fails once / twice | succeeds after retry; failed + `MoneyRetryRequest(refund)`, no ledger entry; confirm posts once |
| FUND-T70 | Refund funded from financial account (move back first); account balance after | account reduced by the amount; `moved_minor` consistent |
| FUND-T71 | `GET refunds` investor / founder / stranger / empty | fee fields vs null; 404; empty list |
| FUND-T72 | `refund_unmatched` | refunded, no ledger entry |
| FUND-T73 | Hypothesis: random payments, releases (posted directly), refunds | held balance never negative; refunded ≤ paid; Σ fees refunded ≤ fees paid |

## 7. Smoke run with curl (no test code)
With the dev stack and fake provider: (1) log in as demo investor and founder; (2) advance a seeded contract to AWAITING_FUNDING; (3) `GET /api/v1/contracts/{id}/phases/1/funding-instructions` and note `amount_due_minor`; (4) `POST /api/v1/dev/fake-payments/{request_id}/simulate {"outcome":"success"}`; (5) `GET /contracts/{id}`: COOLING_OFF; `GET /held-payment`: balance = phase amount; `GET /fees`: investor fee paid; (6) terminate and `GET /refunds`: refunded; (7) `manage.py ledger_check` prints Σ 0.

## 8. Gate
FUND-T01 … FUND-T73 written and passing; `make test` green; smoke run done; `ledger_check` exits 0 after the full suite.

## 9. Report (left blank; the Implementer fills this in)
- Test counts per file and the real summary line of `make test`
- Defects found and the smallest fixes applied, per feature
- Deviations from the feature files as built
- Smoke-run output

### Filled in after the run (2026-12-09)

> Added by the module checks: **FUND-T74** in `test_money_flow.py`. It is the regression test for P04: a returned phase in COOLING_OFF can be paid again. The pipeline checks P01–P10 are in `funding/tests/test_fund_pipeline.py`.

**Test counts per file** (73 IDs; parametrized cases counted separately: 87 tests, all passing)

| File | IDs | Tests |
|---|---|---|
| `ledger/tests/test_ledger.py` | FUND-T01 … T09 | 13 |
| `payments/tests/test_provider.py` | FUND-T10 … T16 | 7 |
| `funding/tests/test_held_phases.py` | FUND-T17 … T34 | 21 |
| `funding/tests/test_webhooks.py` | FUND-T35 … T44 | 11 |
| `funding/tests/test_fees.py` | FUND-T45 … T49 | 5 |
| `funding/tests/test_money_flow.py` | FUND-T50 … T55 | 6 |
| `funding/tests/test_deadlines.py` | FUND-T56 … T63 | 9 |
| `funding/tests/test_refunds.py` | FUND-T64 … T73 | 15 |

Shared setup: `funding/tests/support.py` (the §1 helpers and fixtures), imported by a `conftest.py` in each of the three test folders. Every test runs with eager Celery and the in-memory fake, and ends with `ledger_check` (must print "ok: every entry balances") plus a scan of logs, notifications and API responses for "escrow"/"custody". FUND run alone: `87 passed in 91.42s`.

**Whole backend suite** (`make test` equivalent, run in five batches on this machine as for every feature): 1,136 collected = 1,118 passed, 1 skipped, 5 failed, 12 errors.
- `platform`: 2 failed, 318 passed, 10 errors · `onboarding`: 141 passed · `auth, accounts, audit, advisory`: 3 failed, 305 passed, 2 errors · `startups, matching, jobs, files, notifications`: 203 passed, 1 skipped · everything else (contracts, ledger, payments, funding, …): 151 passed.
- Known environment-only: `test_p07` (ClamAV), `test_auth_t51` (500 ms argon2) and the 12 AI-service / real-time venv setup errors.
- Load flakes: `test_plat_f20_cached_read_is_fast`, `test_auth_pipeline::test_p04_password_change_ends_the_other_device`, `test_auth_t37_suspend_and_reactivate`. Each passed when rerun alone, twice. `test_pitch_t42_request_and_job` (flagged after FUND-F09) also passes alone.
- ruff clean on `ledger`, `payments` and `funding`. The only repo-wide ruff finding is B007 in `dashboards/tests/test_push.py`, which is already on the base branch. mypy: the baseline's 54 errors in 6 non-FUND test files and nothing new.

**Defects found:** none. Every failing assertion during the run came from my test code, not from FUND, and was corrected in the test (wrong admin area name, a CNTR trigger, a result name). No FUND code changed in this phase.

**Deviations from the feature files and this README, as built**
- FUND-T12: the README expects `100,000 → 800`. F02 §3's formula `min(0.8 %, cap 500)` (Stripe's price) gives 500, and the F02 report already flagged this. The test checks the formula: 10,000,000 → 500, 100,000 → 500, 50,000 → 400, and 100,000 → 800 with the cap lifted.
- `contract(...)` fixture: there is no contract seeder and LEGAL signing is not part of FUND. The fixture creates the contract from an agreed deal with the real `create_from_deal`, sets DRAFT → PENDING_SIGNATURES → AWAITING_FUNDING, and emits the real `contract.state_changed` event for each step. Everything FUND does from there runs for real.
- FUND-T18: after the 5th failure the payments circuit breaker opens, so the 6th attempt answers `provider_unavailable` without reaching the fake. The task still fails and logs `held_payment.create_failed`. The test then resets the breaker and shows `backfill_held_payments` finishing the job.
- FUND-T24: CNTR does not check the phase list (NEGO-F12 does), and contract terms are immutable by trigger. The invalid terms therefore come in through the deal.
- FUND-T42: the contract state does not change for a late payment. Its cancelled phase becomes `refunded` once the automatic refund (F09) succeeds.
- FUND-T53: a hold adds a `hold_set` row to the contract's transition log with no status change. "No transition" is checked as no status change.
- FUND-T59: the default payload (`phase_seq`, `refund`, `reason`) is checked on the `contract.state_changed` outbox event. CNTR does not copy it into `ContractTransition.detail`.
- FUND-T68: CNTR's mutual and dispute terminations need ACTIVE/DISPUTED flows from other modules. The mapping is driven through the real `contract.state_changed` event with each `event` and payload. `refund="none"` keeps the money.
- `ledger_check` after the full suite: the test database is dropped when pytest ends, so every FUND test runs `ledger_check` at teardown instead. The smoke run below also ends with it.

**Smoke run** (dev stack: API on `runserver` plus a Celery worker with beat, fake processor in Redis, `FAKE_PAYMENTS_DELIVERY=task`, a fresh database seeded with `seed --profile test`). There is no contract seeder or LEGAL signing in this stack, so step 2 and the terminate in step 6 ran through `manage.py shell`. Every other step used `curl`.
```
(1) logged in: investor token 337 chars, founder token 337 chars
(2) CONTRACT_ID=96aca96b-6de4-4346-925b-3a92cfa68934 (AWAITING_FUNDING)
(3) GET phases/1/funding-instructions → amount_due_minor 10100500 (10,000,000 + fee 100,000 + cost 500), status instructions_sent
(4) POST /dev/fake-payments/pr_1/simulate {"outcome":"success"} → {"payment_request_id":"pr_1","status":"succeeded"}
(5) GET contract → COOLING_OFF; GET held-payment → balance_minor 10000000, open; GET fees → frozen, investor_fees_paid_minor 100000
(6) terminated_admin → GET refunds → amount 10000000 + fee 100000 = 10100000, reason termination, succeeded; held-payment → balance 0, closed
(7) manage.py ledger_check → USD: entries=2 postings=7 sum_minor=0 / ok: every entry balances (exit 0)
```

**Gate (§8):** FUND-T01 … FUND-T73 are written and pass. The suite is green apart from the known environment-only failures and load flakes that pass when rerun alone. The smoke run is done and `ledger_check` exits 0.
