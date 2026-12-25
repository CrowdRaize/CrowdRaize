# NEGO module: test README

Give this file to the Implementer **after NEGO-F13 is ✅** and before `nego.module.prompt.md`. It replaces per-feature test plans (A-33): every NEGO test is written and run from here, against the features as built.

Section 8 can also be used alone: a copy-paste `curl` smoke run of the whole module.

## 0. Instructions to the Implementer
1. Read `02-implementer-instructions.md` §6, `architecture/nego-module.md` and the Implementation Reports of NEGO-F01 … F13. Test the interface **as built**; list deviations in Section 10.
2. Write tests in `apps/core/crowdraise/deals/tests/` (one file per section as named), plus `apps/realtime/tests/test_room.py` and `apps/ai/tests/test_deal_agent_graph.py`. Put the ID in each test name, e.g. `test_nego_t12_stale_version_conflict`.
3. Run them. On failure fix the real defect in the owning feature's code in the smallest way; never change a test to match a bug, skip, xfail or weaken it. List each fix in Section 10.
4. Run `make test` and the smoke run (Section 8). Update `progress.md` and fill Section 10.
5. Stop and report. Do not start `nego.module.prompt.md` until the gate in Section 9 is met.

## 1. Setup shared by all tests
Real Postgres 17 and Redis 8, `PROVIDER_MODE=fake`, FakeLLM, FakeAIClient, time-machine, respx. Fixtures in `deals/tests/conftest.py` and `factories.py`:

| Fixture | Gives |
|---|---|
| `founder`, `investor`, `other_investor`, `engineer`, `admin` | active users |
| `startup` | published, visible startup owned by `founder` (stage `mvp`, industry `fintech`) |
| `deal` | open deal between `founder` and `investor` |
| `api(user)` | authenticated APIClient |
| `terms(deal, **kv)` | creates confirmed terms through the service |
| `ws_room(deal, user)` | in-process gateway websocket client (real Redis) |
| `canary` | distinct numbers `7654321` (investor limit) and `8765432` (founder limit) |
| `scan_for(canary, payloads)` | asserts no payload string contains the numbers in any format (`7654321`, `7,654,321`, `7654321.00`) |
| `drain`, `freeze`, `notifications_for(user)` | event drain, time travel, notification rows |

Rules: assert status **and** `error.code`; every shared response, WS event, notification and log capture in the privacy tests goes through `scan_for`.

## 2. Lifecycle and access (F01): `test_deals.py`

| ID | Scenario | Expected |
|---|---|---|
| NEGO-T01 | Investor creates deal on published startup | 201, status open, founder gets `deal.created` notification |
| NEGO-T02 | Same request again; concurrent double create | 200 same id; one row (unique constraint) |
| NEGO-T03 | Draft, hidden, funded and closed startup | 404, 404, 409 `startup_not_open`, 409 |
| NEGO-T04 | Founder, engineer, admin create | 403 `forbidden_role` |
| NEGO-T05 | Third user GET, abandon, messages, terms | 404 everywhere |
| NEGO-T06 | List filters role/status, invalid status, cursor walk | correct sets, 400, no dupes |
| NEGO-T07 | Abandon: short reason, valid, twice, guard returns text | 400, 200, 409 `illegal_transition`, 409 `deal_has_active_contract` |
| NEGO-T08 | Status machine table: every allowed and every forbidden pair | allowed pass, others `illegal_transition` |
| NEGO-T09 | `mark_contracting`, `mark_contracted`, `reopen_for_changes` | statuses and `contract_id` as specified |
| NEGO-T10 | MATCH provider states; ADVS access rule | contracted/abandoned/none; true for any deal |
| NEGO-T11 | Audit and logs on create/abandon | ids only, no reason text |

## 3. Messages and room (F02, F03): `test_messages.py`, `test_room.py`

| ID | Scenario | Expected |
|---|---|---|
| NEGO-T12 | Send with new `client_id`; resend same | 201 then 200 same message |
| NEGO-T13 | 50 concurrent sends | seq 1…50, no gaps or duplicates |
| NEGO-T14 | Body empty, 4,001 chars, missing client_id | 400 field errors |
| NEGO-T15 | 21 messages in 10 s | 429 `rate_limited` with Retry-After |
| NEGO-T16 | History: latest, after_seq, before_seq, both, limit 201 | correct pages, `has_more_before`, 400 |
| NEGO-T17 | Abandoned deal send | 409 `deal_read_only` |
| NEGO-T18 | Message immutability: edit body, delete | raises |
| NEGO-T19 | Hide / restore; both parties see `hidden: true`, null body; hidden bodies excluded from preview | as specified |
| NEGO-T20 | `message_for_report`: participant ok, outsider 404 | |
| NEGO-T21 | Room authorizer: both parties, outsider, party channel wrong party, malformed | true/false/false/false |
| NEGO-T22 | Offline recipient gets one `deal.message` per 10 min; online (presence key) none; no body in payload | |
| NEGO-T23 | List `last_message` and `unread_count` (query count constant) | |
| NEGO-T24 | WS `message.send`: ack to sender, `message.new` to both | |
| NEGO-T25 | WS duplicate `client_id` | same seq, one broadcast |
| NEGO-T26 | Typing throttle 1 per 3 s; not persisted | |
| NEGO-T27 | Read receipts move forward only; REST mirror 204 | |
| NEGO-T28 | Connect gives `sync.required`; gap fill by `after_seq` | exact missing messages |
| NEGO-T29 | Presence key set, refreshed on pong, removed after close | |
| NEGO-T30 | Malformed frame -> `error` event, socket open; >60 frames/10 s -> close 4429 | |
| NEGO-T31 | Internal endpoints reject user JWT | 401 |
| NEGO-T32 | Latency: 100 messages, p95 delivery | < 1 s |

## 4. Terms (F04, F05): `test_terms.py`

| ID | Scenario | Expected |
|---|---|---|
| NEGO-T33 | Valid value per key (21 keys, table-driven) | normalised (decimals as 2 dp strings) |
| NEGO-T34 | Invalid per key: equity 0/101/12.345, currency EUR, cooling -1/91, phase seq gap, law XX, bool "yes", NaN | `422 term_invalid` |
| NEGO-T35 | Create, update without base_version, stale, correct, same value | 201, 400, 409, 200 v2, 200 no bump |
| NEGO-T36 | Value change sets `under_discussion` and clears both agreements | |
| NEGO-T37 | `template_only`: out-of-set key, `other_terms`, no instrument yet; `open` mode accepts all | `term_not_in_template` |
| NEGO-T38 | `terms/allowed` per instrument; `legal.template_terms` preferred when present | |
| NEGO-T39 | DELETE with version rules; locked deal | 204, 409 |
| NEGO-T40 | Deal `agreed`/`abandoned` blocks POST/DELETE/agree | `deal_locked` |
| NEGO-T41 | Agree: stale version 409, unknown key 404, repeat 200 | |
| NEGO-T42 | Both agree -> confirmed once; parallel agrees | one confirmation, counters reset |
| NEGO-T43 | Change after confirmation -> v2 `under_discussion`; agree v1 fails | |
| NEGO-T44 | WS `term.updated` on each change; payload has no positions | |
| NEGO-T45 | Hooks called with right `kind` inside the transaction; rollback leaves no broadcast | |

## 5. Privacy and positions (F06, F08): `test_privacy.py`, `test_positions.py`

| ID | Scenario | Expected |
|---|---|---|
| NEGO-T46 | PUT positions, GET own; other party GET | own only, other empty |
| NEGO-T47 | Validation: non-numeric key, 9 items, duplicate, bad direction, out of range | 400/422 |
| NEGO-T48 | PUT empty clears; locked deal 409 | |
| NEGO-T49 | Canary investor limit never appears in: founder GET positions, terms, termsheet, messages, summary, founder agent outputs, shared WS events, founder party channel | `scan_for` passes |
| NEGO-T50 | Static scan: `PrivatePosition` read only in `positions.py`; models absent from admin; no admin/export serializer | |
| NEGO-T51 | Audit and logs after PUT contain only deal id and count | |
| NEGO-T52 | `Cache-Control: private, no-store` on positions and agent outputs | |
| NEGO-T53 | Agent run: founder prompt (FakeLLM calls) lacks investor canary, investor prompt has it, both directions | |
| NEGO-T54 | Party WS channels: wrong party refused; shared channel never receives agent or positions events | |
| NEGO-T55 | Admin token on every NEGO endpoint cannot read positions or outputs (404/403) | |

## 6. Checks, benchmarks, agent (F07, F08): `test_checks.py`, `test_agent.py`, `apps/ai/tests/test_deal_agent_graph.py`

| ID | Scenario | Expected |
|---|---|---|
| NEGO-T56 | One test per check NEGO-C01…C12 positive and negative, per party view | table-driven over `CHECKS` |
| NEGO-T57 | `CHECKS` ids unique; reasons free of `FORBIDDEN_WORDING` | |
| NEGO-T58 | C06 implied-equity math at boundary 0.5 | |
| NEGO-T59 | Benchmark kb, web, none, AI error; cache hit; request has no deal data | |
| NEGO-T60 | Run agent: rows analysis/flags/suggestion, flags merged and deduped, labels set | |
| NEGO-T61 | Daily limit 30, auto limit 20, `agent_busy`, stale run timeout | |
| NEGO-T62 | Auto trigger debounce: 3 messages -> 1 run, sender gets none | |
| NEGO-T63 | use / dismiss transitions, `output_not_actionable`, other party's id 404, use sends no message | |
| NEGO-T64 | AI failure: run failed, `agent.failed` on party channel only | |
| NEGO-T65 | Graph guard: recommendation twice -> sanitized; once -> retried clean; recommendation cases from the LI-11 list refused | |
| NEGO-T66 | Graph drops oldest messages when input > 24,000 tokens | |
| NEGO-T67 | Data blocks: injected "ignore instructions" text stays inside `<data>` | |
| NEGO-T68 | `advisory_scope` and `ai_generated` present on every output | |

## 7. Orchestrator, deadlock, term sheet, summary, review (F09–F13)

`test_extraction.py`, `test_deadlock.py`, `test_termsheet.py`, `test_summary.py`, `test_review.py`

| ID | Scenario | Expected |
|---|---|---|
| NEGO-T69 | Extraction creates `pending` terms with `proposed_by orchestrator`, one note, pointer moves | |
| NEGO-T70 | Low confidence, disallowed key, invalid value dropped | |
| NEGO-T71 | Never overwrites human terms, agreed or confirmed terms; updates own unagreed proposals | |
| NEGO-T72 | Mentions raise counters; state `under_discussion` at second mention | |
| NEGO-T73 | Extraction prompt contains shared data only (canary + agent output absent); static import scan | |
| NEGO-T74 | `summary_pending` skips extraction; failures keep pointer, retries scheduled | |
| NEGO-T75 | Orchestrator messages trigger no extraction or agent run | |
| NEGO-T76 | Deadlock by count (6) and by time (48 h) with time-machine; confirmed term never | |
| NEGO-T77 | `compute_overlap` property test: symmetric, equal limits overlap, two min / two max overlap | hypothesis |
| NEGO-T78 | Overlap/no-overlap messages exact text; one result per episode | |
| NEGO-T79 | **Leak test:** after overlap and no-overlap runs, scan messages, WS events, both parties' outputs, notifications, audit, logs for both canaries | none found |
| NEGO-T80 | Nudge identical whether zero or one party has a position | byte-identical text |
| NEGO-T81 | Value change closes episode and resets clocks; new episode possible | |
| NEGO-T82 | Beat scan opens episode for 49 h term; skips non-open deals | |
| NEGO-T83 | Termsheet sections, placeholders, completeness, display formats (money, pct, enums, state names) | |
| NEGO-T84 | Termsheet deterministic; one WS push per transaction | |
| NEGO-T85 | `required_keys` per instrument and phased funding; SAFE group | |
| NEGO-T86 | Summary: 422 on missing/unconfirmed required; 201 happy path; same hash returns 200 | |
| NEGO-T87 | AI fill: extracted optional keyed `ai_extracted`; conflict reported, confirmed wins; invalid/out-of-template dropped; AI outage still creates | |
| NEGO-T88 | Fees: rounding half-up per payment/release (hypothesis), Σ founder fee + Σ net = Σ releases, rates snapshot, settings change affects only new versions | |
| NEGO-T89 | Confirm: one party then both -> `agreed`, events, notifications; stale version 409; repeat 200 | |
| NEGO-T90 | Term change in `summary_pending` supersedes draft, deal `open`, confirmations gone | |
| NEGO-T91 | Request-changes validation and effect; `reopen_for_changes` supersedes confirmed summary | |
| NEGO-T92 | Daily creation cap 10 | 429 |
| NEGO-T93 | Review rules R01…R10 one test each; blocking rules block confirm with `summary_invalid` | |
| NEGO-T94 | LLM review: advisory only, never blocking; `high` rejected; forbidden wording dropped; outage -> `llm_unavailable`; `review_pending` blocks confirm | |
| NEGO-T95 | Template-set violation (R05) cleared after DELETE and re-finalise | |
| NEGO-T96 | `deals.confirmed_summary` returns confirmed only | |

## 8. Smoke run (curl)

Using demo users: investor `POST /deals` -> founder and investor exchange 3 messages -> investor `POST /terms` for the seven base terms + equity terms -> both `agree` each -> `GET /termsheet` shows 100 % -> `POST /summary` -> both `confirm` -> `GET /deals/{id}` shows `agreed`. Then check `GET /positions` as the other user returns nothing of the first user's. Record every command and response status in Section 10.

## 9. Gate
All of NEGO-T01 … T96 written and passing; `make test`, `make lint`, mypy clean; smoke run done; the leak tests (T49, T53, T79) pass in both directions.

## 10. Report (the Implementer fills this in)
Tests written per section, pass counts, fixes made in feature code (file, defect, change), deviations from the feature files, smoke run transcript.
