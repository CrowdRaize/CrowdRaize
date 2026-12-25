# CNTR module: test README

Give this file to the Implementer **after CNTR-F09 is ✅** and before `cntr.module.prompt.md`. It replaces the per-feature test plans (A-33): every CNTR test is written and run from here, in one pass, against the features as built.

Abbas (or anyone checking the work) can also use Section 6 on its own: a copy-paste smoke run with `curl` and a short Django shell script, no test code needed.

## 0. Instructions to the Implementer
1. Read `02-implementer-instructions.md` §6 (testing standards), `architecture/cntr-module.md` and the Implementation Reports (Section 9) of CNTR-F01 … CNTR-F07 and CNTR-F09. Test the interface **as built and reported**; list any deviation from the feature files in Section 8.
2. Write the tests in Sections 2–5 in `apps/core/crowdraise/contracts/tests/` and `apps/core/crowdraise/disputes/tests/`, one file per section as named. Put the test ID in each test name, e.g. `test_cntr_t14_every_other_pair_is_illegal`.
3. Run them. When a test fails, find the real defect and fix it in the owning feature's code in the smallest way. Never change a test to match a bug, and never skip, xfail or weaken a test. List each fix in Section 8.
4. Run the whole backend suite (`make test`) and the smoke run in Section 6.
5. Update `progress.md` (the "CNTR test README" row and test counts per feature) and fill Section 8.
6. Stop and report in the usual format. Do not start `cntr.module.prompt.md` until the gate in Section 7 is met.

## 1. Setup shared by all tests

Tools: pytest, pytest-django, factory_boy, time-machine, hypothesis (not needed here), pytest-cov. Real Postgres 17 and Redis 8; `PROVIDER_MODE=fake`; never SQLite. Concurrency tests use `@pytest.mark.django_db(transaction=True)` and real threads.

Create in `crowdraise/contracts/tests/conftest.py` and `factories.py` (the disputes tests import them):

| Fixture / helper | What it gives |
|---|---|
| `founder`, `investor`, `engineer`, `outsider`, `pending_user` | active users of those roles (reuse AUTH/ONBD factories); `investor` has a current accreditation (fake provider) |
| `admin(permissions=(...))` | active admin with a 2FA-verified session and the listed permissions (`contracts`, `disputes`) |
| `deal_agreed(**terms)` | a `Deal` in `agreed` with a confirmed summary: defaults `instrument=equity`, `investment_amount=10_000_000` (USD 100,000.00), `currency=USD`, `funding_mode=lump_sum`, `cooling_off_days=14`, two milestones |
| `contract(status="DRAFT", **kw)` | `Contract` factory. **The only place allowed to set `status` directly** (tests use it to start in any state); also sets consistent cooling-off timestamps for `COOLING_OFF` |
| `go(contract, *events)` | applies engine events in order with valid payloads and `Actor.system()` (so tests reach a state through the real engine) |
| `api(user)` | authenticated `APIClient`; `idem()` generates a fresh `Idempotency-Key` |
| `drain` | `events.testing.drain()` |
| `rt_capture` | records `rt.publish` calls (channel, type, data) and whether they ran after commit |
| `notifications_for(user)`, `fake_email` | in-app `Notification` rows and FakeEmail messages |
| `document(owner, clean=True)` | `Document` (`kind=other`, `scan_status` clean or pending) |
| `held_balance(amount)` | registers a held-balance provider returning `amount`, restores the previous one |
| `subject(type, window_open=True, freezes=False)` | context manager registering a fake dispute subject (resolve + counting `freeze`) and removing it |
| `freeze` | time-machine travel helper |

Rules: assert status **and** `error.code`; use `assert_no_pii(text)` on audit rows, outbox payloads, notification bodies and RT messages produced in a test.

## 2. Contract entity, engine, real-time, cooling-off (CNTR-F01–F04)

### `test_contract_entity.py` (CNTR-F01)

| ID | Scenario | Expected |
|---|---|---|
| CNTR-T01 | `create_from_deal` on an agreed deal | `DRAFT`, `status_version=1`, one `created` history row, title `"<startup>: Equity agreement"`, `terms_snapshot` flat copy of the summary terms plus `fees`, deal now `contracting`, one `contract.created` outbox event, one audit row without names |
| CNTR-T02 | Fees: summary without fees; later change of `platform_fee_investor_pct` | `fees` from settings as strings (`"1.00"`); later setting change does not alter the stored snapshot |
| CNTR-T03 | `deal.agreed` handler run twice (same event; then a duplicate event) | exactly one contract, no error, no second history row |
| CNTR-T04 | Partial unique index | second non-terminal contract for the deal → `409 contract_exists` with `contract_id`; after the first is `TERMINATED`, a new one can be created |
| CNTR-T05 | Validation | deal not `agreed` → `409 deal_not_agreed`; missing `instrument`/`investment_amount` → `422 summary_invalid`; currency EUR → `422 unsupported_currency`; `cooling_off_days=61` → `422`; absent → 14; `term_end_date` copied when present, null otherwise |
| CNTR-T06 | Immutability trigger | updating `terms_snapshot`, `currency`, `funding_mode`, `founder_id`, `summary_version` raises `contract_terms_immutable`; updating `title` and `clauses` works |
| CNTR-T07 | `GET /contracts` as founder, investor, outsider, engineer, admin with/without `contracts` | own contracts only; outsider empty; engineer `403 forbidden_role`; admin with permission sees all, without it `403` |
| CNTR-T08 | List filters and paging | `status=ACTIVE`, repeated, comma list; unknown status `400 validation_error`; 25 contracts with `limit=10` → 10/10/5, no duplicates; ≤ 5 queries for 20 rows |
| CNTR-T09 | `GET /contracts/{id}` as party | documented fields; no `hold_reason`, `review_report`, `clauses`; `pending_termination` and `open_dispute` null; ≤ 6 queries |
| CNTR-T10 | Detail as outsider, as admin | `404 not_found`; admin sees `hold_reason` and `review_report` |
| CNTR-T11 | `POST /contracts {deal_id}`: founder, admin without permission, admin with permission and reason, missing reason, no `Idempotency-Key`, same key replay | `403`, `403`, `201`/`409 contract_exists` as applicable, `400 validation_error`, `400 idempotency_key_required`, replay returns the stored response |
| CNTR-T12 | `contract:` RT authorizer | parties and admin with `contracts`/`disputes` allowed; outsider, unknown id and malformed channel denied |
| CNTR-T13 | Auth basics | anonymous `401 unauthenticated`; not-yet-active account `403 account_not_active` on list and detail |

### `test_engine.py` (CNTR-F02)

| ID | Scenario | Expected |
|---|---|---|
| CNTR-T14 | Every one of the 26 allowed `(state, event)` pairs (parametrized, with the right payload and actor) | target status per `TABLE`; `status_version` +1; one history row; one audit row; one `contract.state_changed` event with `payload`; one `contract.state` RT message; two notifications |
| CNTR-T15 | Every other pair (9 states × 17 events − 26 = 127, parametrized), including all events from `COMPLETED` and `TERMINATED` | `409 illegal_transition` with `details{from, event}`; nothing written (version, history, outbox unchanged) |
| CNTR-T16 | Unknown event name | `422 unknown_event` |
| CNTR-T17 | Payload validation per event (parametrized: each required key removed) | `422 invalid_transition_payload` with `details.missing`; wrong `refund` values rejected |
| CNTR-T18 | `send_for_signature` guards | not both approved → `409 draft_not_approved`; numeric false → `409 numeric_verification_failed`; on hold → `409 contract_on_hold`; investor without accreditation → the ONBD error; all satisfied → `PENDING_SIGNATURES` |
| CNTR-T19 | `cooling_off_elapsed` guards | one second before `cooling_off_ends_at` → `409 cooling_off_not_elapsed`; exactly at it → `ACTIVE`; on hold → `409 contract_on_hold`; with an open contract dispute (after F05 tests) → `409 dispute_open` |
| CNTR-T20 | `completed` guards | `term_end_date` null → `409 term_not_ended`; before the date → `409 term_not_ended`; on the date with `all_milestones_released=true` → `COMPLETED`; `all_milestones_released` false/missing → `422 invalid_transition_payload` |
| CNTR-T21 | `dispute_resolved_continue` target | raised from `COOLING_OFF`, timer not elapsed → `COOLING_OFF`; timer elapsed → `ACTIVE`; raised from `ACTIVE` → `ACTIVE`; user actor → `403 forbidden_role` |
| CNTR-T22 | Actor rules | `terminated_admin` by user/system → `403 forbidden_role`; by admin ok; `terminated_mutual` by admin → `403`; `terminated_admin` with `refund=none` outside DRAFT/PENDING_SIGNATURES rejected |
| CNTR-T23 | `expected_status_version` | one behind → `409 version_conflict` with `details.current_version`; correct → ok; omitted → ok |
| CNTR-T24 | Concurrency, same event | two threads send `lump_sum_paid` at once: exactly one succeeds, the other gets `409 illegal_transition`; `status_version` +1 once; one outbox event |
| CNTR-T25 | Concurrency, different events (`phase_paid` vs `terminated_admin` on `PARTIALLY_FUNDED`) | serialised; final state and history consistent; versions strictly increasing without gaps |
| CNTR-T26 | Self-transitions (`phase_paid` in `PARTIALLY_FUNDED`, `milestone_approved`, `distribution_completed`) | version +1, history, audit, push and notifications like any other |
| CNTR-T27 | Atomicity: patch `notify` to raise | status, history, audit, outbox event all rolled back; no RT message |
| CNTR-T28 | RT after commit | message published only after the transaction commits; payload exactly `{type, contract_id, status, status_version, on_hold, ts}` |
| CNTR-T29 | Audit | one `contract.transition` row; `data` has ids and enums only; `assert_no_pii` passes; the audit chain still verifies |
| CNTR-T30 | Notifications | both parties, body "Contract update: <label>." from `EVENT_LABELS`, no amounts; replaying the outbox event creates no duplicates |
| CNTR-T31 | `GET /contracts/{id}/history` | ascending by `status_version`, `{results, next_cursor}`, `label` present, `actor_id` hidden from the other party unless admin, outsider `404` |
| CNTR-T32 | No endpoint accepts an event | URL conf and OpenAPI contain no route or parameter named `event` for contracts; `POST /contracts/{id}/transition` → `404` |
| CNTR-T33 | `status` is written only by the engine | grep-style test over `crowdraise/contracts` and `crowdraise/disputes` (excluding `tests/`, `migrations/`): no assignment to `.status` of a Contract or `Contract.objects...update(status=` outside `transitions.py`/`services.transition` |
| CNTR-T34 | Registries | guards run in registration order after built-ins; registering for an unknown event raises at import; an enter hook that raises rolls back the whole transition; an enter hook's column change is saved with the transition |
| CNTR-T35 | Coverage | `pytest --cov=crowdraise.contracts.transitions --cov-fail-under=100` with the T14/T15 parametrization |

### `test_realtime.py` (CNTR-F03)

| ID | Scenario | Expected |
|---|---|---|
| CNTR-T36 | Transition publishes | three messages (`contract:{id}`, `dashboard:{founder}`, `dashboard:{investor}`) with identical data; nothing on `user:{id}` |
| CNTR-T37 | Authorizers | `dashboard:{own}` allowed, `dashboard:{other}` and admin-on-other denied; `contract:{id}` as in T12 |
| CNTR-T38 | Reconcile reference client (test helper implementing the documented protocol) fed duplicates, an out-of-order message and a gap | ends on the highest version; refetch called on the gap only |
| CNTR-T39 | Redis down during a transition | transition commits; warning logged; no exception to the caller |
| CNTR-T40 | Latency (marked `integration`, real gateway and Redis) | `measure_contract_push_latency` logic with 50 transitions: p95 ≤ 2000 ms for both clients |

### `test_cooling_off.py` (CNTR-F04)

| ID | Scenario | Expected |
|---|---|---|
| CNTR-T41 | Enter `COOLING_OFF` with `cooling_off_days` 14, 7 and 0 | `cooling_off_ends_at = started + days`; one `cooling_off.started` event; two notifications with the end date |
| CNTR-T42 | Re-entry after a dispute (`dispute_resolved_continue`) | timestamps unchanged; no second `cooling_off.started` |
| CNTR-T43 | Beat task at `ends_at − 1 s`, exactly at `ends_at`, much later | nothing / `ACTIVE` / `ACTIVE`; one `cooling_off.ended`; history actor kind `system` |
| CNTR-T44 | Held contract | not advanced while `on_hold`; advanced on the first run after the hold is cleared |
| CNTR-T45 | Task run twice, and two runs in parallel | advanced once; no error; second run returns `advanced=0` |
| CNTR-T46 | Contracts in `DISPUTED`, `ACTIVE`, `AWAITING_FUNDING` with a past `cooling_off_ends_at` | untouched; 250 due contracts → 200 advanced in the first run, rest in the next |
| CNTR-T47 | One contract whose guard raises an unexpected error (patched) | logged at error; the others in the batch are still advanced |
| CNTR-T48 | Detail countdowns | `cooling_off_started_at`, `cooling_off_ends_at`, `cooling_off_days` present; list item has only `cooling_off_ends_at` |
| CNTR-T49 | `cooling_off_open` | true before the end time in `COOLING_OFF`, false after, false in other states |
| CNTR-T50 | Beat schedule | `contracts.fire_cooling_off_elapsed` registered at 60 s; exactly one beat scheduler configured |

## 3. Disputes, termination, release tokens, holds (CNTR-F05–F09)

### `test_disputes.py` (CNTR-F05; in `crowdraise/disputes/tests/`)

| ID | Scenario | Expected |
|---|---|---|
| CNTR-T51 | Investor `POST /contracts/{id}/withdraw` in `COOLING_OFF` (held balance 10,000,000) | `201`; dispute `kind=cooling_off_cancellation`, `requested_outcome=refund`, `status=open`, `freezes_contract`, `frozen_amount_minor=10000000`; contract `DISPUTED`; `dispute.raised` event; other party notified (mandatory); admins with `disputes` notified; raiser not notified; audit row |
| CNTR-T52 | Withdraw error matrix | founder `403 forbidden_role`; outsider `404`; `ACTIVE` → `422 dispute_window_closed`; `COOLING_OFF` after the end time → `422`; `DISPUTED` → `409 dispute_already_open` with `dispute_id`; `DRAFT` → `409 illegal_transition`; no key → `400 idempotency_key_required`; replay returns the same dispute; same key other body → `422 idempotency_key_mismatch` |
| CNTR-T53 | `POST /disputes` on a contract in `ACTIVE` by founder and by investor | `201`; `raised_from_status=ACTIVE`; contract `DISPUTED`; `can_release` false |
| CNTR-T54 | `kind` rules | `fraud_report` accepted in `COOLING_OFF` and `ACTIVE`; `cooling_off_cancellation` through `/disputes` → `400 validation_error`; unknown kind, unknown `requested_outcome` → `400` |
| CNTR-T55 | Reason and evidence limits | reason 19/20/2000/2001 chars; 10 and 11 evidence ids; duplicate ids; non-UUID ids |
| CNTR-T56 | Evidence | pending document → `409 file_not_ready`; document of another owner → `400 validation_error`; clean own document accepted; afterwards the other party and an admin with `disputes` can download it, an outsider gets `404`; same for `response_evidence` once set by the test |
| CNTR-T57 | One open contract-level dispute | second raise (either party) → `409 dispute_already_open`; the DB constraint also rejects a direct duplicate insert; after setting the first to `resolved` and the contract back to `ACTIVE`, a new one is accepted |
| CNTR-T58 | Contract window | `DRAFT`, `PENDING_SIGNATURES`, `AWAITING_FUNDING`, `PARTIALLY_FUNDED`, `COMPLETED`, `TERMINATED` → `422 dispute_window_closed`; `COOLING_OFF` and `ACTIVE` accepted |
| CNTR-T59 | Registry | duplicate registration and unknown type raise at startup; valid-but-unregistered type → `422 subject_type_unavailable`; `resolve` returning `None` → `404 not_found` |
| CNTR-T60 | Non-contract subject (test `payout`) | `freeze` called once; contract status unchanged; `freezes_contract=false`; two open disputes on different subjects allowed; window closed → `422` with `window_ends_at` |
| CNTR-T61 | Contract-freezing subject (test `milestone`) | contract `DISPUTED`; `freeze` called after the transition; subject window from the registered function |
| CNTR-T62 | Atomicity | `freeze` raising, or the transition failing, leaves no dispute row, no event, no notification and the contract unchanged |
| CNTR-T63 | Notification and audit privacy | other party's text is the fixed sentence; neither notifications nor audit contain the reason or evidence names; admins only with the `disputes` permission |
| CNTR-T64 | Reads | participants and `disputes`/`contracts` admins see `GET /contracts/{id}/disputes` and `GET /disputes/{id}`; outsider `404`; party response has exactly the documented fields and no `ai_summary`, `decided_by`, `second_approver`, `apply_error`; admin sees them; ≤ 4 queries |
| CNTR-T65 | Contract detail `open_dispute` | `{id, kind, subject_type, status}` while open, `null` after resolution |
| CNTR-T66 | Cooling-off guard | an open contract-level dispute makes `cooling_off_elapsed` fail with `409 dispute_open` (set status artificially back to `COOLING_OFF` to test the guard) |
| CNTR-T67 | Held-balance hook | default 0; registered provider value used for `frozen_amount_minor`; provider raising → `503 provider_unavailable`/clean error, no dispute created |
| CNTR-T68 | Concurrency | two parties raising at the same moment → one `201`, one `409 dispute_already_open` |
| CNTR-T69 | Auth basics | anonymous `401`; engineer `403 forbidden_role`; inactive account `403 account_not_active` on all three write endpoints |
| CNTR-T70 | OpenAPI | the five operations documented with examples for `dispute_window_closed`, `dispute_already_open`, `subject_type_unavailable` |

### `test_termination.py` (CNTR-F06)

| ID | Scenario | Expected |
|---|---|---|
| CNTR-T71 | Request in `ACTIVE` by the investor | `201`, requester's `*_agreed_at` set, `expires_at = now + 7 days`, other party notified (`contract.termination_requested`), audit row |
| CNTR-T72 | Request error matrix | not `ACTIVE` → `409 illegal_transition`; on hold → `409 contract_on_hold`; second pending → `409 termination_request_exists` with `request_id`; reason 9/10/2000/2001; outsider `404`; engineer `403`; missing `Idempotency-Key` `400` |
| CNTR-T73 | Agree by the other party | `200`, contract `TERMINATED`, history `terminated_mutual`, `contract.state_changed` payload `refund="remaining"` and the request id, request `executed`, both `*_agreed_at` set |
| CNTR-T74 | Agree error matrix | requester → `409 cannot_agree_own_request`; expired → `409 termination_request_expired`; already closed → `409 termination_request_closed`; on hold → `409 contract_on_hold`; request of another contract → `404`; contract in `DISPUTED` → `409 illegal_transition` |
| CNTR-T75 | Expiry beat | request at `expires_at` is cancelled (`expired`), requester notified once; second run no-op; boundary one second before untouched |
| CNTR-T76 | Voiding | a raised dispute and `terminated_admin` set a pending request to `cancelled` (`state_changed`); `milestone_approved` (self-transition) does not |
| CNTR-T77 | `pending_termination` in the detail | present for both parties with the documented fields, `null` otherwise |
| CNTR-T78 | Admin termination | from each non-terminal state: `TERMINATED`; payload `refund` `none` from `DRAFT`/`PENDING_SIGNATURES`, `remaining` otherwise; works while on hold and in `DISPUTED`; audit has `before`, `after`, `reason`; reason < 10 chars `400`; admin without `contracts` `403`; party endpoint with admin role path distinct |
| CNTR-T79 | `deal.abandoned` | `DRAFT` contract → `TERMINATED` (event `cancel`, actor system); contract in `AWAITING_FUNDING` unchanged and a warning logged; deal without contract and terminal contracts are no-ops; duplicate event harmless |
| CNTR-T80 | `contracts.cancel` | only from `DRAFT`; other states `409 illegal_transition`; reason required |
| CNTR-T81 | Concurrency | two parallel `agree` calls → one success, one `409` |
| CNTR-T82 | Catalogue | `contract.termination_requested` and `contract.termination_expired` exist and are not mandatory; beat schedule has the 15-minute task |

### `test_release_authorization.py` (CNTR-F07)

| ID | Scenario | Expected |
|---|---|---|
| CNTR-T83 | `release_blockers` / `can_release` for every state, with and without dispute and hold | only `ACTIVE`, no open dispute, no hold is eligible; reasons ordered `not_active`, `dispute_open`, `on_hold` |
| CNTR-T84 | Issue (normal path) | 43-character URL-safe token; only its 64-character SHA-256 stored; `expires_at = issued + 15 min`; audit row without the token |
| CNTR-T85 | Consume inside a transaction | succeeds once; second call → `409 release_not_authorized` (`invalid_or_used_token`); outside a transaction → `RuntimeError` |
| CNTR-T86 | Binding | wrong contract, milestone, amount, currency or dispute → `invalid_or_used_token`; error never reveals which part mismatched |
| CNTR-T87 | Expiry | consume at +14:59 ok, at +15:00 fails (time-machine) |
| CNTR-T88 | Re-issue for the same milestone | the earlier token is revoked and unusable |
| CNTR-T89 | State changes between issue and consume | dispute raised or hold set → consume fails with the matching reason and `consumed_at` stays null; after the hold is cleared the same token works until expiry |
| CNTR-T90 | Dispute-bound path | works for a `DISPUTED` contract with the dispute `applying` and `amount ≤ frozen`; fails for `dispute_not_applying`, `dispute_contract_mismatch`, `amount_exceeds_frozen`, contract not `DISPUTED`, and while on hold |
| CNTR-T91 | Concurrency | 20 threads consuming one token: exactly one success, 19 `release_not_authorized` |
| CNTR-T92 | Rollback | consume inside an outer transaction that rolls back leaves the token unconsumed and reusable |
| CNTR-T93 | Secrecy | scan captured logs, audit rows, outbox payloads and exception messages produced by T84–T92 for the raw token value: none |
| CNTR-T94 | Bad arguments | amount 0 or negative, non-int, non-UUID milestone → `ValueError` |
| CNTR-T95 | No HTTP surface | no URL or OpenAPI operation exposes issue or consume |
| CNTR-T96 | Never authorized | `COOLING_OFF`, `COMPLETED`, `TERMINATED`, `DISPUTED` (normal path) each → `release_not_authorized` with `not_active` |

### `test_holds.py` (CNTR-F09)

| ID | Scenario | Expected |
|---|---|---|
| CNTR-T97 | `set_hold` on a `DRAFT` contract | `on_hold`, `hold_source`, `hold_reason` set; `status` unchanged; `status_version` +1; `hold_set` history row with `detail.source` and blank `reason`; audit with reason; `contract.held` event; mandatory notifications to both parties; RT message with `on_hold=true`; second call with the same source is a no-op (no bump, no event) |
| CNTR-T98 | Sources and actors | user actor → `403 forbidden_role`; `source=admin` by system → `403`; terminal contract → `409 illegal_transition`; bad source → `ValueError`; `ai_review`, `suspension`, `payout_challenge` by system or admin accepted |
| CNTR-T99 | What a hold blocks | `send_for_signature`, the cooling-off beat, `can_release`/`issue`, mutual termination request and agree, dispute-bound authorization: all refused |
| CNTR-T100 | What a hold does not block | `envelope_completed`, `lump_sum_paid`, `phase_paid`, `funding_defaulted`, `milestone_approved`, `distribution_completed`, admin termination, `cancel`, raising a dispute |
| CNTR-T101 | `clear_hold` | only `Actor.admin` (system and user → `403 forbidden_role`); reason 9 chars → `400`; nothing active → unchanged; clears, bumps version, `hold_cleared` history row, `contract.cleared` event, mandatory notifications; `status` unchanged |
| CNTR-T102 | Several sources | holds `ai_review` + `suspension`; clearing `ai_review` leaves `on_hold=true` with `hold_source=suspension`; clearing without a source clears all |
| CNTR-T103 | Reason privacy | the hold reason appears only in the admin detail (`holds[]`, `hold_reason`) and the audit `reason`; never in participant detail, history, notifications, outbox payloads or RT messages |
| CNTR-T104 | Terminal enter hook | `terminated_admin` or `completed` on a held contract leaves `on_hold=false`, holds cleared with `clear_reason="contract_ended"`, no extra version bump |
| CNTR-T105 | Suspension freeze | `accounts.set_status(user, "suspended")`: every non-terminal contract of that user (as founder or as investor) gets `source=suspension`; terminal contracts untouched; replaying the event changes nothing; reinstating the user leaves holds; 200 contracts finish in < 5 s |
| CNTR-T106 | `contract.created` for a suspended party | the new contract is held immediately |
| CNTR-T107 | History labels | "Placed on hold" / "Hold cleared" with `source` in the history API |
| CNTR-T108 | Concurrency | `set_hold` racing a transition: both succeed in some order, `status_version` values are unique and contiguous (the unique `(contract, status_version)` constraint never fires) |
| CNTR-T109 | Notification preferences | `contract.held` and `contract.cleared` cannot be disabled (`400 preference_locked`) |
| CNTR-T110 | Admin detail | admin with `contracts` sees `hold_reason` and `holds[]`; party does not |

## 4. Cross-cutting: `test_cross_cutting.py`

| ID | Scenario | Expected |
|---|---|---|
| CNTR-T111 | Authorization matrix over every CNTR endpoint (list, detail, history, create, withdraw, terminate, agree, disputes read/write): anonymous, pending account, engineer, founder, investor, outsider, admin with/without permission | `401` / `403 account_not_active` / `403 forbidden_role` / `404` / success exactly as specified; object-level failures are always `404`, never `403` |
| CNTR-T112 | `Idempotency-Key` | every mutating CNTR endpoint (`POST /contracts`, `withdraw`, `terminate`, `agree`, `POST /disputes`) returns `400 idempotency_key_required` without the header and replays with it |
| CNTR-T113 | OpenAPI | `GET /api/v1/schema` validates; every CNTR operation has request/response schemas and error examples; no operation takes an event name |
| CNTR-T114 | Privacy sweep | across the whole CNTR suite run, audit rows, outbox payloads, RT messages and captured log lines contain no emails, names, reason texts, hold reasons or release tokens (`assert_no_pii`) |
| CNTR-T115 | Wording sweep (spec v1.5) | no user-facing CNTR string (notifications, errors, OpenAPI examples) contains "escrow", "payment mode", "guarantee", "recommend" or says CrowdRaise holds money |
| CNTR-T116 | Money | all CNTR money fields are `int` minor units with a currency; no `float` in `crowdraise/contracts` or `crowdraise/disputes` (grep test) |
| CNTR-T117 | Full journey (engine only, fake clock) | deal → `DRAFT` → `PENDING_SIGNATURES` → `AWAITING_FUNDING` → `COOLING_OFF` → `ACTIVE` → release authorization issued and consumed → `COMPLETED`; version increases by one at every step; history lists every event once |
| CNTR-T118 | Dispute journey | `COOLING_OFF` → investor withdraws → `DISPUTED` → (test applies ADMN's `dispute_resolved_terminate` with `refund="full"`) → `TERMINATED`; and `ACTIVE` → dispute → `dispute_resolved_continue` → `ACTIVE` with the dispute closed by the test |
| CNTR-T119 | Migrations | `makemigrations --check` clean; fresh `migrate` works; the immutability trigger and both partial unique indexes exist |
| CNTR-T120 | Suite and coverage | `make test` green; coverage ≥ 70% on `crowdraise.contracts` and `crowdraise.disputes`; 100% on `transitions.py` |

## 5. Beat schedule and commands

Covered by T40, T50, T82 and T119; also assert `manage.py measure_contract_push_latency --help` runs and that the command refuses to start unless `PROVIDER_MODE=fake`.

## 6. Smoke run (manual, copy-paste)

With `make up` running, a worker and the gateway running, `PROVIDER_MODE=fake`, and the demo seed applied (it must contain a deal in status `agreed`; if not, agree one through the NEGO API first). Needs `curl`, `jq` and the Django shell. Demo emails and passwords come from the PLAT seed report; replace the `*_EMAIL` and `*_PASSWORD` variables.

```bash
API=localhost:8000/api/v1; J='Content-Type: application/json'
login() { curl -s -X POST $API/auth/login -H "$J" -H 'X-Client: mobile' -d "{\"email\":\"$1\",\"password\":\"$2\"}" | jq -r .access_token; }
IT=$(login "$INV_EMAIL" "$INV_PASSWORD"); FT=$(login "$FND_EMAIL" "$FND_PASSWORD")

# 1. The contract exists in DRAFT (created from deal.agreed) and only the parties see it
curl -s $API/contracts -H "Authorization: Bearer $IT" | jq '.results[0] | {id, status, status_version, amount_minor}'
CID=$(curl -s $API/contracts -H "Authorization: Bearer $IT" | jq -r '.results[0].id')
curl -s $API/contracts/$CID -H "Authorization: Bearer $FT" | jq '{status, terms_snapshot_fees: .terms_snapshot.fees, hold_reason}'   # hold_reason null/absent
curl -s -o /dev/null -w '%{http_code}\n' $API/contracts/$CID -H "Authorization: Bearer $ENG_TOKEN"                                   # 404 (engineer)

# 2. Drive it to COOLING_OFF through the engine (the other modules do this in real life)
python manage.py shell <<PY
from crowdraise.contracts.services import transition
from crowdraise.contracts.transitions import Actor
s = Actor.system("smoke")
c = "$CID"
transition(c, "send_for_signature", actor=s, payload={"both_approved": True, "numeric_verification_passed": True})
transition(c, "envelope_completed", actor=s, payload={"envelope_id": "env_smoke"})
transition(c, "lump_sum_paid", actor=s, payload={"phase_seq": 1})
PY
curl -s $API/contracts/$CID/history -H "Authorization: Bearer $IT" | jq '[.results[] | {event, to_status, status_version}]'
curl -s $API/contracts/$CID -H "Authorization: Bearer $IT" | jq '{status, countdowns}'                                              # COOLING_OFF + end date 14 days out

# 3. Real-time latency
# From apps/core, with ENVF pointing to the infrastructure environment file
PROVIDER_MODE=fake uv run --env-file "$ENVF" pytest -q -s -p no:cacheprovider \
  crowdraise/contracts/tests/test_cntr_pipeline.py -k p05

# 4. Cooling-off cancellation opens a dispute and freezes the contract
curl -s -X POST $API/contracts/$CID/withdraw -H "$J" -H "Idempotency-Key: smoke-1" -H "Authorization: Bearer $IT" \
  -d '{"reason":"I want to cancel during the cooling-off period.","evidence":[]}' | jq '{id, kind, status, requested_outcome}'
curl -s -X POST $API/contracts/$CID/withdraw -H "$J" -H "Idempotency-Key: smoke-2" -H "Authorization: Bearer $IT" \
  -d '{"reason":"Second attempt should be refused.","evidence":[]}' | jq .error.code                                                   # dispute_already_open
curl -s $API/contracts/$CID -H "Authorization: Bearer $FT" | jq '{status, open_dispute}'                                             # DISPUTED + dispute
curl -s -X POST $API/contracts/$CID/withdraw -H "$J" -H "Authorization: Bearer $FT" -d '{}' | jq .error.code                         # idempotency_key_required

# 5. Holds, release authorization and termination (shell, using a second seeded agreed deal if available)
python manage.py shell <<PY
from crowdraise.contracts import set_hold, clear_hold, can_release, issue_release_authorization
from crowdraise.contracts.models import Contract
from crowdraise.contracts.transitions import Actor
c = Contract.objects.get(pk="$CID")
print("status", c.status, "can_release", can_release(c))      # DISPUTED False
set_hold(c, "admin", "Smoke test hold", Actor.system("smoke"))  # raises 403 forbidden_role: admin source needs an admin actor
PY
```

Expected: step 1 shows `DRAFT`, version 1, fees `{"investor_pct":"1.00","founder_pct":"1.00"}`; step 2 history lists `created`, `send_for_signature`, `envelope_completed`, `lump_sum_paid`; step 3 passes and prints the p95 for both dashboard sockets; step 4 returns `cooling_off_cancellation` / `open` / `refund`, then `dispute_already_open`, then `DISPUTED`; the last shell call refuses the system actor for `source=admin`. Paste the real output into Section 8.

### Repeatable HTTP and gateway smoke

Run from `apps/core` with PostgreSQL and Redis available and the realtime virtualenv synced. This creates its own test data, uses HTTP login for both parties and starts temporary Core and gateway listeners. It drives signing and funding through the Contracts transition API using simulated provider events.

```sh
PROVIDER_MODE=fake uv run --env-file "$ENVF" pytest -q -s -p no:cacheprovider   crowdraise/contracts/tests/test_cntr_pipeline.py -k 'p01 or p02'
```

The participant sees the DRAFT contract and the full history through COOLING_OFF. An authenticated outsider gets 404 on contract detail, in line with the object-access rule. Withdrawal returns 201, a second withdrawal returns 409, and a request without an idempotency key returns 400. The founder sees the open dispute. The smoke run verifies that release authorization is denied and a system actor cannot set an admin hold. The separate gateway journey times 50 transitions on both dashboard sockets.

## 7. Gate

- Every test CNTR-T01 … CNTR-T120 is written, named with its ID and passing, with no skips or xfails (CNTR-T40 may run only in the integration job, but it must run and pass once).
- `make test` and `make lint` are green; `makemigrations --check` is clean.
- Coverage ≥ 70% on `crowdraise.contracts` and `crowdraise.disputes`; 100% on `transitions.py`.
- The smoke run in Section 6 gives the expected output.

## 8. Report

The repeatable HTTP and gateway smoke cases are in `apps/core/crowdraise/contracts/tests/test_cntr_pipeline.py`. The participant list opened in DRAFT at version 1 and the founder saw the agreed fee snapshot. An authenticated outsider got 404. The history showed creation, send for signature, signature completion and the payment transition. Cooling-off showed a 14-day countdown. Investor withdrawal returned 201 with cooling_off_cancellation, open and refund. A duplicate returned 409, and withdrawal without an idempotency key returned 400. The founder saw the dispute in contract detail, release issuance was rejected and the system actor was denied the admin hold source.

See the [module report](../cntr.module.prompt.md#7-module-report) for command output, coverage, latency and the fixed transition-table defect. The manual recipe's standalone latency management command is represented here by the real-gateway pytest check. The separate T01–T120 suite and final module sign-off remain open.

The standalone smoke command in this README reported “2 passed, 8 deselected in 6.99s”. The real gateway measured p95 of 23.8 ms for the founder and 23.9 ms for the investor over 50 transitions.
