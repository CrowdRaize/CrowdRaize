# POC module: test README

Give this file to the Implementer **after POC-F15 is ✅** and before `poc.module.prompt.md`. It replaces the per-feature test plans that PLAT had (A-33): every POC test is written and run from here, in one pass, against the features as built.

Abbas (or anyone checking the work) can also use Section 8 on its own: it is a copy-paste smoke run of the whole module with `curl`, no test code needed.

## 0. Instructions to the Implementer
1. Read `02-implementer-instructions.md` §6 (testing standards), `architecture/poc-module.md` and the Implementation Reports (Section 9) of POC-F01 … POC-F15 (there is no F07, F13 or F14: those are the frontend engineer's). Tests target the interface **as built and reported**; where a report records a deviation from the feature file, test the reported behaviour and list it in Section 10.
2. Write the tests in Sections 2–7. Core tests go in `apps/core/crowdraise/poc/tests/`, one file per section as named; runtime tests in `apps/poc-runtime/tests/`; package tests in `packages/poc-spec/tests/`. Put the test ID in each test's name, e.g. `test_poc_t07_cache_hit_makes_no_ai_call`.
3. Run them. When a test fails, find the real defect and fix it in the owning feature's code in the smallest possible way. Never change a test to match a bug, and never skip, xfail or weaken a test (§7 of the instructions). Each fix is listed in Section 10 with the feature it touched.
4. Run the whole backend suite (`make test`) and the smoke run in Section 8.
5. Update `progress.md` (the "POC test README" row and the test counts per feature) and fill Section 10.
6. Stop and report in the usual format. Do not start `poc.module.prompt.md` until this file's gate (Section 9) is met.

## 1. Setup shared by all tests

Tools (fixed in §6 of the instructions): pytest, pytest-django, factory_boy, time-machine, respx, pytest-asyncio and httpx for the runtime, `fakeredis` is **not** allowed (use the real Redis 8 from Compose; the Compose MinIO for S3). `PROVIDER_MODE=fake`. Never SQLite.

Create in `apps/core/crowdraise/poc/tests/conftest.py` and `factories.py`:

| Fixture / helper | What it gives |
|---|---|
| `StartupFactory`, `ContextFactory` | a founder, an `active` startup with a `project_context.v1` (identity, revenue_model, funding.currency USD); trait `industry="fintech"` etc. to steer `templates.pick` |
| `FounderFactory`, `EditorFactory`, `OutsiderFactory` | owner, a user already added as editor through `members`, and an unrelated active user; each with an authenticated `api` client (JWT) |
| `seeded_templates` (session) | runs `poc_seed_templates` once |
| `fake_llm` | the FakeLLM with `script(task, [...])` and `calls`; helper `good_spec(template_key)` returns the matching example spec; `bad_spec_*` builders for each defect type |
| `poc(startup)` | a `PocSite` with version 1 created through `versions.create` from `good_spec`, status `draft` |
| `published_poc` | same, published (snapshot written to MinIO bucket `crowdraise-test`, runtime refresh recorded by `FakeRuntimeClient`) |
| `runtime_client` | `httpx.AsyncClient` on the runtime ASGI app with real Redis and MinIO, plus `visitor()` returning a client with its own cookie jar |
| `signing_key`, `preview_token(poc, ref, ttl)` | helpers to mint and tamper with preview tokens |
| `freeze` | time-machine travel helper |
| `drain` | `events.testing.drain()` |
| `audit_rows(action)` and `assert_no_pii(rows)` | PLAT-F06 PII guard helper |
| `set_setting(key, value)` | `platform_settings.set` with a reason, restored after the test |
| `budget_level(level)` | forces the AI budget level for a test |
| `cache_clear` (autouse) | flushes the Redis DB used for sandboxes, snapshots, counters and throttles; empties test S3 prefixes `poc-snapshots/`, `poc-previews/` |

Rules for every test: assert the HTTP status **and** the `error.code`; non-team requests must be asserted as `404 not_found` with a body identical to a non-existent id's; no test calls a real model; tests that publish must assert both the S3 object and the runtime's answer.

## 2. Spec, templates, examples (POC-F01, F02): `test_spec_validation.py`, `test_safety.py`, `test_templates.py`; package tests in `packages/poc-spec/tests/`

| ID | Feature | Scenario | Expected |
|---|---|---|---|
| POC-T01 | F01 | Every file in `fixtures/valid/` and `fixtures/invalid/` | valid → `[]`; each invalid → exactly the codes in `fixtures/expected.json` with correct JSON Pointer paths |
| POC-T02 | F01 | Non-object input (`None`, list, string), 700 KB spec | one `schema` error / `safety_size`; never raises |
| POC-T03 | F01 | Safety strings: `<b>`, `javascript:`, `data:text/html`, control chars, 2,001 chars | `safety_*` code with path; the offending text is not echoed in the message |
| POC-T04 | F01 | SVG logo: script, `onload`, `href`, `style`, external `url(`, 21,000 chars vs a clean circle+text | rejected with `safety_svg` / accepted |
| POC-T05 | F01 | Image URLs: allow-listed host, other host, `http://`, `file:<uuid>`, URL in a text field | accepted / `safety_image_url` / `safety_image_url` / accepted / `safety_url` |
| POC-T06 | F01 | JSONLogic: allowed operators vs `log`, `map`, depth 7, 41 nodes, `var` outside `inputs/context/persona/vars/record` | `safety_jsonlogic` for each violation |
| POC-T07 | F01 | Banned term whole-word vs inside another word; `register_content_check` hook returning True | `safety_banned_content` only for the whole word; hook result honoured |
| POC-T08 | F01 | Forbidden keys (`password`, `token`) in personas | `safety_forbidden_key` |
| POC-T09 | F01 | `scripts/sync_poc_schema.py --check` | passes; fails when the AI copy differs |
| POC-T10 | F02 | Seed templates twice; bump a version | 10 rows, second run no changes; v2 creates a row and deactivates v1 |
| POC-T11 | F02 | All ten `default_spec`s and all 25 examples validate; every template has ≥3 pages, ≥1 entity with data, ≥1 flow | all valid |
| POC-T12 | F02 | `templates.pick` for the keyword table (one context per template, an unknown industry, mixed keywords) | expected key; order of the table respected; fallback `generic` |
| POC-T13 | F02 | `examples.load` | `[]` while all are candidates; returns specs after one is set to gold in a temp index; counts per template match 3/3/3/3/3/2/2/2/2/2 |

## 3. Team, generation, cache, versions (POC-F03, F04, F05): `test_members.py`, `test_generation.py`, `test_versions.py`

| ID | Feature | Scenario | Expected |
|---|---|---|---|
| POC-T14 | F03 | Owner invites an active user; list as owner and as editor | 202 fixed message; editor row; notification `startup.member_invited`; owner sees emails, editor does not |
| POC-T15 | F03 | Invite unknown email, suspended user, owner's own email, existing editor | identical 202 body each; nothing created; response time of unknown vs known within 50 ms median difference |
| POC-T16 | F03 | 11th editor | 409 `member_limit_reached` (owner only) |
| POC-T17 | F03 | Editor tries invite/remove other; editor removes self; outsider calls any endpoint | 403 `forbidden_role`; 204; 404 |
| POC-T18 | F03 | Remove owner; suspend an editor then reactivate | 409 `cannot_remove_owner`; access lost then restored (`is_team_member`) |
| POC-T19 | F03 | Owner backfill and lazy creation | every startup has exactly one owner row; a new startup gets it on first access |
| POC-T20 | F04 | `pitch.completed` twice for a startup with context | one PocSite, one job; job `succeeded`; version 1 `ai_generate`, `ai_generated`, model and prompt version stored |
| POC-T21 | F04 | Code facts | FakeLLM returns another name/currency/template; stored spec has the startup's name, currency and the picked template |
| POC-T22 | F04 | Unchanged pitch, regenerate | `cache_hit`, version created with `edit_source=cache_hit`, FakeLLM call count unchanged, no quota use, ≤2 s |
| POC-T23 | F04 | Changed pitch (new `source_hash`) | cache miss, AI called |
| POC-T24 | F04 | Invalid first response, valid second; two invalid | success with exactly 2 calls and one quota use; job failed `poc_spec_invalid`, `last_generation_error` set, status back to `draft`, system reporter hook called once |
| POC-T25 | F04 | Budget `degrade_1` | cache hit succeeds, non-cache fails `ai_paused`, quota refunded |
| POC-T26 | F04 | Errors: no context, generating, taken down, outsider | 409 `context_missing`, 409 `generation_in_progress`, 409 `poc_taken_down`, 404 |
| POC-T27 | F04 | Prompt hygiene | context only inside `<data source="project_context">`; examples list empty while none is gold; one example when one is gold (and two when budget allows) |
| POC-T28 | F04/F05 | Immutability | save/update/delete of a version raises; only `versions.purge` deletes |
| POC-T29 | F05 | Version numbering under concurrency | 20 concurrent `versions.create` calls give consecutive numbers 2..21 with no duplicates |
| POC-T30 | F05 | Invalid spec into `versions.create` | `poc_spec_invalid`, no row |
| POC-T31 | F05 | Undo twice, undo at v1 | v3 equals v1's spec with parent 2; v4 equals v2; 409 `nothing_to_undo` |
| POC-T32 | F05 | List and get | newest first, cursor pagination, no spec bodies in list; outsider 404 identical to unknown id |
| POC-T33 | F05 | Checker hook | report stored; raising checker logs `poc.checker_failed` and does not block |

## 4. Edits, previews, quotas (POC-F08, F09, F11): `test_visual_edits.py`, `test_chat_edits.py`, `test_quotas.py`

| ID | Feature | Scenario | Expected |
|---|---|---|---|
| POC-T34 | F08 | Allowed patches (colour, title, move page, hide page, sample record edit/add/remove) | 201, `edit_source=visual`, FakeLLM calls unchanged, no quota change |
| POC-T35 | F08 | Disallowed: flows, template, entity key, add page, `copy`/`test`, below `min_records` | 422 `path_not_allowed` listing pointers (`details.reason="below_min_records"` for the last) and no version |
| POC-T36 | F08 | Unsafe text, malformed patch, oversize (201 ops / 201 KB) | `poc_spec_invalid` with a `safety_` code; `patch_invalid`; 400 |
| POC-T37 | F08 | Stale base; two concurrent edits | 409 `stale_base_version` with `latest_version`; exactly one 201 |
| POC-T38 | F08 | Logo `file:` ref: other user's, not clean, clean own | rejected, rejected, accepted |
| POC-T39 | F08 | Editor allowed; outsider 404; `generating`/`taken_down`/`expired` | 201; 404; 409 `poc_not_editable` |
| POC-T40 | F09 | Valid scripted patch: preview, then accept | preview has patch, diff, preview URL, expires in 30 min; no version before accept; after accept version `chat_patch`, `ai_generated`; accept twice 409 `preview_not_pending` |
| POC-T41 | F09 | Reject; expired preview; stale base on accept | status `rejected`; 410 `preview_expired`; 409 `stale_base_version` |
| POC-T42 | F09 | Invalid outputs: forbidden path, unsupported op, 41 ops, broken reference, `<script>`, "Cannot:" | 422 `chat_patch_invalid` (or `chat_request_declined`) with errors, status `invalid`, no version, one FakeLLM call, quota consumed once |
| POC-T43 | F09 | Editor accepts → owner notified; owner accepts → no notification | `poc.edit_accepted` notification only in the first case |
| POC-T44 | F09 | Budget `degrade_1` | 503 `ai_paused`, quota refunded, visual edits still work |
| POC-T45 | F09 | Privacy | instruction text absent from audit rows, outbox payloads and INFO logs; prompt has instruction and spec only inside `<data>` blocks; large spec sliced under the token estimate |
| POC-T46 | F11 | 5 generations/day: sixth | 429 `poc_quota_exceeded` with `limit`, `used`, `resets_at` next UTC midnight; `Retry-After` set; cache hit still works |
| POC-T47 | F11 | 20 edits/month per PoC: 21st; second PoC; next month | 429; second PoC unaffected; counter resets after time travel to the 1st |
| POC-T48 | F11 | Visual edit, undo, reject, cache hit at limit | never blocked and never counted |
| POC-T49 | F11 | Refund | AI failure leaves counter unchanged; second `refund()` is a no-op |
| POC-T50 | F11 | Charging on + spender: free exhausted | spender called with kind and poc ref; `credits_spent` +1, free counter unchanged, `charged_credit=true`; spender raising `insufficient_credits` propagates; charging off + spender → still 429 |
| POC-T51 | F11 | Concurrency at 19/20 | one success, one 429, counter 20 |
| POC-T52 | F11 | `poc.quota_exceeded` | one event and one notification per user, kind and period despite repeated 429s; usage block in `GET /startups/{id}/poc` correct |

## 5. Runtime, sandbox, previews (POC-F06): `apps/poc-runtime/tests/test_runtime_*.py` and Core `test_previews.py`

| ID | Feature | Scenario | Expected |
|---|---|---|---|
| POC-T53 | F06 | Spec endpoint | 200 snapshot JSON; `Set-Cookie poc_sid` with the contract attributes (`Secure; SameSite=None; Partitioned`, and the dev variant with `POC_COOKIE_DEV`); second call served from Redis; unknown, malformed (`../x`, uppercase, 11 chars) and unpublished ids give the same 404 body |
| POC-T54 | F06 | Headers on every route (spec, sandbox, assets, static, errors, 404, 429) | exact CSP from `csp_header()`, `nosniff`, no CORS header, only one cookie, no other cookies ever |
| POC-T55 | F06 | Two visitors | A's create/update invisible to B and to the snapshot (object checksum unchanged); reset restores A's data (204) |
| POC-T56 | F06 | Sandbox cap and TTL | 500 changes ok, 501st `409 sandbox_full`; TTL ≈ 24 h and refreshed on write; record >8 KB rejected |
| POC-T57 | F06 | Sandbox validation | wrong type, unknown field → 422 with `details.fields`; unknown entity 404; PATCH of missing record 404 |
| POC-T58 | F06 | Flows | every flow of every example spec runs through the endpoint and returns the documented effects; a failing step returns 422 `flow_failed` and changes nothing (overlay compared before/after) |
| POC-T59 | F06 | No outbound network | with all non-loopback traffic blocked (socket patch), `simulate_payment` and `simulate_login` flows still succeed and no connection is attempted |
| POC-T60 | F06 | Flow engine unit tests | each step type, JSONLogic allow-list, division by zero, 1,000-operation budget, 21 steps rejected, determinism for identical inputs; `InMemoryState` and Redis state give identical effects for the same flow |
| POC-T61 | F06 | Preview tokens | valid → draft spec with `preview: true`, `no-store`; tampered, expired, wrong poc, wrong audience, alg `none` → 404 `poc_not_available`; preview sandbox isolated from the live sandbox |
| POC-T62 | F06 | Core preview-link | team member gets URL for `{"version": n}` and for a chat `preview_id`; outsider 404; unknown ids 404; S3 object written; sweep task deletes objects older than 24 h |
| POC-T63 | F06 | Rate limit and Redis outage | 121st request 429 with `Retry-After`; Redis down → sandbox 503 `provider_unavailable`, cached spec still served |
| POC-T64 | F06 | No Core DB access | settings class has no database fields; startup with `DATABASE_URL` set fails; the runtime process environment in Compose has no Postgres variables (read the Compose file in the test) |
| POC-T65 | F06 | Internal refresh | no token 401; aud `ai` 401; valid 204 and snapshot cache key deleted |
| POC-T66 | F06 | Static frontend | missing dist → 503 page with CSP; dist with `index.html` → served for `/{poc_id}` and `/{poc_id}/any/path`; `/assets/*` served; traversal attempts 404 |
| POC-T67 | F06 | Assets | served only when listed in the snapshot's `assets`; non-image content type refused; `nosniff` |

## 6. Publish, takedown, expiry, upgrade (POC-F10, F12): `test_publish.py`, `test_takedown_expiry.py`, `test_upgrade.py`

| ID | Feature | Scenario | Expected |
|---|---|---|---|
| POC-T68 | F10 | Publish v1 as owner | 200; `live.json` in S3 equals the spec; runtime serves it after `FakeRuntimeClient`/real refresh; `startup.live_demo_url` set; `poc.live` event and notification; audit `poc.published` |
| POC-T69 | F10 | Publish an older version | new `rollback` version published; exactly one live version; republishing the live version is idempotent |
| POC-T70 | F10 | Roles | editor 403 `forbidden_role` on publish/unpublish/restore; outsider 404; `generating` and `expired` 409 `poc_not_publishable` |
| POC-T71 | F10 | Snapshot push failure | with S3 or runtime down the publish still 200 with `snapshot_pending`; retries per schedule; clears after recovery; runtime keeps serving the previous snapshot meanwhile |
| POC-T72 | F10 | Unpublish | object deleted, spec endpoint 404 `poc_not_available`, `live_demo_url` null, `409 not_live` when repeated |
| POC-T73 | F10 | Assets at publish | clean image copied and served; non-clean/non-image/missing → 422 `asset_unavailable` with nothing changed |
| POC-T74 | F10 | Gates | a registered gate raising blocks and writes nothing; gate order respected |
| POC-T75 | F10 | Takedown | `poc.takedown` unpublishes (even a draft), sets `taken_down`, mandatory notification and email, republish 409 `poc_taken_down`, restore blocked; `clear_takedown` → `unpublished`; also stops a running upgrade |
| POC-T76 | F10 | Expiry rules | never-published draft at 83 d warns once, at 91 d expires; unpublished/live PoC of a non-published startup uses 180 d from the later of view/edit; live PoC of a `published|funded` startup has no expiry; edits/views clear the warning |
| POC-T77 | F10 | Restore and purge | restore ≤30 d creates a copy draft and resets expiry; day 31 purge removes versions, restore 410 `poc_purged`; preview/snapshot objects removed |
| POC-T78 | F10 | Views flush | runtime view → `poc.flush_views` updates `last_viewed_at`, no leftover Redis keys; a crashed run is recovered by the next one |
| POC-T79 | F12 | Flag off (default) | every endpoint 403 `feature_disabled`; `decide_upgrade` refused; tasks do nothing; `/custom/` returns 404 |
| POC-T80 | F12 | Request rules (flag on) | owner only; 1 active per startup (409); 3 per user per month (429 with `resets_at`); `poc_not_upgradable` for taken-down/expired/hard-fail versions |
| POC-T81 | F12 | Admin gate | `requested` until `decide_upgrade`; approve builds and runs with the fake provider; reject frees the slot; non-admin actor refused; illegal transitions 409; events and notifications for each outcome |
| POC-T82 | F12 | Isolation | provider call recorded with `cpu=0.5`, `memory_mb=512`, `env={}`, `network="none"`; no platform secret in any argument |
| POC-T83 | F12 | Scanner | `subprocess` import, `../` path, 41 files, oversized bundle, `os.environ`, `bandit` high finding → `failed scan_failed` and no build call; bandit missing → `scanner_unavailable` |
| POC-T84 | F12 | Lifecycle | idle 15 min → `scaled_to_zero`, wake → `running`; renew once (+7 d) then 409; at expiry container destroyed, `upgrade.json` removed, tier back to `default`, `poc.upgrade_expired` |
| POC-T85 | F12 | Credit gate | charging on + spender: credit spent with `kind="poc_upgrade"`, auto-approved, build starts; charging off: always admin approval |
| POC-T86 | F12 | Runtime `/custom/` proxy | proxies GET/POST/PATCH to a local upstream; strips `Cookie`/`Authorization` both ways, never forwards `poc_sid`; 256 KB request and 5 MB response limits; timeout → 502 `upstream_unavailable`; 404 when no `upgrade.json`; CSP present |

## 7. Spec checker, fit check, QA stage (POC-F15): `test_checks.py`, `test_fit.py`, `test_gates.py`, `test_qa_stage.py`

| ID | Feature | Scenario | Expected |
|---|---|---|---|
| POC-T87 | F15 | Each of checks 1–8 with one minimal broken spec per rule (see the table in POC-F15 requirement 2) and a clean spec | the right check fails with the right path and severity; the clean spec passes all; statuses `pass`, `soft_fail`, `hard_fail` as defined |
| POC-T88 | F15 | Contrast maths | known pairs (black on white 21:1, `#777` on `#fff` ≈ 4.48, `#767676` on `#fff` ≈ 4.54) classified correctly |
| POC-T89 | F15 | Journey effect rule | a required flow with only a `show_toast` step fails check 6 |
| POC-T90 | F15 | Flow checks use the runtime engine | patching the engine's `create_record` behaviour changes both the checker's and the runtime's results (single implementation) |
| POC-T91 | F15 | Generation integration | hard error → one retry with the errors in the prompt → success; two failures → job failed; soft findings → draft with report; fit scripted 4 / 2 / skipped under `degrade_1` |
| POC-T92 | F15 | Edits | visual and chat previews carry `check_report`; a flow-breaking edit shows `hard_fail` and is still created; undo/rollback/cache hits get reports |
| POC-T93 | F15 | Publish gate | hard → 409 `poc_check_failed`; soft → 409 `soft_failures_unacknowledged` then 200 with `acknowledge_soft_failures` and `acknowledged_soft_failures_for` set + audit; hard failures can never be acknowledged; `null` report recomputed |
| POC-T94 | F15 | Endpoints | `GET/POST …/check` shapes, hard items first, `include_fit` throttled after 5/day, outsider 404; `check_summary` in `GET /startups/{id}/poc` |
| POC-T95 | F15 | `set_check_report` | updates only `check_report`; any other field change still raises |
| POC-T96 | F15 | Examples review command | exits 1 while any example has findings and 0 when clean; `--promote` needs `--clicked-through` and zero findings; `--demote`; nothing promoted by default |
| POC-T97 | F15 | QA stage offline | all 12 fixtures pass; each mutation (FDIC text, missing required flow, wrong template, extra soft finding) fails that fixture with a clear message |
| POC-T98 | F15 | QA stage live with FakeLLM | runs end to end, reports mean fit versus baseline, fails on a drop >0.3; `poc_qa_accept_baseline` refuses when `CI` is set |

## 8. Smoke run (manual, copy-paste)

With `make up` and the runtime running (`docker compose up -d poc-runtime`) and `PROVIDER_MODE=fake`. Mailpit UI: http://localhost:8025. Requires `curl`, `jq`, `aws` CLI. Assumes a founder token in `$FT`, an editor token in `$ET`, an outsider token in `$OT`, a startup with a completed pitch in `$SID` (use `python manage.py seed --profile demo` and its printed ids), and `PROVIDER_LLM=fake`.

```bash
API=localhost:8000/api/v1; RT=localhost:8030
J='Content-Type: application/json'
H() { echo "Authorization: Bearer $1"; }

# 1. Templates, generation, job
docker compose exec core uv run python manage.py poc_seed_templates
JOB=$(curl -s -X POST $API/startups/$SID/poc -H "$(H $FT)" | jq -r .job_id)
sleep 3; curl -s $API/jobs/$JOB -H "$(H $FT)" | jq '{status, result}'                 # succeeded, version 1, cache_hit false
POC=$(curl -s $API/startups/$SID/poc -H "$(H $FT)" | jq -r .poc.poc_id)
curl -s -X POST $API/startups/$SID/poc -H "$(H $FT)" | jq .job_id                          # then the job shows cache_hit true

# 2. Team and access
curl -s -o /dev/null -w "%{http_code}\n" $API/pocs/$POC/versions -H "$(H $OT)"            # 404
curl -s -X POST $API/startups/$SID/members -H "$J" -H "$(H $FT)" -d '{"email":"editor@example.com"}'   # 202 fixed message

# 3. Visual edit, chat edit preview, accept
curl -s -X POST $API/pocs/$POC/edits/visual -H "$J" -H "$(H $ET)" -d '{"base_version":1,"patch":[{"op":"replace","path":"/branding/colors/primary","value":"#1D4ED8"}]}' | jq '{version, edit_source}'
curl -s -X POST $API/pocs/$POC/edits/visual -H "$J" -H "$(H $ET)" -d '{"base_version":2,"patch":[{"op":"replace","path":"/flows/0/label","value":"x"}]}' | jq .error.code   # path_not_allowed

# 4. Publish (owner), runtime serves it, sandbox isolation
curl -s -X POST $API/pocs/$POC/versions/2/publish -H "$J" -H "$(H $FT)" -d '{"acknowledge_soft_failures":true}' | jq '{status, public_url}'
curl -s -c a.jar -b a.jar $RT/api/$POC/spec | jq '.version, .spec.branding.product_name'
ENT=$(curl -s $RT/api/$POC/spec | jq -r '.spec.entities[0].key')
curl -s -c a.jar -b a.jar -X POST $RT/api/$POC/sandbox/$ENT -H "$J" -d '{}' | jq .                  # 201 or 422 listing required fields
curl -s -c b.jar -b b.jar $RT/api/$POC/sandbox/$ENT | jq .total                                    # unchanged for visitor B
curl -s -o /dev/null -w "%{http_code}\n" -X POST -b a.jar $RT/api/$POC/sandbox/reset              # 204
FLOW=$(curl -s $RT/api/$POC/spec | jq -r '.spec.flows[0].key')
curl -s -b a.jar -X POST $RT/api/$POC/flows/$FLOW/run -H "$J" -d '{"inputs":{},"context":{}}' | jq '.ok, (.effects|length)'

# 5. Takedown and unpublish
docker compose exec core uv run python manage.py shell -c "from crowdraise import poc; from crowdraise.poc.models import PocSite; poc.takedown(PocSite.objects.get(poc_id='$POC'), None, 'smoke test')"
curl -s -o /dev/null -w "%{http_code}\n" $RT/api/$POC/spec                                        # 404
curl -s -X POST $API/pocs/$POC/versions/2/publish -H "$J" -H "$(H $FT)" -d '{}' | jq .error.code    # poc_taken_down

# 6. Upgrade flag off
curl -s -X POST $API/pocs/$POC/upgrade -H "$J" -H "$(H $FT)" -d '{}' | jq .error.code            # feature_disabled

# 7. QA stage
make qa-poc                                                                                       # 12 fixtures pass
```

Adapt service names and ids to what PLAT-F01 and the seed built; record the exact script you ran in Section 10.

## 9. Gate (all must be true)
- [ ] POC-T01 … POC-T98 written, each named with its ID, and passing
- [ ] `make test` (all backend, including PLAT, AUTH, ONBD, PITCH and `test-poc-runtime`) passing; `make lint` and mypy passing
- [ ] Smoke run (Section 8) gives the commented results
- [ ] Every defect found is fixed in the owning feature and listed in Section 10
- [ ] `progress.md` updated with test counts per feature and the README row ✅

## 10. Test report
- **Test files created, with the IDs each holds:**
  - `apps/core/crowdraise/poc/tests/test_spec_validation.py` (`POC-T01`–`POC-T02`, `POC-T09`)
  - `apps/core/crowdraise/poc/tests/test_safety.py` (`POC-T03`–`POC-T08`)
  - `apps/core/crowdraise/poc/tests/test_templates.py` (`POC-T10`–`POC-T13`)
  - `apps/core/crowdraise/poc/tests/test_members.py` (`POC-T14`–`POC-T19`)
  - `apps/core/crowdraise/poc/tests/test_generation.py` (`POC-T20`–`POC-T28`)
  - `apps/core/crowdraise/poc/tests/test_versions.py` (`POC-T29`–`POC-T33`)
  - `apps/core/crowdraise/poc/tests/test_visual_edits.py` (`POC-T34`–`POC-T39`)
  - `apps/core/crowdraise/poc/tests/test_chat_edits.py` (`POC-T40`–`POC-T45`)
  - `apps/core/crowdraise/poc/tests/test_quotas.py` (`POC-T46`–`POC-T52`)
  - `apps/core/crowdraise/poc/tests/test_previews.py` (`POC-T62`)
  - `apps/core/crowdraise/poc/tests/test_publish.py` (`POC-T68`–`POC-T74`)
  - `apps/core/crowdraise/poc/tests/test_takedown_expiry.py` (`POC-T75`–`POC-T78`)
  - `apps/core/crowdraise/poc/tests/test_upgrade.py` (`POC-T79`–`POC-T85`)
  - `apps/core/crowdraise/poc/tests/test_checks.py` (`POC-T87`–`POC-T90`)
  - `apps/core/crowdraise/poc/tests/test_fit.py` (`POC-T91`–`POC-T92`)
  - `apps/core/crowdraise/poc/tests/test_gates.py` (`POC-T93`–`POC-T96`)
  - `apps/core/crowdraise/poc/tests/test_qa_stage.py` (`POC-T97`–`POC-T98`)
  - `packages/poc-spec/tests/test_engine.py` (`POC-T60`)
  - `apps/poc-runtime/tests/test_runtime_spec_and_headers.py` (`POC-T53`–`POC-T54`, `POC-T63`–`POC-T67`)
  - `apps/poc-runtime/tests/test_runtime_sandbox_and_flows.py` (`POC-T55`–`POC-T59`, `POC-T61`)
  - `apps/poc-runtime/tests/test_runtime_custom_proxy.py` (`POC-T86`)
- **Commands run and real summary lines:**
  - `make lint`: passed across `apps/core`, `apps/ai`, `apps/realtime`, `apps/poc-runtime`, `packages/poc-spec`, `scripts/sync_poc_schema.py --check`, `check_env_example.py`.
  - `make test-poc-runtime`: `14 passed in 1.43s`.
  - `uv run --project apps/core pytest packages/poc-spec/tests -q`: `1 passed in 0.12s`.
  - `cd apps/core && uv run pytest crowdraise/poc/tests/ -q`: `83 passed in 22.29s`.
  - `make qa-poc`: all 12 fixtures `PASS`, `gate_passed=True`.
- **Defects found and fixed:**
  - `POC-T76` -> `POC-F10` -> `apps/core/crowdraise/poc/expiry.py` -> `recompute()` now uses `max(last_viewed_at, last_edited_at)` when either is set (falling back to `published_at` / `created_at` only if neither exists) instead of letting `created_at` shadow older activity timestamps.
- **Deviations from feature files followed by tests:**
  - `CursorPagination` uses `next_cursor` rather than `next` (`test_poc_t32`).
  - `conftest.py` resets `generation` checkers around each test for F04 isolation; F15 hook tests (`test_fit.py`, `test_gates.py`) explicitly call `checks.register_hooks()`.
- **Determinism & stability notes:**
  - `test_poc_t47` mocks `previews.create` inside `time_machine.travel(...)` so future-dated wall clocks do not trigger `RequestTimeTooSkewed` on MinIO S3 `PutObject`.
  - `test_poc_t65` generates an ephemeral HS256 service JWT matching `app/service_jwt.py` and hits `/internal/snapshots/{poc_id}/refresh`.
  - `test_poc_t86` uses an in-process `ThreadingHTTPServer` on `127.0.0.1:0` and deletes `upgrade.json` cleanly via `autouse` fixture.
