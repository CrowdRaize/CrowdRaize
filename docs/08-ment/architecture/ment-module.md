# MENT module architecture (living document)

The Implementer updates this file after every feature: change the feature's node from `⬜ planned` to `✅ built`, add components, edges and data that really exist, and correct anything that differs from the plan. MENT-F05 (web mentor chat, checklist and `/admin/kb` page) is built by the frontend engineer (A-31) and is shown for context only.

## Test pattern for this module

MENT feature files do **not** ask for new automated tests (A-33). Each feature ends with a short "Done when" checklist (Section 7): the code is built as specified, migrations apply, `make lint` passes, the existing suite (`make test`) stays green, and a few manual API checks work. After the last backend feature (MENT-F04) the Implementer receives `tests/README.md`, which writes and runs the tests for all MENT features together. Then `ment.module.prompt.md` runs the pipeline checks.

## Rules from spec v1.5 that shape this module

| Rule | What it means here |
|---|---|
| M11 mentor (FR11.1.1–11.1.3, REL-3, USE-5) | One mentor thread per founder per startup, at most 5 steps per answer, each with a measurable outcome, saved as action items; history and advice memory are durable (Postgres) and work across devices. |
| Hybrid RAG per M4 | The mentor reads only `startup_{id}` and `kb_global`, routes `kb` → `web` → `none` by the ADVS confidence rule, and never reads another startup's collection. |
| LI-11 / A-29 information only | Mentor output is guidance for founders, not a personalized investment recommendation. The task `mentor_answer` is registered with `advisory_scope="information_only"`; responses carry `advisory_scope` and `ai_generated`; the frontend shows the shared `AiInfoDisclaimer`. Legal and tax topics get general information plus a suggestion to ask a US attorney or accountant. |
| US market (A-15) | The seeded knowledge base covers US basics (Delaware C-corp, SAFEs, Reg D, Form D, 83(b)). |
| COST-2 budget | `mentor_answer` is budget class `standard` (moves to Haiku at `degrade_2`, refused at `essential_only` with `503 ai_paused`); `mentor_memory` is `reducible` (skipped from `degrade_1`). |
| Privacy | Mentor message bodies, step text and summaries are never written to logs, audit rows, outbox payloads or notifications. Only ids, route, confidence and token counts are logged. Admins have no access to mentor data. |

## Module assumptions (MENT-A1 …)

Local to MENT (not in `00-overview.md`), so they cannot collide with other threads.

| ID | Assumption | Why |
|---|---|---|
| MENT-A1 | The mentor has its **own AI-service graph and endpoint** `POST /v1/mentor/answer` (non-streaming JSON), built from ADVS-F03's retrieve → score → web-fallback building blocks. It does not call `POST /v1/rag/answer`. Core re-streams the validated answer to the browser as SSE (the same way PITCH-F02 does). | The mentor needs a schema-validated structured answer (steps) and the "retry once, then `502 ai_invalid_output`" rule must apply **before** the first byte is sent. A token stream of unvalidated JSON cannot be checked. |
| MENT-A2 | Route `none` (no relevant material, no web result): the mentor still answers with 1–5 steps, but the steps tell the founder what information to gather or write down; the answer states in one sentence that it has no material on the question and states no facts about the startup or market. | Business rule 2 says every assistant message has 1–5 steps. |
| MENT-A3 | Step de-duplication is deterministic: normalise text (lowercase, non-alphanumerics to spaces, collapsed whitespace) and compare with `difflib.SequenceMatcher.ratio() ≥ 0.85` (`MENTOR_DEDUPE_THRESHOLD`). The model may also reference an open item by a short ref (`I1`…). No embeddings (provider still TBD, AD-3). | Module rule 3 names the 0.85 threshold but not the method. |
| MENT-A4 | Admin KB endpoints need `HasAdminPermission("monitoring")` (FE default, OQ-FE-58) and a `reason` (5–500 chars) on add and remove; both are audited with ids only. `DELETE` carries `{"reason": "..."}` in the JSON body. | Implementer instructions §5.5: every admin action has a reason and an audit entry. |
| MENT-A5 | One answer at a time per thread: a Redis lock `mentor:thread:{id}` (TTL 120 s) is held from reading the context to committing the answer; a second `POST` meanwhile returns `409 turn_in_progress` (same code PITCH uses). | Keeps the open-items snapshot and the dedupe check consistent. |
| MENT-A6 | `POST /mentor/{startup_id}/messages` answers with SSE when the request has `Accept: text/event-stream`, otherwise with the same data as one JSON `201` (handy for curl, tests and mobile). Nothing is stored when the AI call fails. | Spec: SSE; ADVS-F04 rule "AI down → nothing stored". |
| MENT-A7 | SSE events (same names as ADVS): `token {text}` (the answer split on word boundaries into chunks of about 40 characters), `meta {route, confidence, citations, advisory_scope, ai_generated}`, `done {message}` where `message` is the full stored assistant message including `steps[{text, measurable_outcome, item_id, linked_existing}]`. This answers OQ-FE-59: yes, `done` carries the created or linked item ids. Because the AI call finishes first, errors are normal JSON errors, never a broken stream. | OQ-FE-41, OQ-FE-59. |
| MENT-A8 | History is returned newest first with the PLAT cursor shape `{results, next_cursor}`; the web page reverses each page ("Load older" at the top). A thread is created on the first `POST`; `GET` on a never-used thread returns an empty page. | Matches PLAT cursor pagination (orders by `created_at` descending). |
| MENT-A9 | Follow-up cool-down: an open item older than 7 days (`MENTOR_FOLLOWUP_DAYS`) must be asked about, but not again within 24 hours (`MENTOR_FOLLOWUP_COOLDOWN_HOURS`, `0` = literal "every answer"). At most 3 items (oldest first) per answer. | Without a cool-down the mentor repeats the same question on every message. |
| MENT-A10 | Seed documents are original summaries written by the Implementer to the outline in MENT-F01 (no copied text), stored as `KnowledgeDoc(curated=True, seed_key=<filename>, document=null)`. A tombstoned (removed) seed document is not recreated by `seed_kb` unless `--restore` is given. | Module rule: curated, original. |
| MENT-A11 | Web fallback sends only the founder's question text (≤200 characters) to Tavily; nothing from the startup's context goes to a third party. | Privacy of pitch data. |
| MENT-A12 | A founder can use the mentor for any startup they own that is not deleted, including drafts and unpublished startups. Non-founder roles get `403 forbidden_role`; a founder who does not own the startup gets `404 not_found`; admins get `403 forbidden_role` (the mentor is never visible to admins). | Business rule 1; FE role table. |
| MENT-A13 | Measurability is enforced by the prompt and schema (`measurable_outcome` required, 1–200 characters), not by a code classifier. Code only logs `mentor.step_unmeasurable` (id only) when an outcome contains no digit. | A reliable "is measurable" classifier is not specified. |

## Assumptions about other modules (not final when these prompts were written)

PLAT, AUTH, PITCH were written earlier; ADVS was written in parallel with MENT. MENT relies on the names below (from their `module.md` §8 and prompt files). If a module was built with different names, adapt the call sites, record the difference in your Implementation Report, and do not change another module's code to fit MENT unless a MENT feature file says so. If something MENT needs does not exist at all, stop and report.

| MENT uses | Expected from | Used by |
|---|---|---|
| `JWTAuthentication`, `IsActiveUser`, `HasRole(*roles)`, `HasAdminPermission(area)` (area `monitoring`) | AUTH-F04, AUTH-F10 | F01–F04 |
| `startups.get_owned(user, startup_id)` (owner only, else `404 not_found`), `Startup` fields `id, owner, name, industry, stage, status` | PITCH-F01 | F02–F04 |
| `Document` (kind `kb_source`, 20 MB, pdf/md/txt/docx), `storage.require_clean(document_id, user)`, `storage.read_bytes(document)`, `storage.register_access_rule` | PLAT-F12 | F01 |
| `audit.record(...)`, `events.emit/subscribe`, `jobs`, Celery, `providers.get(name)` | PLAT-F06–F09 | all |
| `seed.register(name, fn, depends, profiles)` and `manage.py seed` | PLAT-F19 | F01 |
| `AIUserThrottle`, `GlobalUserThrottle`, `ai_quota` | PLAT-F10 | F02–F04 |
| `ai.label_fields(result)`; a Core helper to call an AI-service path with quota, budget hooks and error mapping. Provided by ADVS-F03 as `ai.call(task, path, payload, *, user) -> dict` (and `ai.call_stream`); `user=None` for system actions | ADVS-F03 (on PLAT-F14) | F02, F04 |
| AI-service LLM gateway functions for structured completion with the one-retry rule, prompt files `apps/ai/prompts/<id>/<version>.md`, task registry `packages/schemas/ai/tasks.v1.json`, schemas `packages/schemas/ai/*.json` | PLAT-F14 | F02–F04 |
| `AiPaused` → `503 ai_paused`; budget hooks `ai.register_pre_call/post_call` | PLAT-F21 | F02, F04 |
| `rag.index_source(*, startup=None, source_type, source_id, version, title, text, source_key=None) -> IndexRecord` (keyword-only; asynchronous, record is `pending` until ADVS's task finishes; `kb_doc` with `startup=None` goes to `kb_global`); `rag.delete_source(source_type, source_id, startup=None, source_key=None)`; `IndexRecord`; collection names `startup_{id}`, `kb_global`; `reindex_rag` | ADVS-F02 | F01 |
| AI-service building blocks in `apps/ai/app/rag/`: `retrieval.retrieve(question, collections, *, top_k=None, history_hint=None)`, `scoring.confidence(similarities)`, `scoring.route(confidence, threshold=None) -> kb\|web`, `web.search(query, max_results=None)` (never raises), `citations.chunk_citation/web_citation` (`{type: chunk\|web, ref, title, url?, snippet}`), `vectorstore.validate_collection_name`, settings `RAG_TOP_K`, `RAG_CONFIDENCE_THRESHOLD`, `RAG_WEB_RESULTS` | ADVS-F03 | F02 |
| SSE event names `token`, `meta`, `done` and the chunking style | ADVS-F04 / PITCH-F02 | F02 |

## Deviations from `module.md` (by design)

- `module.md` F01 lists dependencies ADVS-F02 and AUTH-F04; the admin endpoints also need AUTH-F10 (`HasAdminPermission`) and PLAT-F12 (`kb_source` documents) — they are earlier modules, so the build order is unchanged.
- `module.md` §8 lists `DELETE /admin/kb/documents/{id}` without a body; MENT-A4 adds a required `reason` in the body.
- Steps in `MentorMessage.steps` also carry `item_id` and `linked_existing` (MENT-A7). `KnowledgeDoc` gains `curated`, `seed_key`, `failure_code`, `chunk_count`, `content_sha256`, `deleted_at`; `MentorThread` gains `summarized_until` and `summary_stale`; `MentorActionItem` gains `status_changed_at` and `last_followup_at`.
- Prompt and schema versions grow with the features: F02 uses `mentor_answer@v1` with schema `ai/mentor_reply.v1` (answer only), F03 `v2` with `ai/mentor_answer.v1` (adds steps, 1–5), F04 `v3` with `ai/mentor_answer.v2` and `ai/mentor_answer_followup.v2`. `module.md` names only `mentor_answer.v1`.

## Component diagram

```mermaid
flowchart TB
  subgraph EARLIER["Built earlier"]
    PITCH[PITCH get_owned, context versions]
    ADVS[ADVS index_source, retrieve, score, web fallback]
    PLATC[PLAT files, ai, events, audit, seed, quotas]
    AUTHC[AUTH HasRole, HasAdminPermission]
  end
  subgraph MENT["crowdraise.mentor + AI service mentor graph"]
    F01[F01 KnowledgeDoc, admin API, seeder ✅ built]
    F02[F02 Thread, messages, mentor graph, SSE ✅ built]
    F03[F03 Steps, MentorActionItem, items API ✅ built]
    F04[F04 Items in prompt, dedupe, follow-up, memory ✅ built]
  end
  WEB[F05 /mentor and /admin/kb ✅ built]
  F01 --> ADVS
  F01 --> PLATC
  F01 --> AUTHC
  F02 --> F01
  F02 --> ADVS
  F02 --> PITCH
  F03 --> F02
  F04 --> F03
  F04 --> PLATC
  WEB -.REST + SSE.-> F02
  WEB -.REST.-> F03
  WEB -.REST.-> F01
```

## Data model

```mermaid
erDiagram
  USER ||--o{ MENTOR_THREAD : "founder"
  STARTUP ||--o{ MENTOR_THREAD : "about"
  MENTOR_THREAD ||--o{ MENTOR_MESSAGE : "contains"
  MENTOR_MESSAGE ||--o{ MENTOR_ACTION_ITEM : "source"
  KNOWLEDGE_DOC }o--o| DOCUMENT : "file (null for seeds)"
  MENTOR_THREAD {
    uuid id PK
    uuid founder_id FK
    uuid startup_id FK
    text summary_memory
    uuid summarized_until FK
    bool summary_stale
    datetime last_message_at
  }
  MENTOR_MESSAGE {
    uuid id PK
    uuid thread_id FK
    string role
    text content
    jsonb steps
    string route
    decimal confidence
    jsonb citations
    string ai_model
    string ai_prompt_version
  }
  MENTOR_ACTION_ITEM {
    uuid id PK
    uuid founder_id FK
    uuid startup_id FK
    uuid source_message_id FK
    string text
    string measurable_outcome
    string status
    datetime completed_at
    datetime last_followup_at
  }
  KNOWLEDGE_DOC {
    uuid id PK
    string title
    string topic
    string status
    bool curated
    string seed_key
    int chunk_count
    datetime deleted_at
  }
```

## Main flow

```mermaid
sequenceDiagram
  participant W as Web (founder)
  participant C as Core POST /mentor/id/messages
  participant A as AI service mentor graph
  participant V as Chroma startup_id + kb_global
  participant D as Postgres
  W->>C: content
  C->>D: lock thread, read items + summary + history
  C->>A: question, context, items
  A->>V: retrieve top-k, score, route kb/web/none
  A-->>C: answer, steps, route, citations (validated)
  C->>D: save messages, create or link items
  C-->>W: SSE token, meta, done
  C->>D: event mentor.answered then update summary
```

## Public interface summary

| Feature | Exposes |
|---|---|
| F01 | `KnowledgeDoc`; `POST/GET /api/v1/admin/kb/documents`, `DELETE /api/v1/admin/kb/documents/{id}`; `kb.extract_text`, task `mentor.index_kb_document`; `manage.py seed_kb`; seeder `mentor.kb`; seed files `apps/core/seed/kb/*.md` |
| F02 | `MentorThread`, `MentorMessage`; `POST /api/v1/mentor/{startup_id}/messages`, `GET /api/v1/mentor/{startup_id}/history`; `mentor.services.ask`; AI `POST /v1/mentor/answer`; tasks `mentor_answer`, schema `ai/mentor_reply.v1`; event `mentor.answered` |
| F03 | `MentorActionItem`; `GET /api/v1/mentor/{startup_id}/action-items`, `PATCH .../{id}`; `mentor.items.persist_steps`; schema `ai/mentor_answer.v1`; event `mentor.item_status_changed` |
| F04 | `mentor.memory.*`, task `mentor.update_memory`, `mentor.items.similar/normalize`, task `mentor_memory`, schemas `ai/mentor_answer.v2`, `ai/mentor_answer_followup.v2`, `ai/mentor_memory.v1` |
| F05 | Web routes `/mentor`, `/mentor/:startupId` (founder) and `/admin/kb` (admin with `monitoring`); `features/mentor`, `features/admin/kb`; `apiStream()` in `lib/api.ts` |
