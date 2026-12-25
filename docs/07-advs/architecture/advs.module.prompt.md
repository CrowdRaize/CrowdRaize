# Module: Advisory Panel / Hybrid RAG (ADVS)

## 0. Instructions to the Implementer
All features of this module are implemented and tested. Do not add features. Your job: run a few end-to-end pipeline checks across the features, finalise the architecture file, and write the module report.
Before starting, confirm that every backend feature in `progress.md` is ✅ **and** that the ADVS test README (`tests/README.md`) row is ✅ with its gate met (ADVS-T01 … ADVS-T136 passing, `make rag-eval` green). Rows marked FE are the frontend engineer's and are not checked. If anything is missing, stop and report.
The module's tests live in `tests/README.md` (A-33). This file adds only the cross-feature pipeline checks in Section 4.

## 1. Module Overview
ADVS is the platform's hybrid RAG engine and the two chatbots built on it. Every startup's project context and ready documents are chunked (800 tokens, 100 overlap), embedded and stored in its own Chroma collection (`startup_<id>`); the global knowledge base uses `kb_global`. A question is answered from the startup's own documents when the confidence (`0.7·max_sim + 0.3·mean(top-3 sim)`, cosine mapped to [0,1]) reaches 0.75, otherwise from a Tavily web search, otherwise with a fixed "not enough information" text. Investors get a due-diligence chat about one startup they may see; founders get an advisor chat about their own startup that also looks at market and competitor data on the web. The investor can read and download the feasibility report in the app. Everything is information only (LI-11): advice requests get a fixed refusal sentence followed by facts, and every response carries `advisory_scope: "information_only"` and `ai_generated`. The real embedding provider is still undecided (Q-1): the fake provider is used and the real one is a one-file addition.

### Final public interface
- **HTTP (Core, `/api/v1`)**: `POST|GET /advisory/sessions`, `GET /advisory/sessions/{id}`, `POST /advisory/sessions/{id}/messages` (SSE `token`, `meta`, `done`, `error`), `GET /startups/{id}/feasibility`.
- **AI service (service JWT)**: `POST /v1/embeddings/embed`, `/v1/rag/index`, `/v1/rag/delete`, `/v1/rag/answer` (SSE).
- **Python (Core)**: `rag.index_source`, `rag.delete_source`, `rag.delete_startup`, `rag.answer`, `rag.answer_text`, `ai.call`, `ai.call_stream`, `advisory.register_access_rule`, provider `embeddings`.
- **AI helpers (reused by MENT)**: `app/rag/retrieval.retrieve`, `scoring.confidence/route`, `web.search`, `citations.*`; settings `RAG_TOP_K`, `RAG_CONFIDENCE_THRESHOLD`, `RAG_WEB_RESULTS`, `RAG_CHUNK_MIN_SIM`.
- **Events consumed**: `context.versioned`, `artifact.ready`. **Commands**: `reindex_rag`. **Beat**: `advisory.reconcile_index` daily 04:45 UTC. **Make**: `rag-eval`, `rag-eval-live`.
- **Tasks**: `advisory_answer` (chat, information_only), `advisory_classify` (classify).

### How other modules consume it
MENT-F01 calls `rag.index_source(startup=None, source_type="kb_doc", ...)` to fill `kb_global`; MENT-F02 builds its mentor graph from the AI helpers and calls `ai.call_stream`. NEGO-F01 registers `advisory.register_access_rule` so investors can ask about startups they have a Deal with; NEGO-F07 and ASST may call `rag.answer` after their own access checks. MATCH can later use `providers.get("embeddings")` for semantic search (MATCH-A1). The frontend builds `/advisory/:startupId` (ADVS-F08) and the Feasibility tab on `GET /api/v1/schema`.

## 2. Feature Index

| Order | ID | Feature | Prompt file |
|---|---|---|---|
| 1 | ADVS-F01 | Embedding provider slot and Chroma client | [features/ADVS-F01-embedding-provider-slot-and-chroma-client.prompt.md](features/ADVS-F01-embedding-provider-slot-and-chroma-client.prompt.md) |
| 2 | ADVS-F02 | Indexing pipeline | [features/ADVS-F02-indexing-pipeline.prompt.md](features/ADVS-F02-indexing-pipeline.prompt.md) |
| 3 | ADVS-F03 | Retrieval and confidence routing | [features/ADVS-F03-retrieval-and-confidence-routing.prompt.md](features/ADVS-F03-retrieval-and-confidence-routing.prompt.md) |
| 4 | ADVS-F04 | Advisory sessions and streaming messages | [features/ADVS-F04-advisory-sessions-and-streaming-messages.prompt.md](features/ADVS-F04-advisory-sessions-and-streaming-messages.prompt.md) |
| 5 | ADVS-F05 | Founder advisor real-world evaluation | [features/ADVS-F05-founder-advisor-real-world-evaluation.prompt.md](features/ADVS-F05-founder-advisor-real-world-evaluation.prompt.md) |
| 6 | ADVS-F06 | Feasibility review endpoint | [features/ADVS-F06-feasibility-review-endpoint.prompt.md](features/ADVS-F06-feasibility-review-endpoint.prompt.md) |
| 7 | ADVS-F07 | RAG evaluation harness | [features/ADVS-F07-rag-evaluation-harness.prompt.md](features/ADVS-F07-rag-evaluation-harness.prompt.md) |
| — | ADVS-F08 | Web advisory chat and feasibility tab (FE) | frontend engineer |
| — | Tests | ADVS test README | [tests/README.md](tests/README.md) |

## 3. Final Architecture

Update `architecture/advs-module.md` so every backend node is ✅ and matches the code, then copy its final component, answer-flow and ER diagrams here. The major flows to show:

```mermaid
sequenceDiagram
  title Flow A: pitch → index → investor question
  participant F as Founder
  participant P as PITCH
  participant W as Worker
  participant A as AI service
  participant C as Chroma
  participant I as Investor
  F->>P: complete pitch, documents ready
  P->>W: context.versioned, artifact.ready
  W->>A: /v1/rag/index (chunk, embed)
  A->>C: upsert chunks
  I->>A: question via Core SSE
  A->>C: retrieve top-5, confidence
  A-->>I: tokens, meta (route, citations), done
```

```mermaid
sequenceDiagram
  title Flow B: low confidence → web or none
  participant I as Investor
  participant G as AI graph
  participant T as Tavily
  I->>G: question not in the documents
  G->>G: confidence < 0.75
  G->>T: question only
  T-->>G: results (or none)
  G-->>I: route web with URLs, or route none with the fixed text
```

## 4. Full-Pipeline Checks

Write these as `apps/core/crowdraise/advisory/tests/test_advs_pipeline.py` (real Postgres, Redis, a Celery worker or `drain()`, AI service app in-process or the Compose AI service with fake providers and Chroma). They chain features that the README tests check one at a time.

| ID | Journey | Expected |
|---|---|---|
| P01 | Founder completes a pitch and the four documents become ready; investor opens a DD session and asks about pricing, risks and the market | Five `IndexRecord`s `indexed`; answers route `kb` with citations from `context` and `artifact:feasibility`; route and confidence in the stored message equal the SSE `meta` and the `advisory.answered` log line |
| P02 | Founder edits the funding ask (new context version) and regenerates the feasibility report (version 2) | Old chunks are gone, new ones present, no moment without chunks; the investor's next answer uses the new numbers and cites version 2; one re-index per source |
| P03 | Investor asks (a) something absent with a scripted web hit, (b) something absent with no hit | (a) route `web`, a web citation with URL, confidence below 0.75; (b) route `none`, exact fixed text, no citations; both stored and logged |
| P04 | Two published startups A and B; investor on A asks about B by name and indirectly; moderation hides A; a Deal-like access rule grants a draft; moderation removes it | Refusal text for B; zero B chunks in any citation or prompt; hidden → 404 on the next message; rule grants the draft, `removed` stays 404 |
| P05 | LI-11 sweep: five advice phrasings in DD chat, the feasibility endpoint, session detail | Every advice answer starts with the refusal sentence then facts; no forbidden advice wording in any answer; `advisory_scope=information_only` and `ai_generated` on every response; `verdict_note` present; the texts from `GET /config` exist |
| P06 | Founder advisor: a competitor question, a product question, a question with the startup's name in the classifier's scripted query | Competitor: forced web call with the generic query, merged citations (chunks then web); product: no forced web; name stripped from the query; an investor cannot use the founder session |
| P07 | Failure handling: AI service down; Chroma down; budget paused (`ai_paused`); recovery | Each gives the specified JSON error and stores nothing; the rest of the API stays up; after recovery `advisory.reconcile_index` indexes anything left `pending` or `failed` |
| P08 | Switch `EMBEDDING_DIM` (or provider name) and ask a question; then `reindex_rag --reset` and ask again | First: `409 embedding_mismatch`; after the reindex: normal answers, all records `indexed` with the new dimension |
| P09 | Cross-module hooks: simulate MENT (`rag.index_source(startup=None, source_type="kb_doc", ...)`) and NEGO (`register_access_rule`) from the shell | KB chunk reachable from founder mode (`ref` starts `kb_doc:`) and never from investor mode; the rule grants an investor access to a non-published startup |
| P10 | OpenAPI contract: `GET /api/v1/schema` against the frontend spec's API table for module 07 | The five operations match; differences (session `startup_id` plus `startup`, `done.message_id`, `messages_truncated`, `verdict_note`) are listed in the report |
| P11 | Regression | `make test` and `make rag-eval` | All PLAT, AUTH, ONBD, PITCH, POC, MATCH and ADVS tests pass; harness accuracy ≥ 0.95 |

## 5. Implementation Steps
1. Write the pipeline checks above, reusing the README fixtures.
2. Run them. For each failure, find the real defect, fix it in the owning feature's code in the smallest way, and add a regression test next to that feature's README tests (ID `ADVS-T14x`).
3. Re-run until the pipeline checks, `make rag-eval` and the full suite are green.
4. Update `architecture/advs-module.md` (everything ✅), `progress.md` (module row ✅) and fill the report below.

## 6. Definition of Done
- [ ] All pipeline checks P01–P11 written and passing; full backend suite and `make rag-eval` green
- [ ] `architecture/advs-module.md` shows every backend node ✅ and matches the code
- [ ] `progress.md`: every backend row, the test README row and the module row ✅
- [ ] Module assumptions ADVS-A1 … A16 reviewed and still accurate (especially A1 embeddings, A6 guard, A9 storage rule)
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 7. Module Report (left blank; the Implementer fills this in)
- Final architecture and ER diagrams as built
- Commands run and real results (`make test`, `make lint`, `make rag-eval` table, pipeline file)
- Defects found by the pipeline checks and how they were fixed
- Deviations from the module spec and the assumptions in the architecture file
- Notes for MENT (helpers and `rag.index_source`), NEGO (`register_access_rule`) and the frontend engineer (SSE events, error codes, response fields)
- Known limitations and follow-ups (for example: no admin view of index status, no orphan-collection cleanup, no Tavily cost cap, `founder_doc` has no producer)
