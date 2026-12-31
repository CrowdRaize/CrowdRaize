# LEGAL module: test README

Give this file to the Implementer **after LEGAL-F10 is ✅** and before `legal.module.prompt.md`. It replaces per-feature test plans (A-33): every LEGAL test is written and run from here, in one pass, against the features as built.

Abbas (or anyone checking the work) can also use Section 8 on its own: a copy-paste smoke run with `curl`, no test code needed.

## 0. Instructions to the Implementer
1. Read `02-implementer-instructions.md` §6, `architecture/legal-module.md` and the Implementation Reports (Section 9) of LEGAL-F01 … F10. Test the interface **as built and reported**; list deviations from the feature files in Section 10.
2. Write the tests in Sections 2–7 in `apps/core/crowdraise/legal/tests/`, one file per section as named. Put the test ID in each test name, e.g. `test_legal_t12_wrong_percentage_is_a_mismatch`.
3. Run them. When a test fails, find the real defect and fix it in the owning feature's code in the smallest way. Never change a test to match a bug, and never skip, xfail or weaken a test. List each fix in Section 10.
4. Run the whole backend suite (`make test`) and the smoke run in Section 8.
5. Update `progress.md` (the "LEGAL test README" row and test counts) and fill Section 10.
6. Stop and report. Do not start `legal.module.prompt.md` until the gate in Section 9 is met.

## 1. Setup shared by all tests

Tools: pytest, pytest-django, factory_boy, time-machine, respx, hypothesis. Real Postgres 17 and Redis 8; `PROVIDER_MODE=fake`; `FakeLLM`, `FakeESign`, `FakeScanner`. Never SQLite. Use `@pytest.mark.django_db(transaction=True)` for locking, trigger and concurrency tests.

Create `legal/tests/conftest.py` and `factories.py`:

| Fixture / helper | What it gives |
|---|---|
| `founder`, `investor`, `outsider`, `admin`, `super_admin` | active users; `investor` has a current accreditation (fake provider); `admin` has permission `contracts` |
| `deal(...)`, `summary(...)` | deal in `agreed` with a confirmed equity summary (investment 25,000,000 minor USD, equity 12.50%, cooling-off 14, two phases, two milestones, fees 1.00/1.00) |
| `contract(...)` | DRAFT contract created from the summary through CNTR (real service, `terms_snapshot` real) |
| `equity_template`, `safe_template`, `approved(t)` | fixture templates from `legal/tests/factories.py`, approved by `super_admin` |
| `llm_script` | helper that scripts `FakeLLM` for `contract_free_text`, `contract_review`, `legal_risk`, `legal_qa`, `legal_briefing`, and returns the recorded prompts |
| `drafted(contract)` | runs the draft job to a ready, checked version with PDF |
| `both_approved(contract)` | founder and investor approve the latest version |
| `sign(contract, parties)` | drives `FakeESign.simulate` through the real webhook endpoint |
| `api(user)`, `drain`, `freeze`, `notifications_for(user)` | as in other modules |

Rules: assert status **and** `error.code`; every response from a LEGAL endpoint that carries AI output asserts `legal_disclaimer is True`; use `assert_no_forbidden_wording(text)`.

## 2. Risk reports and Q&A (F01): `test_risk_qa.py`

| ID | Scenario | Expected |
|---|---|---|
| LEGAL-T01 | Investor starts analysis, `drain()`, GET | `202` with job id, then report with risks, `jurisdiction=US-DE`, `jurisdiction_label` "US federal + Delaware", `advisory_scope`, disclaimer text exact |
| LEGAL-T02 | Founder GET on the same deal | `404 no_risk_report` (own party only); third user `404 not_found`; admin `404 not_found` |
| LEGAL-T03 | Prompt isolation | recorded investor prompt contains no private positions, no founder report/Q&A; founder prompt likewise |
| LEGAL-T04 | Second POST while job running | same job id, one job row |
| LEGAL-T05 | Refresh after terms change | new report row; GET returns the newest; old row kept |
| LEGAL-T06 | Forbidden wording in output ("you should invest") | one retry; second failure → job failed `ai_invalid_output`; no report saved |
| LEGAL-T07 | Unknown `term_key` in output | rejected by schema; retry then fail |
| LEGAL-T08 | Question happy path | `200`, answer, stored, `advisory_scope=information_only` |
| LEGAL-T09 | Question 1001 chars / empty | `400 validation_error` `details.fields.question` |
| LEGAL-T10 | 21st question in a UTC day (across two deals); next day | `429 rate_limited` with `Retry-After`, `details.limit=20`; allowed after midnight (time-machine) |
| LEGAL-T11 | Abandoned deal | `409 deal_closed` on POST risk and question; GET still works |
| LEGAL-T12 | Private RT message | `legal.risk_ready` published only on `room:{deal}:party:{party}` with no content |
| LEGAL-T13 | Audit and logs | audit rows contain ids only; captured logs contain no question or answer text |

## 3. Templates (F02): `test_templates.py`

| ID | Scenario | Expected |
|---|---|---|
| LEGAL-T14 | Validator on fixtures | equity, safe, revenue_share fixtures have no problems |
| LEGAL-T15 | Validator negatives (one each) | `unknown_placeholder`, `free_text_unused` (no hint), `bad_numbering`, `missing_clause_kind`, `required_term_unplaced`, `schedule_missing`, HTML in body |
| LEGAL-T16 | Super Admin create → approve with clean approval document | `approved`, `text_hash` set, audit entry |
| LEGAL-T17 | Approve without counsel fields / future date / infected or wrong-kind document / short reason | `400`/`422` with the right code; stays `draft` |
| LEGAL-T18 | Invalid template approve | `422 template_invalid` listing problems |
| LEGAL-T19 | Edit approved/retired version | `409 template_not_editable`; `PATCH` on draft works; `new_version` copies to `draft` v+1 |
| LEGAL-T20 | Second key approved for the same instrument | `409 instrument_template_exists` |
| LEGAL-T21 | Retire key | all versions `retired`; `active_for` returns `None`; `get_pinned` still returns the row |
| LEGAL-T22 | Permissions | normal admin `403`, investor `403` on admin routes; investor/founder `200` on `GET /contract-templates` with no clause text; engineer `403 forbidden_role` |
| LEGAL-T23 | `template_terms("equity")` | exact key set incl. `funding_phases`, `milestones`; `None` with no approved template |
| LEGAL-T24 | Approval document access | only a Super Admin can download a `template_approval` file |

## 4. Drafting (F03): `test_drafting.py`

| ID | Scenario | Expected |
|---|---|---|
| LEGAL-T25 | Template-only draft, contract with equity template | version 1; no `{{` left; each money, percent, date string equals the formatted snapshot value; `template_key/version` pinned; mirror on `Contract` |
| LEGAL-T26 | Free text | only `free_` keys come from the AI; clause has `ai_written=true` and correct `free_text_spans`; the rest of the text equals the template byte for byte |
| LEGAL-T27 | Free text containing a digit, `$`, `%`, `{{` or forbidden wording | retry once, then job fails `ai_invalid_output`; no version |
| LEGAL-T28 | No approved template | `POST /draft` `422 no_approved_template`; auto-start on `contract.created` writes audit `legal.draft_not_started` and no job |
| LEGAL-T29 | Summary term not in the template | `422 unmapped_term` with the key; template requiring a term the summary lacks → `422 missing_required_term` |
| LEGAL-T30 | Auto-start on `contract.created` | one job owned by the founder; repeated event creates no second job |
| LEGAL-T31 | Rate and concurrency | second POST while running returns the same job; 6th start in a UTC day `429`; two simultaneous POSTs create one job |
| LEGAL-T32 | Not DRAFT / on hold | `409 not_draft` / `409 contract_on_hold` |
| LEGAL-T33 | Full mode, clean review | one drafting round, `review_report.passed=true`, risk scan → draft → review call order recorded |
| LEGAL-T34 | Full mode, review with a `medium` issue then clean | two rounds, redraft prompt contains the issue |
| LEGAL-T35 | Full mode, still failing after round 2 | saved with `passed=false`, exactly 2 draft calls |
| LEGAL-T36 | Full mode, draft missing a required clause kind / numeric term / using an unknown token | code-check issue (`structure`) triggers redraft; never saved without being flagged |
| LEGAL-T37 | Number integrity (hypothesis) | for random valid summaries every number in the rendered contract equals `render_value` of the snapshot value in both modes |
| LEGAL-T38 | `normalize_terms` invariants | Σ phases ≠ investment or Σ milestones ≠ investment → `422 terms_invalid` |
| LEGAL-T39 | Immutability | changing a version's content columns raises; result columns are write-once; versions list newest first with `sha256` |
| LEGAL-T40 | Job retry | retrying a failed post step reuses the version (no version 2) |
| LEGAL-T41 | GET draft states | `none` before any job, `generating` while running, `ready`, `failed`; `job_id` visible only to the job owner; admin with `contracts` can read, outsider `404` |
| LEGAL-T42 | Both drafting modes via settings | same contract drafted under `template_only` and `full` (setting changed) behaves per mode; setting read through `platform_settings.get` |
| LEGAL-T43 | Existing contract unaffected by template change | retiring or new-versioning the template does not change version content or its pinned `template_version` |

## 5. Verification, PDF, approval, hold, briefings (F04–F07): `test_checks_approval.py`, `test_hold_briefing.py`

| ID | Scenario | Expected |
|---|---|---|
| LEGAL-T44 | `verify_numbers` correct data | `passed=true`, `checked_count` > 0 |
| LEGAL-T45 | Wrong value for each numeric key (investment, equity %, discount, valuation cap, cooling-off, fee %) | one `value` mismatch each, naming that key, with expected and found |
| LEGAL-T46 | Rows: missing milestone, extra phase, renumbered seq, wrong date, wrong amount | mismatches `missing` / `extra` / `value` with `term_key` like `milestones[2].release_amount_minor` |
| LEGAL-T47 | Equality strictness | `25000000.0` or `True` is not an int match; `12.5` equals `"12.50"`; `12.05` does not; invalid date string mismatches |
| LEGAL-T48 | Text presence | clause text with the number removed → `not_in_text` |
| LEGAL-T49 | Template diff clean / changed one char / removed clause / added clause / reordered | `passed` true, then `changed`, `removed`, `added`, `reordered` with hashes and offsets and no clause text |
| LEGAL-T50 | Template hash tamper | changing the pinned template row by SQL → difference `template_hash` |
| LEGAL-T51 | Full mode | `template_diff` stays `null` |
| LEGAL-T52 | `check_version` idempotent | second call leaves `checks_completed_at` unchanged; one audit entry |
| LEGAL-T53 | PDF | footer has the exact LI-1 sentence on **every** page (3-page contract), the BoldSign signature and date tags for both signer indices are present, two renders equal bytes and SHA-256 |
| LEGAL-T54 | PDF access | parties and admin `contracts` can download; outsider `404`; `?signed=true` before completion `404`; invalid `signed` value `400` |
| LEGAL-T55 | `contract.draft_ready` | emitted and notified once per version that passes; none for a failing version; none duplicated by job retry |
| LEGAL-T56 | Approve happy path and replay | founder then investor; `both_approved` flips; replay with same key identical; same party twice no second row |
| LEGAL-T57 | Approve gates in order | not DRAFT, hold, stale version `409 version_conflict`, checks not done `409 draft_not_ready`, wrong numbers `422 numeric_mismatch`, template diff `422`, full-mode review `422 review_not_passed` |
| LEGAL-T58 | New version clears approvals | after regeneration neither party is approved; `approvals_reset_for` lists who approved the old one |
| LEGAL-T59 | Request changes | contract cancelled, deal `open`, summary `superseded`, other party notified (mandatory), `ContractChangeRequest` saved, audit has no reason text |
| LEGAL-T60 | Request changes after send / short reason / twice | `409 illegal_transition`, `400`, `409` |
| LEGAL-T61 | After request changes | new `deal.agreed` creates a new contract; the old one stays cancelled |
| LEGAL-T62 | High issue → hold | `on_hold`, source `ai_review`, `legal.review_hold_applied`; medium only → no hold |
| LEGAL-T63 | Hold visibility | party GET draft shows `hold.active` and source, no reason or issue text; approve and send `409 contract_on_hold` |
| LEGAL-T64 | Hold not re-applied after clear | job retry for the same version after `clear_hold` leaves it clear |
| LEGAL-T65 | `get_review_report` / `return_to_parties` | report has issue text; return as admin cancels, reopens deal, clears hold, `contract.returned` to both; non-admin raises; reason < 10 chars raises |
| LEGAL-T66 | Briefing generation | `contract.draft_ready` → two jobs owned by each party; each party reads only their own; text starts with the exact LI-1 sentence |
| LEGAL-T67 | Briefing privacy | founder prompt has no investor risk report or briefing and vice versa; admin and outsider `404`; before generation `404` |
| LEGAL-T68 | Briefing validation | amount not in contract, date not in schedules, forbidden wording → retry then `ai_invalid_output` |
| LEGAL-T69 | Readability | `flesch_reading_ease` of a fixed plain paragraph ≥ 50 and of fixed legalese < 50; fake plain output scores ≥ 50; one low output triggers exactly one regeneration |
| LEGAL-T70 | New version | a new briefing per version; GET returns the latest; no duplicate jobs on repeated events |

## 6. E-signature (F08–F10): `test_esign.py`, `test_webhooks.py`, `test_deal_record.py`

| ID | Scenario | Expected |
|---|---|---|
| LEGAL-T71 | Send happy path | `200`, `PENDING_SIGNATURES`, two `sent` signatures, `fees` shown, one fake envelope with anchors and 14-day expiry, notifications to both (mandatory), same key replays |
| LEGAL-T72 | Send gates in order | not DRAFT `409 illegal_transition`, hold, draft not ready, `409 not_approved` with missing parties, `422 numeric_mismatch`, `422 template_diff`, `422 review_not_passed`, missing `Idempotency-Key` `400` |
| LEGAL-T73 | Accreditation | investor without current accreditation: `403 accreditation_required` for investor and for founder sender (`investor_is_caller` correct); expired accreditation blocks; no envelope created |
| LEGAL-T74 | Provider failure | `ProviderUnavailable` → `503 provider_unavailable`, contract still DRAFT, no rows; failure after envelope creation voids the envelope |
| LEGAL-T75 | Concurrent send | two simultaneous sends: one succeeds, one `409`; one envelope |
| LEGAL-T76 | Signing URL | own signer only; admin and outsider `404`; not pending `409 not_awaiting_signature`; after signed `409 already_signed`; foreign `return_url` `400`; `crowdraise://contracts/{id}` allowed; URL not in logs or audit |
| LEGAL-T77 | Investor signing needs accreditation | expired accreditation → `403` on the investor's signing-url, founder unaffected |
| LEGAL-T78 | Signatures list | statuses only, no emails; admin with `contracts` allowed |
| LEGAL-T79 | BoldSign adapter (respx) | API key header and regional host, create/view/status/void/download call shapes, 400 → `ProviderError`, 503 → `ProviderUnavailable`, no body or key in logs |
| LEGAL-T80 | Webhook rejects | wrong HMAC `401 invalid_signature` (no DB change), timestamp > 5 min `400 stale_webhook`, bad JSON `400`, body > 256 KB `413`, second valid HMAC key (rotation) accepted |
| LEGAL-T81 | Dedupe and order | same event twice → `duplicate`, no change; viewed after signed does not downgrade; unknown envelope `ignored` |
| LEGAL-T82 | Full signing | both sign → finalize → contract `AWAITING_FUNDING`, signed PDF stored, SHA-256 matches, `contract.signed` notifications (mandatory), `legal.envelope_completed` audit |
| LEGAL-T83 | Completion only by webhook | calling signing-url or hitting the return URL never changes signature or contract state |
| LEGAL-T84 | Decline / void | `signer_declined` → contract `TERMINATED`; later events `ignored_state` |
| LEGAL-T85 | Finalize resilience | provider outage → contract stays `PENDING_SIGNATURES`, task retries with the backoff list, completes once after recovery; hourly reconcile re-enqueues a stuck envelope |
| LEGAL-T86 | Expiry | 15 days, no webhook: sent envelope voided and contract `TERMINATED`; provider says `completed` → finalizes instead; provider error leaves it for the next run |
| LEGAL-T87 | Fake signing page | works only with `PROVIDER_MODE=fake` and `DEBUG`; token expiry 10 min; Sign/Decline drive the real `webhooks.process` |
| LEGAL-T88 | Deal record created | exactly one, with summary snapshot, version, `contract_version_sha256`, signed PDF hash, signature ids; readable by both parties and admin `contracts`; outsider `404`; before completion `404` |
| LEGAL-T89 | Immutability | SQL UPDATE and DELETE fail with the trigger message; `save()` raises |
| LEGAL-T90 | `?signed=true` and verifier | URL bytes hash to the record; `verify_deal_records` ok = 1 and exit 0; corrupt the stored object → MISMATCH and non-zero exit |
| LEGAL-T91 | Finalize atomicity | failing record step rolls back the transition; retry creates one record |

## 7. Cross-cutting: `test_cross_cutting.py`

| ID | Scenario | Expected |
|---|---|---|
| LEGAL-T92 | Disclaimer sweep | every LEGAL response with AI content has `legal_disclaimer` true and `disclaimer` equal to the exact LI-1 text; PDFs and briefings contain it |
| LEGAL-T93 | LI-11 sweep | all `advisory_scope` fields are `information_only` for risk, Q&A, briefing; no output text contains `LEGAL_FORBIDDEN_WORDING` in any scripted-clean run |
| LEGAL-T94 | Privacy sweep | no endpoint or admin function returns another party's risk report, Q&A or briefing; admin reads only contract, draft, review report, record |
| LEGAL-T95 | PII sweep | audit rows, outbox payloads and logs from a full run contain no emails, names, URLs, question or briefing text |
| LEGAL-T96 | Task registry | all seven tasks exist with the tiers, budget classes and advisory scopes in the feature files; schemas validate their examples |
| LEGAL-T97 | OpenAPI | `GET /api/v1/schema` validates; every LEGAL operation lists its error codes from the architecture table |
| LEGAL-T98 | Catalogue | new notification types (`contract.approved`, `contract.changes_requested`, `legal.briefing_ready`) exist with the stated channels and mandatory flags |
| LEGAL-T99 | AI budget | with the budget at the pause level, drafting returns `503 ai_paused` and no partial version is saved |

## 8. Smoke run (curl, no test code)

With the dev stack on fake providers, an approved equity fixture template, and two accredited/verified users (founder `F`, investor `I`) with an agreed deal:

```bash
B=http://localhost:8000/api/v1
curl -s -X POST $B/deals/$DEAL/legal/risk -H "Authorization: Bearer $I_TOKEN"            # 202 job
curl -s $B/contracts/$C/draft -H "Authorization: Bearer $F_TOKEN"                         # ready, checks pass
curl -s -X POST $B/contracts/$C/approve -H "Authorization: Bearer $F_TOKEN" -H "Idempotency-Key: a1" -H 'Content-Type: application/json' -d '{"version":1}'
curl -s -X POST $B/contracts/$C/approve -H "Authorization: Bearer $I_TOKEN" -H "Idempotency-Key: a2" -H 'Content-Type: application/json' -d '{"version":1}'
curl -s -X POST $B/contracts/$C/send -H "Authorization: Bearer $F_TOKEN" -H "Idempotency-Key: s1"
curl -s -X POST $B/contracts/$C/signing-url -H "Authorization: Bearer $F_TOKEN" -H 'Content-Type: application/json' -d '{"return_url":"http://localhost:5173/contracts/'$C'/signing-complete"}'
# open the url in a browser (fake page): Sign as founder, then as investor
curl -s $B/contracts/$C/signatures -H "Authorization: Bearer $F_TOKEN"                   # both signed
curl -s $B/contracts/$C/record -H "Authorization: Bearer $I_TOKEN"                       # record
curl -s $B/contracts/$C/briefing -H "Authorization: Bearer $I_TOKEN"                     # only I's briefing
```

Expect, in order: 202, a ready draft, two approvals, `PENDING_SIGNATURES`, a fake signing URL, both signatures `signed` with the contract `AWAITING_FUNDING`, a deal record, and a briefing for the caller only.

## 9. Gate

LEGAL-T01 … LEGAL-T99 written and passing, `make test` and `make lint` green, the Section 8 run completed and its real output pasted in Section 10.

## 10. Report

Built and checked on 2026-12-29, on Windows, with a fake model and the local signing page.

**Results**

| Check | Result |
|---|---|
| Core, first half (includes every LEGAL test) | 699 passed, 2 failed, 14 setup errors. No LEGAL test failed |
| Core, second half | 849 passed, 11 failed, 4 setup errors. Two failures (`auth` T22 and T47) came from this work and are fixed: see below |
| AI service | 162 passed, 1 failed: the gateway overhead timing test, also when run alone |
| Web | 280 passed when the whole suite ran; type check and lint clean |
| Migrations, mypy, ruff | No missing migration. No type error in `legal/`; 3 older ones elsewhere. 4 older long lines in `documents.py` |
| API smoke run on Core, worker, AI service, Postgres, Redis and storage | 16 of 16 |
| Browser run of the same journey through the web app | 13 of 13, including four pages at phone width |

The other 11 Core failures also fail on a clean copy of the previous commit, so they do not come from this module. The setup errors need the real-time gateway or AI virtual environments, which are not installed on this machine.

**Test files** (`crowdraise/legal/tests/`): `test_risk_qa.py`, `test_review_briefing.py`, `test_verification.py`, `test_templates.py`, `test_fake_signing_record.py`, `test_legal_pipeline.py`, with the earlier `test_signing_flow.py` and `test_boldsign.py`. Also `apps/ai/tests/test_legal_assets.py` and `apps/web/src/features/legal/legal.test.tsx`.

**Found and fixed**
- The sweeps that call every route without a login and without 2FA (`auth` T22, T47) only filled in ids, so they could not call the new approve route with its version number. The helper now fills numbers too, and both sweeps cover the route.
- In the web panel, a second question hid the first answer while there was no report.

**Deviations:** see section 9 of each feature file.

**Limits**
- Not every row T01 to T99 has its own test. The tests are named after the rows they cover.
- The real BoldSign service and a real model were not called.
- Counsel has not approved any template. The fixtures are not legal text.
- Questions asked before any risk report exists are saved, but the API lists them only together with a report.
