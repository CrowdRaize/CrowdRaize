# Module: Startup Mentorship (MENT)

## 0. Instructions to the Implementer
All features of this module are implemented and tested. Do not add features. Your job: run a few end-to-end pipeline checks across the features, finalise the architecture file, and write the module report.
Before starting, confirm that every backend feature in `progress.md` is ✅ **and** that the MENT test README (`tests/README.md`) row is ✅ with its gate met (MENT-T01 … MENT-T90 passing). Rows marked FE are the frontend engineer's and are not checked. If anything is missing, stop and report.
The module's tests live in `tests/README.md` (A-33). This file adds only the cross-feature pipeline checks in Section 4.

## 1. Module Overview
MENT gives each founder an AI mentor per startup. The mentor answers from the startup's own context and a curated global knowledge base through the same hybrid RAG routing as the advisor (`kb` → `web` → `none`), always ends with one to five concrete steps that have measurable outcomes, saves them as action items the founder ticks done, dismisses or reopens, remembers earlier advice (rolling summary, open and completed items), avoids duplicates and asks about items that have been open for more than seven days. Admins feed the knowledge base through an ingestion API and a seeded starter set of 13 US-focused documents. Mentor output is information only (LI-11); admins never see mentor data.

### Final public interface
- **HTTP (Core, `/api/v1`)**: founder only `POST /mentor/{startup_id}/messages` (SSE or JSON), `GET /mentor/{startup_id}/history`, `GET /mentor/{startup_id}/action-items`, `PATCH /mentor/{startup_id}/action-items/{id}`; admin (`monitoring`) `POST|GET /admin/kb/documents`, `DELETE /admin/kb/documents/{id}`.
- **AI service**: `POST /v1/mentor/answer`, `POST /v1/mentor/memory`; tasks `mentor_answer`, `mentor_memory`; prompts `mentor_answer@v1..v3`, `mentor_memory@v1`; schemas `ai/mentor_reply.v1`, `ai/mentor_answer.v1`, `ai/mentor_answer.v2`, `ai/mentor_answer_followup.v2`, `ai/mentor_memory.v1`.
- **Python**: `mentor.services.ask`, `mentor.items.persist_steps/normalize/similarity/change_status`, `mentor.memory.build_context`, `kb.extract_text`.
- **Commands**: `seed_kb [--force] [--restore] [--dir]`, `make seed-kb`; seeder `mentor.kb`. **Tasks**: `mentor.index_kb_document`, `mentor.update_memory`.
- **Events emitted**: `mentor.answered`, `mentor.item_status_changed` (ids only). **Audit**: `kb.document_added`, `kb.document_removed`.
- **Response fields on every assistant message**: `route`, `confidence`, `citations`, `steps[{text, measurable_outcome, item_id, linked_existing}]`, `ai_generated`, `ai_model`, `ai_prompt_version`, `advisory_scope="information_only"`.

### How other modules consume it
The frontend builds `/mentor/:startupId` and `/admin/kb` (MENT-F05) on `GET /api/v1/schema`; `done` SSE events carry item ids (OQ-FE-59). ADVS retrieves from `kb_global`, so the founder advisor benefits from the same documents. No other module calls MENT code.

## 2. Feature Index

| Order | ID | Feature | Prompt file |
|---|---|---|---|
| 1 | MENT-F01 | Global knowledge base ingestion and seed | [features/MENT-F01-global-knowledge-base-ingestion-and-seed.prompt.md](features/MENT-F01-global-knowledge-base-ingestion-and-seed.prompt.md) |
| 2 | MENT-F02 | Mentor conversation with hybrid RAG | [features/MENT-F02-mentor-conversation-with-hybrid-rag.prompt.md](features/MENT-F02-mentor-conversation-with-hybrid-rag.prompt.md) |
| 3 | MENT-F03 | Actionable steps and action items | [features/MENT-F03-actionable-steps-and-action-items.prompt.md](features/MENT-F03-actionable-steps-and-action-items.prompt.md) |
| 4 | MENT-F04 | Advice memory and follow-up | [features/MENT-F04-advice-memory-and-follow-up.prompt.md](features/MENT-F04-advice-memory-and-follow-up.prompt.md) |
| — | MENT-F05 | Web mentor chat and checklist (FE) | frontend engineer |
| — | Tests | MENT test README | [tests/README.md](tests/README.md) |

## 3. Final Architecture

Update `architecture/ment-module.md` so every backend node is ✅ and matches the code, then copy its final component and ER diagrams here. The major flows to show:

```mermaid
sequenceDiagram
  title Flow A: admin adds a document → mentor uses it
  participant A as Admin
  participant K as POST /admin/kb/documents
  participant T as index task
  participant R as ADVS rag.index_source
  participant F as Founder
  participant M as POST /mentor/id/messages
  A->>K: file + title + topic + reason
  K->>T: on_commit
  T->>R: extracted text (kb_doc)
  R-->>T: indexed in kb_global
  F->>M: question
  M-->>F: answer cites the document
```

```mermaid
sequenceDiagram
  title Flow B: ask → steps → tick → follow-up
  participant F as Founder
  participant C as Core
  participant AI as AI mentor graph
  F->>C: question
  C->>AI: context + open items + summary
  AI-->>C: answer, 1-5 steps, follow_up when due
  C-->>F: SSE; items created or linked
  F->>C: PATCH item done
  Note over C: later: update_memory refreshes the summary
```

## 4. Full-Pipeline Checks

Write these as `apps/core/crowdraise/mentor/tests/test_mentor_pipeline.py` (real Postgres, Redis, Chroma, a Celery worker or `drain()`, fake providers). They chain features that the README tests check one at a time.

| ID | Journey | Expected |
|---|---|---|
| P01 | Admin uploads a document through the PLAT files flow, adds it, worker indexes it; a founder asks a question whose text equals a chunk of it | Route `kb`; the citation title is the document's title; after the admin removes the document the same question no longer cites it |
| P02 | Seed the KB (`seed_kb`), founder asks three different questions in one thread, ticks one item done, dismisses another, asks a fourth | Every answer has 1–5 steps; items match the steps; the fourth prompt lists the open items and the completed one; history has 8 messages in order |
| P03 | Same question twice, then again after one item is marked done | Second answer links all steps; after completion the third answer's prompt shows the item under completed items and the answer builds on it (scripted model references `C1`) |
| P04 | Item ages 8 days (frozen time), founder asks | `follow_up` leads the answer; `last_followup_at` set; second question within 24 h has none; 25 h later it asks again |
| P05 | Five turns, `drain()` after each | Summary updated each time, `summarized_until` always the last message; the fifth prompt carries the summary; the summary never contains an item list |
| P06 | Two startups, two founders, both with threads and items | No data crosses: histories, items, summaries, retrieval collections; asking as A never cites a chunk of B (leakage check on citations) |
| P07 | AI budget walk: `normal` → `degrade_1` → `degrade_2` → `essential_only` → `normal` | Answers work and memory is skipped at `degrade_1`; Haiku at `degrade_2`; `503 ai_paused` and nothing stored at `essential_only`; memory catches up after `normal` |
| P08 | LI-11 and privacy sweep | Every assistant message has `advisory_scope="information_only"` and `ai_generated=true`; the system prompt of `mentor_answer` contains the LI-11 rule; across the whole run no mentor text appears in logs, audit rows, outbox payloads or notifications; no admin endpoint returns mentor data |
| P09 | OpenAPI contract | `GET /api/v1/schema` validates; the seven MENT operations match the frontend spec's API table for module 08 (differences reported, including the added `reason`, `age_days`, `status_changed_at`, `linked_existing`) |
| P10 | Regression | `make test` | All PLAT, AUTH, ONBD, PITCH, POC, MATCH, ADVS and MENT tests pass |

## 5. Implementation Steps
1. Write the pipeline checks above, reusing the README fixtures.
2. Run them. For each failure, find the real defect, fix it in the owning feature's code in the smallest way, and add a regression test next to that feature's README tests (ID `MENT-T9x`).
3. Re-run until the pipeline checks and the full suite are green.
4. Update `architecture/ment-module.md` (everything ✅), `progress.md` (module row ✅) and fill the report below.

## 6. Definition of Done
- [ ] All pipeline checks P01–P10 written and passing; full backend suite green
- [x] `architecture/ment-module.md` shows every backend node ✅ and matches the code
- [ ] `progress.md`: every backend row, the test README row and the module row ✅
- [ ] Assumptions MENT-A1 … A13 in the architecture file reviewed and still accurate
- [x] No TODOs, hard-coded secrets or skipped tests left behind

## 7. Module Report

- **Architecture:** as in `ment-module.md`.
- **Results:** P01–P08 are in `test_mentor_pipeline.py` and P09 is `test_ment_t43_openapi`; all pass. P10 (the whole suite) is not green on the machine used: 15 failures and 18 errors in Core outside MENT, listed in `tests/README.md` §10.
- **Defects found and fixed, and deviations:** `tests/README.md` §10 and Section 9 of each feature file.
- **Frontend:** built (MENT-F05). SSE events are `token`, `meta`, `done`; `done` carries the stored message with item ids. Adding and removing knowledge documents needs a `reason`.
- **Limitations and follow-ups:** never run with a real model, embeddings or web search, so answer quality and the 0.75 confidence threshold are untested. Browser uploads need the site on an origin MinIO allows (`localhost:5173` in the dev stack).
