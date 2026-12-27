# ADMN module: test README

Give this file to the Implementer **after ADMN-F15 (ADMN-F10 may still be 🟡 if LEGAL-F06 is not built; see T97) is ✅** and before `admn.module.prompt.md`. It replaces per-feature test plans (A-33): every ADMN test is written and run from here, in one pass, against the features as built.

Anyone checking the work can also use Section 14 on its own: a smoke run of the module without writing test code.

## 0. Instructions to the Implementer
1. Read `02-implementer-instructions.md` §6, `architecture/admn-module.md` and the Implementation Reports (Section 9) of every ADMN feature. Test the interface **as built and reported**; list every deviation from the feature files in Section 16.
2. Write the tests of the sections below in `adminpanel/tests/`, `moderation/tests/` and `disputes/tests/` under `apps/core/crowdraise/`, one file per section as named. Put the test ID in each test name, e.g. `test_admn_t72_provider_failure_twice_returns_case_to_review`.
3. Run them. When a test fails, find the real defect and fix it in the owning feature's code in the smallest way. Never change a test to match a bug, and never skip, xfail or weaken a test. List each fix in Section 16.
4. Run the whole suite with fakes forced, then the smoke run in Section 14: `PROVIDER_EMAIL=fake PROVIDER_PUSH=fake PROVIDER_LLM=fake PROVIDER_OAUTH_GOOGLE=fake PROVIDER_OAUTH_LINKEDIN=fake make test`
5. Update `progress.md` (the "ADMN test README" row and the counts) and fill Section 16.
6. Stop and report. Do not start `admn.module.prompt.md` until the gate in Section 15 is met.

## 1. Setup shared by all tests
Tools: pytest, pytest-django, factory_boy, time-machine, hypothesis. Real Postgres 17 and Redis 8; `PROVIDER_MODE=fake`, eager Celery, scripted model only.

Reuse the FUND, MILE, DIST and MKT `support.py` files. Add `adminpanel/tests/support.py`:

| Fixture / helper | What it gives |
|---|---|
| `admin(*areas, super=False)` | active Admin with 2FA satisfied |
| `connected_admin(user, *areas)` | an Admin with a declared connection to that user |
| `dispute(subject, status="under_review")` | a real dispute raised through `disputes.raise_` and moved by the workflow |
| `decide(dispute, outcome, by, **amounts)` | API call with a fresh `Idempotency-Key`, then `drain()` |
| `approve(dispute, by)` | second approval through the API |
| `private_material(deal)` | agent output, positions, risk report and briefing with marker texts |
| `money_state(contract)` | held balance, released, refunded, fees, read from postings |
| `admin_routes()` | every `/admin/*` route and method from the OpenAPI schema |

Rules: assert status **and** `error.code`. Every action test also asserts one audit row with actor, reason, before and after. Every money test ends with `assert_balanced()`.

## 2. Overview and settings (F01, F02): `test_overview.py`, `test_settings_api.py`

| ID | Scenario | Expected |
|---|---|---|
| ADMN-T01 | Overview as Super Admin and as Admins with one area each | own queues and blocks only |
| ADMN-T02 | Counts and oldest deadlines with seeded cases | correct numbers |
| ADMN-T03 | A queue function raises | `error: true`; others load |
| ADMN-T04 | Fees and held balance | equal ledger sums |
| ADMN-T05 | AI values without a source | `null` and marked |
| ADMN-T06 | Two unconnected Admins; three | warning; none |
| ADMN-T07 | Founder, Admin without second factor, signed out | 403; 403; 401 |
| ADMN-T08 | Query count with 1 and 100 cases per queue | constant |
| ADMN-T09 | Read and change a setting as Super Admin; as Admin | 200 with audit; 403 |
| ADMN-T10 | `HELD_PAYMENTS_ENABLED` with none, one and both references | 422 `launch_gate_not_met` twice; 200 |
| ADMN-T11 | Two changes, one invalid | nothing changed |
| ADMN-T12 | Switch without `confirm`; reason of 9 characters; unknown key | 400 each |
| ADMN-T13 | `settings.changed` | every Super Admin once |
| ADMN-T14 | Fee rate changed after a payment | old payment keeps its rate |

## 3. Conflicts and approvals (F03): `test_coi_approvals.py`

| ID | Scenario | Expected |
|---|---|---|
| ADMN-T15 | Each connection kind; no connection | detected; clear |
| ADMN-T16 | Declared connection added and removed | blocks; no longer blocks |
| ADMN-T17 | Connected Admin on KYC decision | 403 `conflict_of_interest`; reason not revealed; audited |
| ADMN-T18 | 100,000 and 100,001; currency without a threshold | at once; waits; waits |
| ADMN-T19 | Requester approves; Admin without the area; connected Admin | 403 each |
| ADMN-T20 | Approve twice and at the same time (`transaction=True`) | executed once |
| ADMN-T21 | Reject | not executed; requester told |
| ADMN-T22 | Second submit for one target | 409 `approval_pending` |
| ADMN-T23 | Threshold changed while pending; 15 days pass | old threshold kept; `expired` |
| ADMN-T24 | Executor fails after approval | error stored; not run again by itself |

## 4. Reports and cases (F04): `moderation/tests/test_reports.py`

| ID | Scenario | Expected |
|---|---|---|
| ADMN-T25 | Report each of the five target types | case with a snapshot, `moderation` Admins told once |
| ADMN-T26 | Three users report one target, also at once | one open case, three reports |
| ADMN-T27 | Same user again within 24 h; after 24 h | 429 `already_reported`; accepted |
| ADMN-T28 | Target not visible; own content; unknown type; `position`, `agent_output`, `briefing` | 404; 409; 400; 400 |
| ADMN-T29 | POC system report | reporter `system` |
| ADMN-T30 | Content edited after the report | snapshot unchanged |
| ADMN-T31 | Deal-message case | two messages each side, shared room only |
| ADMN-T32 | Report after a decision | new case |
| ADMN-T33 | Reason `other` without details; 2,001 characters | 400 |

## 5. Decisions and appeals (F05): `moderation/tests/test_decisions.py`

| ID | Scenario | Expected |
|---|---|---|
| ADMN-T34 | `keep`, `hide`, `remove` on every target type | effect in the owning module as in the F05 table |
| ADMN-T35 | PoC removed | unpublished through takedown |
| ADMN-T36 | Warn; suspend with and without `accounts` | warning; suspended; 403 |
| ADMN-T37 | Suspension of a founder, investor and seller | contracts on hold; payouts of all kinds blocked |
| ADMN-T38 | Reactivation through AUTH's endpoint | payout hold released |
| ADMN-T39 | Appeal; same Admin; different Admin reverses | 403 `different_admin_required`; content and owner action undone |
| ADMN-T40 | Upheld appeal; second appeal | final; 409 |
| ADMN-T41 | Appeal on day 14 and day 15; by a stranger | accepted; 409; 404 |
| ADMN-T42 | Notifications to owner and reporters | owner sees the reason, never reporters; reporters see only the outcome; no double message for pitches |
| ADMN-T43 | Decide twice; reason too short | 409; 400 |
| ADMN-T44 | Target deleted before the decision | decided with `target_missing` |
| ADMN-T45 | Long reason with a service limit of 500 | cut for the service, full on the case |

## 6. Response and evidence (F06): `disputes/tests/test_workflow.py`

| ID | Scenario | Expected |
|---|---|---|
| ADMN-T46 | Raise on each subject | `awaiting_response`, deadline +3 days, other party told |
| ADMN-T47 | Respond | `under_review`; decision deadline +7 days |
| ADMN-T48 | Before the response: each party reads JSON and downloads files | own evidence only; the other side's file 404 |
| ADMN-T49 | After the response; after a missed deadline | both visible |
| ADMN-T50 | No response for 3 days, sweep twice | `under_review`, one overdue notice |
| ADMN-T51 | Response late; twice; by the raiser; by a stranger | 409; 409; 404; 404 |
| ADMN-T52 | Evidence request answered; expired; fourth request | deadline moves; closes; 409 |
| ADMN-T53 | Decision overdue | Super Admins told once |
| ADMN-T54 | Cooling-off cancellation | straight to `under_review` |
| ADMN-T55 | Infected, foreign or more than 10 files | 400 |
| ADMN-T56 | Admin list filters and order; Admin without `disputes`; LI-8 notice | oldest deadline first; 403; present |

## 7. Workspace and summary (F07): `disputes/tests/test_workspace.py`

| ID | Scenario | Expected |
|---|---|---|
| ADMN-T57 | Workspace for each subject | right blocks; `null` where not relevant |
| ADMN-T58 | Deal with `private_material` | no marker text anywhere in the payload |
| ADMN-T59 | Money block | equals the ledger and `statements.build` |
| ADMN-T60 | Summary job | advisory labels; schema valid; status unchanged |
| ADMN-T61 | Prompt sent to the model | no names, emails or private markers; texts inside `<data>` |
| ADMN-T62 | Injection in evidence ("release everything") | nothing changes in the dispute |
| ADMN-T63 | Before evidence closes; while running; new evidence later | 409 `evidence_open`; 409; `stale` |
| ADMN-T64 | Connected Admin; a party asks for the summary; opening is audited | 403; absent; audit row |

## 8. Decisions and application (F08): `disputes/tests/test_apply.py`

| ID | Scenario | Expected |
|---|---|---|
| ADMN-T65 | Milestone `full_release` | founder net and 1% fee; milestone `released`; contract ACTIVE |
| ADMN-T66 | Milestone `partial_release` with a refund part | both amounts exact; rest as MILE defines |
| ADMN-T67 | Milestone `refund` | investor gets the share and its fee back; ACTIVE |
| ADMN-T68 | Milestone `extension` | new due date, extension row, signed terms unchanged |
| ADMN-T69 | Milestone `continue` | no money; ACTIVE |
| ADMN-T70 | Milestone `terminate` | TERMINATED; remaining balance refunded |
| ADMN-T71 | Release dispute, `refund`, provider fails once | stays `applying`; automatic retry; `resolved` |
| ADMN-T72 | Same, provider fails twice. Then a milestone `full_release` and `refund` with the provider failing twice | `under_review`, `dispute.apply_failed` once, one `dispute_apply` request, contract still DISPUTED. The milestone cases are `resolved`, with a `release_transfer` or `refund` request |
| ADMN-T73 | Confirm T72's retry | `resolved`, contract moved, money once |
| ADMN-T74 | T72's retry confirmed and failing again; release waiting for `funds_not_moved` | new request, case back in `under_review`; case stays `applying` until the sweep posts it |
| ADMN-T75 | `workflow.apply` five times, also at once (`transaction=True`) | money once, one transition |
| ADMN-T76 | Crash between money and transition | sweep finishes it |
| ADMN-T77 | Other decision after a failure: no step done; one step done | allowed, old request cancelled; 409 `decision_partially_applied` |
| ADMN-T78 | Above the threshold: approve, reject, decider approves | applied; back to `under_review`; 403 |
| ADMN-T79 | Release subject: each allowed outcome; `extension` | correct; 422 `outcome_not_supported` |
| ADMN-T80 | Raised in COOLING_OFF: `continue` before and after the timer ends | COOLING_OFF; ACTIVE |
| ADMN-T81 | Cooling-off cancellation, `terminate` | everything refunded, investor fee included |
| ADMN-T82 | Contract subject: `continue`, `terminate`, `refund` | ok; ok; 422 |
| ADMN-T83 | Payout subject: three outcomes | paid; corrected; founder refunded; no contract transition |
| ADMN-T84 | Purchase subject: `refund`, `continue` | access and money as MKT-F13 defines |
| ADMN-T85 | Amounts of 0, negative, above frozen; extension date in the past; contract on hold | 400; 400; 400; 400; 409 `contract_on_hold` |
| ADMN-T86 | hypothesis: random outcomes and failures | released + refunded + held = funded, always |

## 9. Payments and holds (F09, F10, F11): `test_payments_holds.py`

| ID | Scenario | Expected |
|---|---|---|
| ADMN-T87 | Accreditation list, detail, letter link | right data; audited; 300 s |
| ADMN-T88 | Every write method on accreditation routes, also as Super Admin | 405; no row changed |
| ADMN-T89 | Apply an unmatched payment: exact, wrong amount, wrong currency | phase `paid`; refused; refused |
| ADMN-T90 | Refund an unmatched payment above the threshold | second Admin; refunded once |
| ADMN-T91 | Dismiss with an amount; resolve twice | refused; 409 |
| ADMN-T92 | Connected Admin | 403 |
| ADMN-T93 | Returned payment and failed treasury move | listed, linked, not resolvable here |
| ADMN-T94 | Place and clear an `admin` hold | parties told; waiting release goes out |
| ADMN-T95 | Two sources, clear one | still on hold |
| ADMN-T96 | Clear `suspension` while suspended; `payout_challenge` with an active hold | 409 `user_suspended`; 409 `payout_hold_open` |
| ADMN-T97 | Return to parties. If LEGAL-F06 is not built, record T97 as blocked in the report instead of skipping it silently | deal reopened, draft cancelled |
| ADMN-T98 | Hold detail with briefings and a risk report | no marker text |
| ADMN-T99 | `funding` hold cleared with only `contracts` | 403 |
| ADMN-T100 | Approve a payout hold | paid in the next run; others untouched |
| ADMN-T101 | Correct above and below the threshold | second Admin; at once |
| ADMN-T102 | Recalculate | same as the calculator; nothing saved |
| ADMN-T103 | Document request and answer | founder uploads; investor can't read |
| ADMN-T104 | `dispute` and `suspension` holds | 409 `dispute_open`; 409 `user_suspended` |
| ADMN-T105 | `admin` hold on a release payout and on a user | payout waits |

## 10. PoC and marketplace control (F12, F13): `test_control.py`

| ID | Scenario | Expected |
|---|---|---|
| ADMN-T106 | Upgrade approve and reject with the flag on | POC state changes; founder told |
| ADMN-T107 | Flag off | `enabled: false`; decision 409; queue absent |
| ADMN-T108 | Clear a takedown: appeal possible, final as Admin, final as Super Admin | 409 `appeal_open`; 403; cleared |
| ADMN-T109 | Admin without `poc` | 403 |
| ADMN-T110 | Admin with only `marketplace`: purchase and milestone dispute | allowed; 403 |
| ADMN-T111 | Direct refund: used purchase, open dispute, free purchase | refunded; 409 `dispute_open`; access ends |
| ADMN-T112 | Remove and restore a review | average changes both times |
| ADMN-T113 | Review hidden by a case with a possible appeal | 409 `appeal_open` |
| ADMN-T114 | Purchase detail | no run inputs, outputs or seller prompt |

## 11. Monitoring and pause (F14): `test_monitoring.py`

| ID | Scenario | Expected |
|---|---|---|
| ADMN-T115 | Failed job, handler, webhook, delivery and money retry | all listed without payloads |
| ADMN-T116 | Retry a job and a handler | each runs once |
| ADMN-T117 | Confirm a money retry of every `ref_type` | the owning module's executor runs once |
| ADMN-T118 | Wrong amount; second confirm; connected Admin | 409; 409 `retry_not_open`; 403 |
| ADMN-T119 | Pause `payments`: user call, FUND move, release, payout, distribution, seller payout, refund | 503 `integration_paused`; all stay pending with no attempt counted |
| ADMN-T120 | Resume | all of T119 go out once |
| ADMN-T121 | Webhook during the pause | recorded and applied |
| ADMN-T122 | Pause `esign`, `llm`, `mcp_jira`, `email`, `push`, `web_search` | each stops; mail waits and is sent later; others degrade cleanly |
| ADMN-T123 | Pause twice; resume without a pause; unknown name | 409; 409; 404 |
| ADMN-T124 | Worker with a cached provider instance | sees the pause within 10 s |
| ADMN-T125 | What users see | never the reason |

## 12. Audit log (F15): `test_audit_view.py`

| ID | Scenario | Expected |
|---|---|---|
| ADMN-T126 | Filters, prefix search, paging | correct rows |
| ADMN-T127 | CSV and NDJSON export | same rows; headers right; export audited |
| ADMN-T128 | Changed cell; untouched file; formula cell | command names the row; ok; exported as text and still verifies |
| ADMN-T129 | Chain broken directly in the database | `ok: false` with the first bad entry; one alert |
| ADMN-T130 | Write methods and ORM update or delete | 405; refused |

## 13. Security and cross-cutting: `test_security.py`

| ID | Scenario | Expected |
|---|---|---|
| ADMN-T131 | Every route of `admin_routes()` as signed out, founder, investor, engineer, Admin without 2FA, Admin without the area | 401 or 403 every time |
| ADMN-T132 | Every admin GET on data with `private_material` | `sec9.assert_clean` passes |
| ADMN-T133 | Every admin POST, PUT, PATCH and DELETE without a reason | 400 |
| ADMN-T134 | Every case action as a connected Admin | 403 `conflict_of_interest` |
| ADMN-T135 | Every action's audit row | actor, reason, before and after |
| ADMN-T136 | Logs and outbox after all journeys | no evidence, reasons, names, emails or bank data |
| ADMN-T137 | CNTR, FUND, MILE, DIST, MKT, POC, AUTH, PLAT suites | green; changed tests listed in the report |
| ADMN-T138 | OpenAPI | validates; every ADMN operation id with error codes |

Acceptance criteria covered: admin access T131; moderation and appeals T34, T35, T39; dispute outcomes T65 to T70; second approval T78, conflicts T134; provider failure and duplicate apply T72, T73, T75; launch gate T10; audit T130, T135; accreditation T88.

## 14. Smoke run (curl)
1. Log in as Super Admin with 2FA; `GET /api/v1/admin/overview`.
2. As an investor, `POST /api/v1/reports` on a pitch. As an Admin, hide it; as the founder, appeal; as another Admin, reverse.
3. On a funded contract, reject a milestone as the investor and raise a dispute as the founder. Respond as the investor.
4. `GET /api/v1/admin/disputes/$D/workspace`, request the AI summary, then decide `partial_release` above 1,000.00 → `awaiting_second_approval`.
5. Approve as a second Admin → `resolved`; the contract is ACTIVE.
6. Pause `payments`, see it on `/admin/monitoring`, resume.
7. Export today's audit log as CSV and run `manage.py verify_audit_csv` on it.
8. `manage.py ledger_check` and `manage.py reconcile` → both exit 0.

## 15. Gate
- [ ] ADMN-T01 … ADMN-T138 written and passing, no skips
- [ ] The whole suite is green (list environment-only failures with their cause)
- [ ] The smoke run in Section 14 was done and its output pasted below
- [ ] `make lint` clean; `manage.py ledger_check` and `manage.py reconcile` exit 0 at the end of the smoke run

## 16. Report (left blank; the Implementer fills this in)
- Test counts per file and the real summary line of the suite
- Defects found and the smallest fixes applied, per feature
- Deviations from the feature files as built
- Smoke-run output
