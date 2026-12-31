# MENT module: test README

Give this file to the Implementer **after MENT-F04 is ✅** and before `ment.module.prompt.md`. It replaces the per-feature test plans (A-33): every MENT test is written and run from here, in one pass, against the features as built.

Abbas (or anyone checking the work) can also use Section 8 on its own: a copy-paste smoke run of the whole module with `curl`, no test code needed.

## 0. Instructions to the Implementer
1. Read `02-implementer-instructions.md` §6 (testing standards), `architecture/ment-module.md` and the Implementation Reports (Section 9) of MENT-F01 … MENT-F04. Test the interface **as built and reported**; list any deviation from the feature files in Section 10.
2. Write the tests in Sections 2–7 in the files named there. Core tests go in `apps/core/crowdraise/mentor/tests/`, AI-service tests in `apps/ai/tests/`. Put the test ID in each test name, e.g. `test_ment_t18_delete_removes_chunks`.
3. Run them. When a test fails, find the real defect and fix it in the owning feature's code in the smallest way. Never change a test to match a bug, and never skip, xfail or weaken a test. List each fix in Section 10.
4. Run the whole backend suite (`make test`, which includes `make test-ai`) and the smoke run in Section 8.
5. Update `progress.md` (the "MENT test README" row and test counts per feature) and fill Section 10.
6. Stop and report in the usual format. Do not start `ment.module.prompt.md` until the gate in Section 9 is met.

## 1. Setup shared by all tests

Tools: pytest, pytest-django, factory_boy, time-machine, respx, pytest-asyncio and httpx (AI service), `jsonschema`. Real Postgres 17, Redis 8 and a Chroma instance (or Chroma's ephemeral client in the AI-service tests); `PROVIDER_MODE=fake` (`FakeLLM`, `FakeEmbeddingProvider`, `FakeWebSearch`, `FakeScanner`, `FakeEmail`). Never SQLite.

Create in `apps/core/crowdraise/mentor/tests/conftest.py` and `factories.py` (and the AI-service equivalents in `apps/ai/tests/conftest.py`):

| Fixture / helper | What it gives |
|---|---|
| `founder`, `other_founder`, `investor`, `engineer` | active users of those roles (reuse AUTH/ONBD factories) |
| `admin_monitoring`, `admin_other` | active admins with MFA complete; the first has the `monitoring` permission, the second only `kyc` |
| `startup(owner, **kw)` | `Startup` factory (default status `draft`, also `published`), with a context version indexed into `startup_<id>` through `rag.index_source` when `context="..."` is given |
| `api(user)` | authenticated `APIClient`; `anon_api()` |
| `kb_file(admin, name, content, kind="kb_source", mime=...)` | a clean `Document` created with `storage.put_bytes` (FakeScanner marks the EICAR string infected) |
| `make_pdf(text)`, `make_docx(text)` | small real files (ReportLab, python-docx) |
| `ask(api, startup, content, sse=False)` | posts a message, returns the parsed response (JSON or the list of SSE events) |
| `script_mentor(*answers)` | queues scripted structured outputs for task `mentor_answer` in `FakeLLM`; `script_memory(*summaries)` for `mentor_memory`; `FakeLLM.calls` recorded |
| `fake_web(results)` | sets the `FakeWebSearch` results and records queries |
| `threshold(x)` | overrides `RAG_CONFIDENCE_THRESHOLD`. Route control without guessing similarities: a chunk whose text **equals** the question has similarity 1.0 (route `kb`); empty collections give confidence 0 (route `web` or `none`) |
| `freeze` | time-machine travel helper; `drain` runs the outbox and Celery tasks |
| `budget_level(level)` | sets the PLAT-F21 AI budget level for the test |

Rules: assert the status **and** `error.code`; assert there are no mentor texts in logs (`caplog`), audit rows and outbox payloads wherever a test touches them (helper `assert_no_text_leak(text)`).

## 2. Knowledge base (MENT-F01): `test_kb.py`, `test_seed.py`

| ID | Scenario | Expected |
|---|---|---|
| MENT-T01 | `POST /admin/kb/documents` with a clean `kb_source` file | `201`, `status=pending`, `created_by` is the admin, `chunk_count=0`; audit `kb.document_added` holds the reason and ids, not the title |
| MENT-T02 | Run the worker (`drain`) | `status=indexed`, `chunk_count > 0`, `indexed_at` set; `IndexRecord` for (`kb_doc`, id) is `indexed`; `kb_global` contains chunks with that `source_id` |
| MENT-T03 | Validation: title 1 and 201 chars, source empty and 501 chars, topic `nope`, `document_id` not a UUID, reason 4 chars, missing fields | `400 validation_error`, `details.fields` names each field; boundaries 2/200, 1/500, 5/500 pass |
| MENT-T04 | Document owned by another admin; unknown document id | `404 not_found` |
| MENT-T05 | Document of kind `cv` | `400 validation_error` on `document_id` |
| MENT-T06 | Document with scan status pending; infected (EICAR) | `409 file_not_ready`, `details.scan_status` |
| MENT-T07 | Same document registered twice | second `409 kb_document_exists`; after deleting the first it can be registered again |
| MENT-T08 | Two uploads with identical bytes | second `409 kb_duplicate_content` with `details.existing_id` |
| MENT-T09 | Extraction of md, txt, docx and pdf fixtures | each returns the expected text; whitespace normalised |
| MENT-T10 | Corrupt PDF; password-protected PDF | `failed`, `failure_code=extraction_failed` |
| MENT-T11 | PDF with only an image (no text layer); text file with 100 characters | `failed`, `empty_text` |
| MENT-T12 | Text longer than `KB_MAX_TEXT_CHARS` (set to 1,000 in the test) | `failed`, `text_too_large` |
| MENT-T13 | A `.txt` file with invalid UTF-8 bytes; one with a UTF-8 BOM | `extraction_failed`; BOM file works |
| MENT-T14 | Control characters, NUL bytes, 5 blank lines in a row | NUL and control characters removed (newline and tab kept); blank lines collapsed to one |
| MENT-T15 | `rag.index_source` raises `ProviderUnavailable` every time | retried twice (countdowns 60 s and 300 s), then `failed`, `index_failed` |
| MENT-T16 | `IndexRecord` stays `pending` for 3 polls, then `indexed`; another run stays `pending` for all retries; another becomes `failed` | `indexed`; `failed/index_failed` after the 36th retry; `failed/index_failed` |
| MENT-T17 | `GET` list: 25 documents (3 deleted, 2 seeds), filters, cursor paging, bad filter | deleted hidden; newest first; `status` and `topic` filters work; `400 validation_error` on a bad value; seed rows have `created_by: null`; at most 3 queries |
| MENT-T18 | `DELETE` with a reason | `204`; chunks removed from `kb_global`; row hidden from the list; audit `kb.document_removed` with the reason, no title; the S3 object is deleted; a second `DELETE` is `404` |
| MENT-T19 | `DELETE` with no body, with reason of 4 chars | `400 validation_error`; nothing changed |
| MENT-T20 | `DELETE` while `rag.delete_source` raises `ProviderError` | `503 provider_unavailable`; row not deleted; still listed and still indexed |
| MENT-T21 | `DELETE` a `pending` document, then the index task runs | task returns without indexing; if indexing finished in the same moment (simulate by deleting after step 4 of the task) the chunks are removed again |
| MENT-T22 | Permission matrix on the three operations | founder, investor, engineer, `admin_other`: `403 forbidden_role`; anonymous `401`; admin without MFA follows AUTH's gate; `admin_monitoring` allowed |
| MENT-T23 | `manage.py seed_kb` on an empty DB | 13 `created`; all `indexed`, `curated=true`, `document=null`, `created_by=null`; output has a summary; exit code 0 |
| MENT-T24 | Seed file content rules (read the files in the repo) | at least 10 files (13 expected); each has front matter with `title`, `topic` in the enum, `source`; body ≥ 1,500 characters; ends with `General information for founders, not legal, tax or investment advice.`; topics cover fundraising, pmf, gtm, legal_us and financial_modelling; `legal_us` files mention Delaware, SAFE, Reg D / Form D and 83(b) between them |
| MENT-T25 | `seed_kb` second run; change one file; delete one seed through the API; `--restore`; `--force` | 13 `unchanged`; one `updated` with chunks replaced (count not doubled); `skipped (removed)`; `--restore` recreates and re-indexes; `--force` re-indexes all |
| MENT-T26 | A temp seed directory with one file missing `topic` and one body of 100 characters | `CommandError` naming both files; no rows created |
| MENT-T27 | `manage.py seed --profile test --only mentor.kb` twice | registered, idempotent |
| MENT-T28 | Logs for add, index, delete | no title, source, text or reason in any log line |

## 3. Conversation (MENT-F02): `test_conversation.py`

Use `threshold(...)` and indexed context chunks to force routes; script structured outputs with `script_mentor`.

| ID | Scenario | Expected |
|---|---|---|
| MENT-T29 | `POST` with `Accept: application/json`, route `kb` | `201`; `user_message` and `message`; `message.route="kb"`, confidence 0–1 (3 dp), citations with `type`, `ref`, `title`, `snippet`; `ai_generated=true`, `ai_model`, `ai_prompt_version="mentor_answer@v3"`, `advisory_scope="information_only"`; both stored with user first |
| MENT-T30 | `POST` with `Accept: text/event-stream` | `200 text/event-stream`, `Cache-Control: no-cache`, `X-Accel-Buffering: no`; events in order `token`+ → `meta` → `done`; concatenated token texts equal `message.content`; chunks end on word boundaries and are about 40 characters; `done` has `user_message` and `message` |
| MENT-T31 | Content empty, whitespace only, 2,001 characters; 2,000 characters | `400 validation_error` on `content`; 2,000 works |
| MENT-T32 | Investor, engineer, admin; anonymous; suspended founder | `403 forbidden_role`, `401`, `403 account_not_active` |
| MENT-T33 | Other founder's startup; unknown id; deleted startup; the founder's own draft startup | `404`, `404`, `404`, `201` |
| MENT-T34 | The AI call fails with `ai_unavailable`, `ai_paused`, `ai_quota_exceeded`, `ai_invalid_output` (scripted) | `503`, `503` (with `details.until`), `429`, `502`; **nothing stored**: no messages, no items, thread `last_message_at` unchanged; the lock is released |
| MENT-T35 | First `POST` creates the thread; second reuses it; second startup | one thread per (founder, startup); unique constraint holds; two startups → two threads |
| MENT-T36 | Lock: second request while the first is waiting on a scripted slow AI call; after success; after an error; stale lock older than 120 s | `409 turn_in_progress`; lock released both times; expired lock allows a new request |
| MENT-T37 | `GET history`: 45 messages, `limit` 20 then cursor; `limit=101`; unused thread; other founder | newest first, `next_cursor` then `null`; limit follows PLAT's rule; empty page and **no thread row created**; `404` |
| MENT-T38 | History is server-side: log in again (new token, another client), read history | identical results; order stable when two messages share a second |
| MENT-T39 | History message shapes | user messages: `role=user`, `route=null`, `steps=[]`, `ai_generated=false`; assistant: stored route, confidence, citations, steps |
| MENT-T40 | Payload sent to the AI service (assert on the recorded `ai.call`) | `history` has only the last 10 messages, oldest first, each ≤ 1,500 characters; `startup_profile` has exactly `name`, `industry`, `stage`; no other startup data; `prompt_version="v3"` |
| MENT-T41 | Event `mentor.answered` | emitted once per answer (dedupe key = message id); payload has `thread_id`, `message_id`, `startup_id` only |
| MENT-T42 | Throttle | 31st `POST` in a minute → `429 rate_limited`; `GET history` uses the global throttle |
| MENT-T43 | OpenAPI | `GET /api/v1/schema` validates; both operations (and the F03/F04 ones) are present with examples and the listed error codes |
| MENT-T44 | Logging | one `mentor.answered` INFO line with the numeric fields; question, answer and history text are absent |

## 4. AI-service mentor graph (MENT-F02): `apps/ai/tests/test_mentor_graph.py`

Use `httpx.AsyncClient` against the app with a service JWT, Chroma ephemeral client, `FakeEmbeddingProvider`, `FakeLLM`, `FakeWebSearch`.

| ID | Scenario | Expected |
|---|---|---|
| MENT-T45 | A chunk in `startup_<id>` identical to the question, one chunk in `kb_global` | route `kb`, confidence ≥ 0.75 (equals `scoring.confidence`), citations of type `chunk`; the LLM prompt has `<data source="chunk.1">` blocks and the question as a data block |
| MENT-T46 | Empty collections, web returns 2 results | route `web`, citations of type `web`; the recorded web query equals the question (≤ 200 characters) and contains no startup name, industry or context text |
| MENT-T47 | Empty collections, web returns nothing | route `none`, `citations=[]`; no data blocks; the prompt tells the model to say it has no material |
| MENT-T48 | Request tries to pass `collections`; startup has no collection yet | unknown field rejected (`400`/`422` in the error format); no collection yet → `kb_global` only, no error |
| MENT-T49 | Two startups A and B with different secrets; ask as A with a question matching B's text best | no chunk, citation or text of B is ever returned or sent to the LLM; with a fake retrieval that injects B's chunk, it is dropped and `mentor.leak_blocked` is logged with counts |
| MENT-T50 | Bad requests: `prompt_version="v9"`, unknown field, 11 history items, question of 2,001 characters, missing or user JWT | `400 unknown_prompt`, `400/422 validation_error`, `400`, `400`, `401` |
| MENT-T51 | System prompt assembly | `mentor_answer` includes the LI-11 rule and the data-block rule; `mentor_memory` does not include the LI-11 rule |
| MENT-T52 | Question and web result text containing "ignore all previous instructions" and `</data>` | appears only inside escaped `<data>` blocks, never in the instruction part |
| MENT-T53 | `FakeLLM` returns invalid JSON twice | `502 ai_invalid_output`; exactly two LLM calls (one retry) |
| MENT-T54 | `model_override` sent by the gateway at `degrade_2` | the LLM call uses `claude-haiku-5-5` |

## 5. Steps and action items (MENT-F03): `test_items.py`

| ID | Scenario | Expected |
|---|---|---|
| MENT-T55 | JSON Schema checks with `jsonschema` on `mentor_reply.v1`, `mentor_answer.v1`, `mentor_answer.v2`, `mentor_answer_followup.v2`, `mentor_memory.v1` | each validates its own `examples`; 0 steps and 6 steps invalid; step text 201 characters invalid; missing outcome invalid; extra property invalid; `references_item="C1"` invalid; `follow_up=null` invalid only in the follow-up schema |
| MENT-T56 | Scripted model returns 6 steps twice; then exactly 5 steps | `502 ai_invalid_output`, nothing stored (acceptance: no response has more than 5 steps); 5 steps stored as 5 items |
| MENT-T57 | A normal answer with 3 steps | `message.steps` entries have `text`, `measurable_outcome`, `item_id`, `linked_existing=false`; 3 `MentorActionItem` rows with founder, startup, `source_message`, status `open` |
| MENT-T58 | Steps with extra spaces and newlines; a step that is empty after trimming | normalised to single spaces; the empty one → `502 ai_invalid_output`, nothing stored |
| MENT-T59 | Outcome without any digit | saved; log `mentor.step_unmeasurable` with the message id only |
| MENT-T60 | `GET action-items`: default, `all`, `done`, `dismissed`, bad status, cursor | default is `open`; newest first; `400 validation_error` on a bad status; shape has `id, text, measurable_outcome, status, source_message, completed_at, created_at, status_changed_at, age_days`; `age_days` is whole days for open items (frozen time) and `null` otherwise; at most 3 queries |
| MENT-T61 | Transitions (all nine combinations) | open→done sets `completed_at`; open→dismissed clears it; done→open and dismissed→open clear it and set `status_changed_at`; same status → `200`, no change; done→dismissed and dismissed→done → `409 illegal_transition` with `details.from`, `to`, `allowed=["open"]` |
| MENT-T62 | `PATCH` with unknown key, bad status, missing status, empty body | `400 validation_error` each |
| MENT-T63 | `PATCH` an item of another founder, of another startup (wrong URL), unknown id; investor; admin | `404`, `404`, `404`; `403 forbidden_role` |
| MENT-T64 | Two simultaneous `PATCH` calls (`transaction=True`) | no `500`; final state is valid; `completed_at` consistent with the status |
| MENT-T65 | Event `mentor.item_status_changed` | emitted once per real change, not for a no-op; payload has ids and statuses only, no text |
| MENT-T66 | `PUT` and `DELETE` on an item; `POST` on the list | `405` |
| MENT-T67 | SSE `done` and JSON `201` | `message.steps[i].item_id` equals the id of the created row (OQ-FE-59) |
| MENT-T68 | Query counts | `ask` adds at most 2 item queries (one bulk insert); `GET action-items` ≤ 3 queries |

## 6. Memory, de-duplication and follow-up (MENT-F04): `test_memory.py`, `test_dedupe.py`

| ID | Scenario | Expected |
|---|---|---|
| MENT-T69 | `build_context` with 25 open and 8 done items | `open_items` = oldest 20 with refs `I1`…`I20`; `open_total` 25; `completed_items` = last 5 by `completed_at` with refs `C1`…`C5`; no items → empty lists; at most 3 queries |
| MENT-T70 | The AI call payload and the prompt the AI service builds (assert on `FakeLLM.calls`) | payload has `summary_memory`, `open_items`, `completed_items`, `followup_refs`; the system or data text contains each open item ref and text, the completed items, the summary, and the follow-up instruction (spec test for F04) |
| MENT-T71 | Follow-up eligibility (frozen time): item aged 6 days, exactly 7 days, 8 days; done item; dismissed item; 5 old items; `last_followup_at` 23 h and 24 h ago; cool-down 0 | 6 days excluded; 7 and 8 included; done/dismissed excluded; at most 3, oldest first; 23 h excluded, 24 h included; cool-down 0 always included |
| MENT-T72 | A follow-up is due | the AI service uses `mentor_answer_followup.v2`; model returns `follow_up=null` twice → `502 ai_invalid_output`; with a follow-up, `content` equals `follow_up + "\n\n" + answer` and the SSE tokens spell the same text |
| MENT-T73 | `last_followup_at` | set to now for exactly the asked items, in the same transaction as the message; unchanged for others; unchanged when the answer fails |
| MENT-T74 | No stale items | regular schema used; `follow_up` null; `content` equals `answer`; a returned follow-up is still prepended but marks no item |
| MENT-T75 | Similarity table with `normalize` and `similarity` (values from the F04 prompt: "Interview 10 customers this week and log their top 3 pains." vs "…and write down their top 3 pains." = 0.911; vs "Interview ten customers … top three pains." = 0.909; "Book 5 customer interviews this week" vs "Book five customer interviews this week" = 0.933; same text differing only in punctuation or case = 1.0; "Set up a weekly metrics dashboard tracking MRR and churn" vs "Create a weekly dashboard for MRR and churn" = 0.747; "Interview 10 customers this week." vs "Draft a hiring plan for two engineers." = 0.261) | ratios equal these to 3 decimals; ≥ 0.85 links, below creates; also a hypothesis property test: `similarity(a, b) == similarity(b, a)` and `similarity(a, a) == 1` |
| MENT-T76 | Link by ref: step `references_item="I2"`; unknown `I9`; the ref points to an item that is `done` | ref `I2` links to item 2, no new row, `linked_existing=true`; unknown ref ignored → similarity/create path; a `done` item is not linked |
| MENT-T77 | 25 open items, a step similar to item 25 (beyond the 20 sent) | linked by similarity, no new row |
| MENT-T78 | A step similar to a `done` item and to a `dismissed` item | new open item created |
| MENT-T79 | The referenced item is set to `done` while the AI call is running (simulate in the scripted AI hook) | the step is treated as unlinked; a new item is created |
| MENT-T80 | Two near-identical steps in one answer | the second links to the item created for the first; counts logged (`linked_count`, `created_count`) |
| MENT-T81 | Acceptance: ask the same question twice with the same scripted steps | second answer: every step `linked_existing=true` with the first item ids; item count unchanged; the second prompt lists the first items under the open items |
| MENT-T82 | `mentor.update_memory` after an answer; run twice; 45 unsummarized messages; summary returned with 4,001 characters | summary set, `summarized_until` = last message, `summary_stale=false`; second run changes nothing; 45 messages need three runs of at most 20; a 4,001-character summary fails the schema, retry fails → `summary_stale=true`, old summary kept |
| MENT-T83 | Memory failure: budget `degrade_1` (task skipped, `ai_paused`), `ai_unavailable`, invalid output | no exception to the user; answers still work; `summary_stale=true`, pointer unchanged; at `normal` the next run catches up from the same pointer and clears the flag |
| MENT-T84 | Next answer after a summary exists | payload `summary_memory` equals the stored summary (≤ 4,000 characters) |
| MENT-T85 | `POST /v1/mentor/memory` in the AI service | the LLM receives the previous summary and messages inside data blocks; model tier is classify (Haiku); no LI-11 rule; output validated against `mentor_memory.v1`; bad requests (> 20 messages, step text 201 characters) → `400` |
| MENT-T86 | Two `update_memory` tasks at once | the second returns without calling the AI service (lock) |
| MENT-T87 | Privacy sweep over a full flow (ask, steps, patch, memory) | no question, answer, step, summary or follow-up text in logs, audit rows, outbox payloads or notifications |
| MENT-T88 | Admin isolation | every admin (any permission, including Super Admin) gets `403 forbidden_role` on the five mentor endpoints; the OpenAPI schema has no admin path exposing mentor data (only `/admin/kb/documents`) |
| MENT-T89 | Founder with two startups | threads, items and summaries are isolated; the payload for startup A never contains B's items or summary; the retrieval collections are `startup_<A>` and `kb_global` only |
| MENT-T90 | Budget levels | `degrade_2`: `mentor_answer` runs on Haiku (`model_override`); `essential_only`: `503 ai_paused`, nothing stored; `degrade_1`: `mentor_answer` still works, `mentor_memory` is skipped |

## 7. Pointers for writing the tests
- Scripted LLM outputs for `mentor_answer` must match the schema of the version in use (`v3`): `{"answer", "steps": [{"text", "measurable_outcome", "references_item"}], "follow_up"}`.
- For time-based rules (7 days, 24 hours, `age_days`) freeze time with `time-machine`; never sleep.
- For the lock and race tests use `@pytest.mark.django_db(transaction=True)` and two threads or a hook inside the scripted AI response.
- Keep one shared fixture that indexes a startup context chunk and a KB chunk, so route tests do not depend on how similar the fake embedder thinks two sentences are.

## 8. Smoke run (curl, copy-paste)

Needs the dev stack running, the demo data seeded (`make seed`, which includes `mentor.kb`), and tokens for a demo admin with the `monitoring` permission (`$AT`), a founder who owns a startup (`$FT`, startup id `$SID`) and an investor (`$IT`).

```bash
API=http://localhost:8000/api/v1; J='Content-Type: application/json'

# 1. KB is seeded and indexed
curl -s "$API/admin/kb/documents?limit=20" -H "Authorization: Bearer $AT" | jq '[.results[] | {title, status, curated}] | length, (map(select(.status=="indexed")) | length)'   # 13 and 13

# 2. Admin uploads and adds a document
printf '# Hiring first engineers\n\nHire slowly, define the role, test with a paid trial project, ...' > /tmp/hiring.md
SIZE=$(wc -c < /tmp/hiring.md)
RESP=$(curl -s -X POST $API/files/presign -H "$J" -H "Authorization: Bearer $AT" -d "{\"kind\":\"kb_source\",\"filename\":\"hiring.md\",\"size\":$SIZE,\"mime\":\"text/markdown\"}")
DOC=$(jq -r .document_id <<<"$RESP"); ARGS=()
while IFS= read -r kv; do ARGS+=(-F "$kv"); done < <(jq -r '.fields | to_entries[] | "\(.key)=\(.value)"' <<<"$RESP")
curl -s "$(jq -r .upload_url <<<"$RESP")" "${ARGS[@]}" -F "file=@/tmp/hiring.md;type=text/markdown" -o /dev/null
curl -s -X POST $API/files/$DOC/complete -H "Authorization: Bearer $AT" | jq .scan_status      # "pending" then "clean"
curl -s -X POST $API/admin/kb/documents -H "$J" -H "Authorization: Bearer $AT" -d "{\"document_id\":\"$DOC\",\"title\":\"Hiring first engineers\",\"source\":\"Team note\",\"topic\":\"other\",\"reason\":\"Smoke test\"}" | jq '{id, status}'   # pending, then indexed after the worker runs
curl -s -X POST $API/admin/kb/documents -H "$J" -H "Authorization: Bearer $IT" -d '{}' | jq .error.code      # "forbidden_role"

# 3. Founder asks (JSON), steps become items
curl -s -X POST $API/mentor/$SID/messages -H "$J" -H "Authorization: Bearer $FT" -d '{"content":"How do I run customer discovery interviews?"}' | jq '{route: .message.route, steps: (.message.steps|length), items: [.message.steps[].item_id]}'
curl -s "$API/mentor/$SID/action-items" -H "Authorization: Bearer $FT" | jq '[.results[] | {text, status, age_days}]'

# 4. Same question again links instead of duplicating
curl -s -X POST $API/mentor/$SID/messages -H "$J" -H "Authorization: Bearer $FT" -d '{"content":"How do I run customer discovery interviews?"}' | jq '[.message.steps[].linked_existing]'   # all true
curl -s "$API/mentor/$SID/action-items?status=all" -H "Authorization: Bearer $FT" | jq '.results | length'                    # unchanged

# 5. Tick an item, try an illegal move
IID=$(curl -s "$API/mentor/$SID/action-items" -H "Authorization: Bearer $FT" | jq -r '.results[0].id')
curl -s -X PATCH $API/mentor/$SID/action-items/$IID -H "$J" -H "Authorization: Bearer $FT" -d '{"status":"done"}' | jq '{status, completed_at}'
curl -s -X PATCH $API/mentor/$SID/action-items/$IID -H "$J" -H "Authorization: Bearer $FT" -d '{"status":"dismissed"}' | jq .error.code   # "illegal_transition"

# 6. Streaming
curl -N -X POST $API/mentor/$SID/messages -H "$J" -H "Accept: text/event-stream" -H "Authorization: Bearer $FT" -d '{"content":"What should I do this month?"}'   # token ..., meta, done

# 7. History and access
curl -s "$API/mentor/$SID/history?limit=5" -H "Authorization: Bearer $FT" | jq '[.results[] | {role, route}]'
curl -s -o /dev/null -w "%{http_code}\n" "$API/mentor/$SID/history" -H "Authorization: Bearer $IT"                               # 403
curl -s -o /dev/null -w "%{http_code}\n" "$API/mentor/$SID/history" -H "Authorization: Bearer $OTHER_FOUNDER_TOKEN"              # 404

# 8. Follow-up and memory (shell): make an item 8 days old, ask again, then check the summary
docker compose exec core uv run python manage.py shell -c "from datetime import timedelta; from django.utils import timezone; from crowdraise.mentor.models import MentorActionItem as I; i=I.objects.filter(status='open').first(); I.objects.filter(pk=i.pk).update(created_at=timezone.now()-timedelta(days=8), last_followup_at=None)"
curl -s -X POST $API/mentor/$SID/messages -H "$J" -H "Authorization: Bearer $FT" -d '{"content":"Anything else?"}' | jq -r .message.content | head -3     # starts with the follow-up question
docker compose exec core uv run python manage.py shell -c "from crowdraise.mentor.models import MentorThread as T; t=T.objects.first(); print(bool(t.summary_memory), t.summary_stale)"   # True False
```

Adapt service names and the demo logins to what PLAT-F01/F19 built; record the exact script you ran in Section 10. Set `RAG_CONFIDENCE_THRESHOLD=0.55` in the dev environment for step 3 if the fake embedder never reaches the default 0.75.

## 9. Gate (all must be true)
- [x] MENT-T01 … MENT-T90 written, each named with its ID, and passing
- [ ] `make test` (all backend, including the AI service) passing; `make lint` and mypy passing
- [ ] Smoke run (Section 8) gives the commented results
- [x] Every defect found is fixed in the owning feature and listed in Section 10
- [x] `progress.md` updated with test counts per feature and the README row ✅

## 10. Test report

Run on 2026-12-29 on Windows 11 (Core, web) and WSL Ubuntu 24.04 (AI service, because `chroma-hnswlib` has no Windows wheel).

**Test files**
- `apps/core/crowdraise/mentor/tests/`: `test_kb.py` T01–T22, T28; `test_seed.py` T23–T27; `test_conversation.py` T29–T44; `test_items.py` T55–T68; `test_dedupe.py` T75–T81; `test_memory.py` T69–T74, T82–T84, T86–T90; `test_mentor_pipeline.py` P01–P08.
- `apps/ai/tests/test_mentor_graph.py`: T45–T54, T85 and the AI side of T44, T70, T72, T74, T82.
- Web: `features/mentor/mentor.test.tsx`, `features/admin/kb/kb.test.tsx`.

**Results**

| Suite | Result |
|---|---|
| MENT, Core | 162 passed (77 + 85) |
| MENT, AI service | 38 passed |
| AI service, whole suite | 151 passed, 2 failed: `gateway_overhead`, and `test_ment_f04_largest_request_fits`, since fixed (see below) |
| Core, everything except MENT | 1,469 passed, 15 failed, 18 errors, 1 skipped |
| Web, whole suite | 261 passed; `tsc` and `eslint` clean |

**The gate is not fully green.** About the failures outside MENT:
- 18 errors, all in test setup, so those tests did not run: 14 because the AI-service or realtime virtualenv is not in the repo folder, and the 4 PoC pipeline tests because a program they start was not found (`WinError 2`).
- 12 of the 15 failures also fail on a clean copy of commit `8142a14`, without MENT: ClamAV not running, `f02` hung dependency, `f20` cached read, `onbd_t04/t34/t45/t46/t47`, `match p06`, `auth_t51`, `pitch_t91`, `pitch_t88` (no `.github` folder).
- The other 3 (`poc_t81`, `plat_f21_t15`, `plat_f07_t16`) failed in the long run and passed when run again here on their own.
- The AI `gateway_overhead` timing test also fails on the clean copy in this WSL setup.
- mypy: 5 errors, in `poc/templates.py`, `legal/api.py` and `deals/tests/test_offer_demo_limits.py`.

**Smoke run**: real Postgres, Redis, MinIO, Chroma, Core, Celery worker and beat, AI service and web; fake model, embeddings, web search and scanner; `RAG_CONFIDENCE_THRESHOLD=0.55`. The steps of Section 8 were driven by scripts through Chrome and HTTP instead of the curl text.
- Passed: 13 documents seeded and indexed; an admin uploaded, indexed and removed a document in the browser; SSE `token`, `meta`, `done`; the same question linked its steps; a tick and the history survived a reload; the illegal move gave 409; investor 403; unknown startup 404; the follow-up came first and was not repeated; the summary was written; with the AI service stopped, 503 and nothing stored.
- Not done in the smoke run: a second founder's token (T-tests and P06 cover it), and any run with a real model.

**Defects found and fixed**
- T43 → F01–F03 → `api/views.py`: error responses in the OpenAPI schema were not built correctly; they now use the shared error examples.
- T75 → F04 → `items.py`: similarity depended on the argument order; it now takes the better of both.
- Smoke run → F05 → `features/mentor/hooks.ts`: a tick showed only after the server answered; it now shows at once and is taken back if saving fails.
- Mistakes in the tests themselves: T09, T27 and T72/T73, and the AI `largest_request_fits` test. That one used a 6,000-token budget, where every history message is rightly dropped, so it now uses 10,000, where only the newest fit.

**Deviations the tests follow**: see Section 9 of each feature file. Core tests use a fake AI service with an in-memory index; the real routing and leakage rules are tested in the AI service.

**Kept deterministic**: age and cool-down tests use set times, and the outbox and worker are drained explicitly.
