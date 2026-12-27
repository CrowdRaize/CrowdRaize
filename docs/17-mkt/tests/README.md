# MKT module: test README

Give this file to the Implementer **after MKT-F13 is ✅** and before `mkt.module.prompt.md`. It replaces per-feature test plans (A-33): every MKT test is written and run from here, in one pass, against the features as built.

Anyone checking the work can also use Section 14 on its own: a smoke run of the module without writing test code.

## 0. Instructions to the Implementer
1. Read `02-implementer-instructions.md` §6, `architecture/mkt-module.md` and the Implementation Reports (Section 9) of every MKT feature. Test the interface **as built and reported**; list every deviation from the feature files in Section 16.
2. Write the tests of the sections below in `apps/core/crowdraise/marketplace/tests/` (runner tests in `apps/ai/tests/`), one file per section as named. Put the test ID in each test name, e.g. `test_mkt_t51_failed_run_is_not_charged`.
3. Run them. When a test fails, find the real defect and fix it in the owning feature's code in the smallest way. Never change a test to match a bug, and never skip, xfail or weaken a test. List each fix in Section 16.
4. Run the whole suite with fakes forced, then the smoke run in Section 14: `PROVIDER_EMAIL=fake PROVIDER_PUSH=fake PROVIDER_LLM=fake PROVIDER_OAUTH_GOOGLE=fake PROVIDER_OAUTH_LINKEDIN=fake make test`
5. Update `progress.md` (the "MKT test README" row and the counts) and fill Section 16.
6. Stop and report. Do not start `mkt.module.prompt.md` until the gate in Section 15 is met.

## 1. Setup shared by all tests
Tools: pytest, pytest-django, factory_boy, time-machine, hypothesis. Real Postgres 17 and Redis 8; `PROVIDER_MODE=fake`, `FAKE_PAYMENTS_STORE=memory`, eager Celery. The model is always `FakeLLM` or `FakeAIClient`.

Add `marketplace/tests/support.py`:

| Fixture / helper | What it gives |
|---|---|
| `charging(on=True)` | the platform setting `CHARGING_ENABLED` |
| `listing(delivery, price=4900, run_fee=100, published=True)` | a listing taken through submit and approve |
| `buy(user, listing, startup=None)` | purchase paid through the fake webhook |
| `topped_up(user, amount)` | credits bought through the webhook |
| `run(purchase, inputs, script)` | a run with a scripted model, job drained |
| `seller_onboarded(user)` | an active `seller` payout account |
| `admin(perms)` | active admin with 2FA satisfied |
| `payable(seller)`, `credits(user)` | balances read from postings |

Rules: assert status **and** `error.code`. Every money test ends with `assert_balanced()`. No seller prompt, buyer input or output appears in logs, audit or outbox rows.

## 2. Listings (F01): `test_listings.py`

| ID | Scenario | Expected |
|---|---|---|
| MKT-T01 | Engineer creates, edits, submits a hosted and a portable listing | `draft` → `pending_review` |
| MKT-T02 | Founder, investor, pending engineer create | 403 |
| MKT-T03 | Schemas: all allowed types; nested, array, `$ref`, `pattern`, 21 properties | valid; 400 naming the path |
| MKT-T04 | Prices 0, 499, 500, over the maximum; run fee on a portable listing | ok; 400; ok; 400; 400 |
| MKT-T05 | Unknown tool or model, prompt too long, tokens 8,001 | 400 with the field |
| MKT-T06 | Package infected, foreign, wrong kind | 400 |
| MKT-T07 | Edit while `pending_review` or `suspended` | 409 `listing_locked` |
| MKT-T08 | Edit a published listing | `published_version` unchanged and still on sale |
| MKT-T09 | Another engineer reads, edits, deletes; delete a published one | 404; 409 |

## 3. Admin review (F02): `test_review.py`

| ID | Scenario | Expected |
|---|---|---|
| MKT-T10 | Approve | version 1 immutable, seller notified, audit row |
| MKT-T11 | Reject an edit of a published listing | version 1 still on sale; seller sees the reason |
| MKT-T12 | Suspend and reinstate | hidden and runs blocked; then as before |
| MKT-T13 | Missing reason; wrong status; same key twice | 400; 409; one decision |
| MKT-T14 | Admin without `marketplace`; seller; signed out | 403; 403; 401 |

## 4. Browse (F03): `test_browse.py`

| ID | Scenario | Expected |
|---|---|---|
| MKT-T15 | Each filter and combination | only matching listings |
| MKT-T16 | Each sort with ties, over three pages | stable, no repeats or gaps |
| MKT-T17 | Draft, pending first version, suspended, unpublished, seller suspended | absent; detail 404 |
| MKT-T18 | Detail JSON | no `system_prompt`, tools setup or package link; both schemas and samples present |
| MKT-T19 | Charging off | "free during the pilot" with real prices |
| MKT-T20 | Bad query values; query count for 1 and 50 cards | 400; constant |

## 5. Purchases (F04): `test_purchases.py`

| ID | Scenario | Expected |
|---|---|---|
| MKT-T21 | Buy at 4,900 and pay | `paid`; payable +4,410; fee +490; cost entry; both notified |
| MKT-T22 | hypothesis: fee split over random prices | seller part + fee = price, half up |
| MKT-T23 | Webhook replayed five times | one set of entries |
| MKT-T24 | Wrong amount, old request, unknown purchase, paid after `expired` | one `UnmatchedPayment` each; no access |
| MKT-T25 | Charging off, and price 0 with charging on | `paid` at once, amount 0, no entry |
| MKT-T26 | Own listing; already bought; foreign startup; unlisted | 409 `own_listing`; 409 `already_purchased`; 404; 404 |
| MKT-T27 | Payment fails, buy again | same row, second attempt works |
| MKT-T28 | Price changes between checkout and payment | the checkout price and version count |
| MKT-T29 | Unpaid after 7 days | `expired`; a new purchase is possible |
| MKT-T30 | Payment returned after access | entries reversed, access ended |
| MKT-T31 | Unsupported country; suspended buyer | 403 |
| MKT-T32 | Charging switched on after a free purchase | the purchase keeps its access; new runs are charged, because the fee is decided when a run is queued |

## 6. Downloads (F05): `test_downloads.py`

| ID | Scenario | Expected |
|---|---|---|
| MKT-T33 | First and later downloads | link ≤300 s; `delivered` once; counter grows |
| MKT-T34 | Stranger, seller, refunded, `pending` | 404 |
| MKT-T35 | Hosted listing; package later infected | 409 `not_portable`; 409 `file_not_available` |
| MKT-T36 | Newer version published | the bought version by default; the new one with `version=latest` |

## 7. Credits (F06): `test_credits.py`

| ID | Scenario | Expected |
|---|---|---|
| MKT-T37 | Top up 2,000 | balance 2,000 from postings; replay adds nothing |
| MKT-T38 | 499, 500, 100,000, 100,001; EUR | 400; ok; ok; 400; 400 |
| MKT-T39 | Charging off | 409 `charging_disabled`; balance still shown |
| MKT-T40 | Ten concurrent reservations over the balance (`transaction=True`) | never overspent |
| MKT-T41 | Capture and cancel, each twice | one entry; no entry; reserved back to 0 |
| MKT-T42 | Top-up payment returned after spending | negative balance; reserving → 402 |
| MKT-T43 | PoC generation and AI edit with charging on | price deducted; failure gives it back |
| MKT-T44 | PoC transaction rolls back after spending | no entry |
| MKT-T45 | PoC with too little credit; with charging off | POC's insufficient-credit error; nothing spent |
| MKT-T46 | hypothesis: random top-ups, reservations, captures | balance = Σ postings and is never negative without a return |

## 8. Hosted runs (F07): `test_runs.py`, `apps/ai/tests/test_marketplace_runner.py`

| ID | Scenario | Expected |
|---|---|---|
| MKT-T47 | Successful run with fee 100 | outputs stored; credits −100; payable +90; fee +10; `run_count` +1 |
| MKT-T48 | Inputs missing, wrong type, extra, too long | 400 with the field; nothing queued |
| MKT-T49 | Balance too small | 402 `insufficient_credits` with both amounts |
| MKT-T50 | Output invalid once, then valid | `succeeded` after one retry |
| MKT-T51 | Output invalid twice; provider error; time limit | `failed`, no charge, reservation cancelled, `run.failed` |
| MKT-T52 | Third concurrent run; 51st of the day | 409 `run_limit_concurrent`; 429 with `resets_at` |
| MKT-T53 | Pilot: 101st run of the month over two purchases | 429 `run_quota_exceeded`; no credits needed before |
| MKT-T54 | Platform cap and AI budget exhausted | 429; 503 `ai_paused_budget` |
| MKT-T55 | Stranger, seller, refunded purchase, portable listing, suspended listing | 404; 404; 404; 409; 409 |
| MKT-T56 | Runner: each tool, more than 4 calls, more than 6 steps | tool results as data; stops with an error |
| MKT-T57 | Runner: tool outside the definition or the catalogue | refused, not executed |
| MKT-T58 | Injection in inputs, seller prompt and search results | no extra tool, limits hold, seller prompt not revealed (`output_blocked`) |
| MKT-T59 | Worker dies during a run | job swept, reservation cancelled |
| MKT-T60 | New version published after the purchase | the run uses the purchased version |

## 9. Reviews (F08): `test_reviews.py`

| ID | Scenario | Expected |
|---|---|---|
| MKT-T61 | Portable after a download; hosted after a successful run | 201 |
| MKT-T62 | Not delivered; only failed runs; someone else's purchase | 403 `review_not_allowed` |
| MKT-T63 | Second review for one purchase | 409 `already_reviewed` |
| MKT-T64 | Edit by the author and by others | average recomputed, `edited_at`; 404 or 403 |
| MKT-T65 | Rating 0, 6, 4.5; text of 2,001 characters; HTML in text | 400; stored and returned as plain text |
| MKT-T66 | 20 concurrent reviews (`transaction=True`) | average and count equal the rows |

## 10. Seller payouts (F09): `test_seller_payouts.py`

| ID | Scenario | Expected |
|---|---|---|
| MKT-T67 | Earnings after sales, runs and a refund | every figure equals raw sums over postings |
| MKT-T68 | Weekly run, twice | one payout; payable 0 |
| MKT-T69 | Balances of 999 and 1,000 | not paid; paid |
| MKT-T70 | No account; suspended; bank-change hold; `user` hold | not paid, balance kept, paid later |
| MKT-T71 | One failure; two failures; Admin confirms | retried; one request; paid once |
| MKT-T72 | Lost provider response | same key, money moved once |
| MKT-T73 | Bank payout confirmed | no second ledger entry |
| MKT-T74 | Charging switched off with a positive balance | still paid |
| MKT-T75 | Engineer onboarding; founder and investor onboarding | kind `seller`; unchanged |

## 11. Refunds (F10): `test_refunds.py`

| ID | Scenario | Expected |
|---|---|---|
| MKT-T76 | Unused purchase within 14 days | full refund, entry reversed, 404 on access |
| MKT-T77 | After download; after a successful run; with an active run; day 15 | 409 `refund_not_allowed` with each reason |
| MKT-T78 | Only failed runs | refund allowed |
| MKT-T79 | Seller already paid | payable negative; the next sale covers it |
| MKT-T80 | Free purchase | `refunded`, no provider call |
| MKT-T81 | Download and refund at once (`transaction=True`) | exactly one succeeds |
| MKT-T82 | Provider fails twice, Admin confirms; late refund webhook, replayed | access stays ended; refunded once; no second effect |
| MKT-T83 | Same key twice; stranger | one refund; 404 |

## 12. Disputes and moderation hooks (F13): `test_disputes.py`

| ID | Scenario | Expected |
|---|---|---|
| MKT-T84 | Buyer raises within 14 days | dispute, hold on the seller's share, `held_minor` up |
| MKT-T85 | Day 15; seller raises; stranger raises; refunded purchase; second dispute | window error; 404; 404; 409; 409 |
| MKT-T86 | Engineer as buyer; engineer on a contract subject | 201; 403 |
| MKT-T87 | Weekly payout with an open dispute | the rest is paid, the share stays |
| MKT-T88 | Decide `refund` after a download, twice | refunded once despite the policy; hold released |
| MKT-T89 | Decide `continue`; then `refund` | hold released and paid later; 409 `already_decided` |
| MKT-T90 | Refund waits for the provider | `OutcomePending`; a later retry finishes it and emits `dispute.outcome_applied`; the second failure emits `dispute.outcome_failed` |
| MKT-T91 | Hide and restore a review | rating recomputed both times, author told, audit |
| MKT-T92 | Outcome `terminate`; hide without a reason | 422 `outcome_not_supported`; 400 |

## 13. Security and cross-cutting: `test_security.py`

| ID | Scenario | Expected |
|---|---|---|
| MKT-T93 | Every route signed out, wrong role, foreign id | 401; 403; 404 |
| MKT-T94 | Money POSTs without `Idempotency-Key` | 400 `idempotency_key_required` |
| MKT-T95 | Logs, audit and outbox after a full journey | no prompts, inputs, outputs, links or payment data |
| MKT-T96 | hypothesis: random sales, runs, refunds, payouts | Σ postings = 0; payable = earned − refunded − paid |
| MKT-T97 | FUND, MILE, DIST, POC suites | unchanged and green |
| MKT-T98 | OpenAPI | validates; every MKT operation id with its error codes |

Acceptance criteria covered: full lifecycle P01 in the module prompt, plus T21, T47, T61, T68, T76; balances equal postings T46, T67, T96; failed run not charged T51; non-buyers T34, T55; pilot T25, T53.

## 14. Smoke run (curl)
1. As an engineer, create a hosted listing, submit it; as an Admin with `marketplace`, approve it.
2. As a founder, `GET /api/v1/marketplace/listings?q=...` finds it; buy it. With charging off the purchase is `paid` at once.
3. `POST /api/v1/marketplace/purchases/$P/runs` → 202; poll until `succeeded`; read the output.
4. Review it with 5; the listing shows 5.00.
5. Turn charging on as Super Admin. Top up 2,000 and simulate the payment. Buy a second, paid listing and run it: credits fall by the fee.
6. As the engineer, `GET /api/v1/marketplace/seller/earnings` → figures match. Run `marketplace.pay_sellers` in the shell.
7. `manage.py ledger_check` and `manage.py reconcile` → both exit 0.

## 15. Gate
- [ ] MKT-T01 … MKT-T98 written and passing, no skips
- [ ] The whole suite is green (list environment-only failures with their cause)
- [ ] The smoke run in Section 14 was done and its output pasted below
- [ ] `make lint` clean; `manage.py ledger_check` and `manage.py reconcile` exit 0 at the end of the smoke run

## 16. Report (left blank; the Implementer fills this in)
- Test counts per file and the real summary line of the suite
- Defects found and the smallest fixes applied, per feature
- Deviations from the feature files as built
- Smoke-run output
