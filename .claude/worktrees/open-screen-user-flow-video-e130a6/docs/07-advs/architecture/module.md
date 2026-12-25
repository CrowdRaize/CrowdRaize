# Module 07 ADVS: Advisory Panel / Hybrid RAG

Build order: **07** of 19  ·  Code: `ADVS`  ·  Features: 8  ·  Spec source: M4 (FE-1–FE-3; FR4.1.1–4.1.4; BO-4; §1.10 #3); LI-11 [PAY]

Status: Phase 1 (decomposition, rebuilt from spec v1.5). Feature prompt files are written on `Generate module: ADVS`. 1 feature(s) marked (FE) are built by the frontend engineer from the frontend spec and get no Implementer prompt file; the backend features provide every API they need.

## 1. Purpose

Provide the platform's hybrid RAG engine (per-startup Chroma collections plus a global knowledge-base collection, cosine-similarity confidence routing with a Tavily web fallback) and use it for two chatbots: an investor due-diligence bot scoped to one startup, and a founder advisor bot that adds real-world market evaluation. Also expose the in-app feasibility review.

## 2. Scope

- `EmbeddingProvider` interface with a deterministic fake; slot for the real provider (AD-3).
- Chroma client, collection naming, chunking (≈800 tokens, 100 overlap), indexing and re-indexing on new versions.
- Retrieval, confidence formula, threshold routing kb → web → none, citations (FR4.1.1–4.1.2).
- `WebSearchProvider` with Tavily adapter + fake (SI-7).
- Advisory sessions and streaming messages with scope checks and quotas (FR4.1.3).
- Founder advisor mode with web-augmented real-world evaluation (FE-2).
- Feasibility review endpoint (FR4.1.4).
- RAG evaluation harness with the four question types and leakage checks.
- Web advisory chat with route badge and citations; feasibility tab content.

### Not in scope

- Global KB curation and admin ingestion UI (MENT-F01 builds the admin endpoint; ADVS only creates the global collection and indexing function).
- Choosing the real embedding provider (Q-1).

## 3. Dependencies

| Module | What this module uses from it |
|---|---|
| 01 PLAT (Platform Foundation) | AI service, LLM gateway, jobs, quotas |
| 02 AUTH (Authentication & Authorization) | permissions |
| 04 PITCH (Startup Pitch & Documents) | context versions, artifacts, visibility |

Used by: MENT, NEGO

## 4. User stories

- As an investor, I ask questions about one startup and get answers from its own documents with citations, or a clearly labelled web answer when the documents don't cover it.
- As a founder, I ask my advisor about my startup and get answers grounded in my context plus current market and competitor data.
- As either user, I see whether an answer came from the knowledge base, the web or neither, and its confidence.
- As an investor, I read the feasibility report's financial, legal and operational sections in-app and download it.

## 5. Features

Ordered so each feature depends only on earlier features (in this module or in earlier modules).

| # | ID | Feature | Size | Depends on | Spec |
|---|---|---|---|---|---|
| 1 | ADVS-F01 | Embedding provider slot and Chroma client | S | PLAT-F13 | §4 (Chroma, D-7), AD-3 |
| 2 | ADVS-F02 | Indexing pipeline | M | ADVS-F01, PITCH-F04, PLAT-F07 | §8 M4.1 |
| 3 | ADVS-F03 | Retrieval and confidence routing | M | ADVS-F02, PLAT-F14 | FR4.1.1–4.1.2, §1.10 |
| 4 | ADVS-F04 | Advisory sessions and streaming messages | M | ADVS-F03 | FR4.1.3, FE-1 |
| 5 | ADVS-F05 | Founder advisor real-world evaluation | S | ADVS-F04 | FE-2 |
| 6 | ADVS-F06 | Feasibility review endpoint | S | PITCH-F05 | FR4.1.4, FE-3 |
| 7 | ADVS-F07 | RAG evaluation harness | M | ADVS-F05 | §8 M4 acceptance |
| 8 | ADVS-F08 | Web advisory chat and feasibility tab (FE) | M | ADVS-F06, ADVS-F07, PITCH-F11 | §12 Advisory / DD chat |

### ADVS-F01: Embedding provider slot and Chroma client  (S)

- **Description:** `EmbeddingProvider` interface (`embed(texts) -> list[list[float]]`, `dim`) with `FakeEmbeddingProvider` (deterministic hashing, normalised) and an empty `real` slot raising `ProviderNotConfigured`; Chroma HTTP client wrapper with collection helpers.
- **Inputs:** `EMBEDDING_PROVIDER=fake|<name>`, `EMBEDDING_DIM`, `CHROMA_URL`.
- **Outputs:** `embeddings.get()`, `vectorstore.collection(name)`.
- **Key rules:**
  - Fake: same text → same vector; similar texts share tokens → higher cosine (bag-of-hashed-words).
  - Collection metadata records `embedding_provider` and `dim`; mismatch on open → error `embedding_mismatch` (forces re-index).
- **Depends on:** PLAT-F13  ·  **Unlocks:** ADVS-F02
- **Spec:** §4 (Chroma, D-7), AD-3
- **Prompt file (Phase 2):** `features/ADVS-F01-embedding-provider-slot-and-chroma-client.prompt.md`

### ADVS-F02: Indexing pipeline  (M)

- **Description:** Chunk and embed context versions and ready artifacts into the startup collection on events; index KB docs into `kb_global`; track `IndexRecord`s; full re-index command.
- **Inputs:** Events `context.versioned`, `artifact.ready`; `rag.index_source(...)`.
- **Outputs:** Chroma chunks + `IndexRecord`.
- **Key rules:**
  - Chunking and replacement rules per module rules.
  - Indexing runs in a Celery task calling AI `/v1/rag/index`.
  - `manage.py reindex_rag [--startup]`.
- **Depends on:** ADVS-F01, PITCH-F04, PLAT-F07  ·  **Unlocks:** ADVS-F03, MENT-F01
- **Spec:** §8 M4.1
- **Prompt file (Phase 2):** `features/ADVS-F02-indexing-pipeline.prompt.md`

### ADVS-F03: Retrieval and confidence routing  (M)

- **Description:** Retrieve top-k, compute confidence, route to KB answer, Tavily web answer or insufficient-information, and return citations; implemented as a LangGraph graph in the AI service.
- **Inputs:** `{collections[], question, history[], mode, threshold}`.
- **Outputs:** `{answer, route, confidence, citations[]}` (streamed).
- **Key rules:**
  - Formula and thresholds exactly per module rules.
  - `WebSearchProvider` (Tavily adapter, fake for tests); web content wrapped as data blocks.
  - Graph nodes: retrieve → score → (answer_kb | web_search → answer_web | answer_none).
- **Depends on:** ADVS-F02, PLAT-F14  ·  **Unlocks:** ADVS-F04, NEGO-F07
- **Spec:** FR4.1.1–4.1.2, §1.10
- **Prompt file (Phase 2):** `features/ADVS-F03-retrieval-and-confidence-routing.prompt.md`

### ADVS-F04: Advisory sessions and streaming messages  (M)

- **Description:** Session CRUD and message endpoint in Core: access checks, history, SSE proxy of the AI stream, persistence of the final message with route/confidence/citations.
- **Inputs:** `POST /advisory/sessions/{id}/messages {content ≤2000}`.
- **Outputs:** SSE events and stored `AdvisoryMessage`.
- **Key rules:**
  - Access rules per module rules; history window last 10 messages.
  - If the AI service is down → `503 ai_unavailable` and nothing is stored.
  - Applies LI-11 (`advisory_scope=information_only`, disclaimer on screen).
- **Depends on:** ADVS-F03  ·  **Unlocks:** ADVS-F05, MENT-F02, NEGO-F01
- **Spec:** FR4.1.3, FE-1
- **Prompt file (Phase 2):** `features/ADVS-F04-advisory-sessions-and-streaming-messages.prompt.md`

### ADVS-F05: Founder advisor real-world evaluation  (S)

- **Description:** Founder mode: classify the question (market, competitor, product, finance, other) and add a Tavily search for market/competitor questions, merging web citations with KB citations.
- **Inputs:** Founder session message.
- **Outputs:** Answer with both chunk and web citations.
- **Key rules:**
  - Classification task `advisory_classify` (Haiku).
  - Owner-only sessions.
- **Depends on:** ADVS-F04  ·  **Unlocks:** ADVS-F07
- **Spec:** FE-2
- **Prompt file (Phase 2):** `features/ADVS-F05-founder-advisor-real-world-evaluation.prompt.md`

### ADVS-F06: Feasibility review endpoint  (S)

- **Description:** Return the latest feasibility artifact's financial, legal and operational sections and a download link for viewers allowed to see the startup.
- **Inputs:** `GET /startups/{id}/feasibility`.
- **Outputs:** `{version, sections{financial, legal_regulatory, operational, ...}, score, verdict, download_url, ai_generated}`.
- **Key rules:**
  - Visibility per PITCH; missing report → `404 feasibility_not_found`.
  - Applies LI-11 (`advisory_scope=information_only`, disclaimer on screen).
- **Depends on:** PITCH-F05  ·  **Unlocks:** ADVS-F08
- **Spec:** FR4.1.4, FE-3
- **Prompt file (Phase 2):** `features/ADVS-F06-feasibility-review-endpoint.prompt.md`

### ADVS-F07: RAG evaluation harness  (M)

- **Description:** Seed two startups with contexts and a JSON question set covering the four question types; a pytest suite (using the fake embedder and a scripted fake LLM) asserting routes, refusals and zero leakage.
- **Inputs:** `tests/rag_eval/questions.json`.
- **Outputs:** `make rag-eval`; report of route accuracy.
- **Key rules:**
  - ≥5 questions per type per startup.
  - Leakage test fails if any citation references the other startup.
- **Depends on:** ADVS-F05  ·  **Unlocks:** ADVS-F08
- **Spec:** §8 M4 acceptance
- **Prompt file (Phase 2):** `features/ADVS-F07-rag-evaluation-harness.prompt.md`

### ADVS-F08: Web advisory chat and feasibility tab (FE)  (M)

- **Description:** Advisory chat (sessions list, streaming answers, route badge KB/Web/None with confidence, citations drawer) on the pitch page for investors and in the founder workspace; feasibility tab content on the pitch page.
- **Inputs:** Advisory and feasibility APIs.
- **Outputs:** Routes `/advisory/:startupId`, pitch page tab `Feasibility` + `AI Analysis`.
- **Key rules:**
  - AI label on every answer.
  - `none` route shows a neutral notice, not an error.
  - Applies LI-11 (`advisory_scope=information_only`, disclaimer on screen).
- **Depends on:** ADVS-F06, ADVS-F07, PITCH-F11  ·  **Unlocks:** —
- **Spec:** §12 Advisory / DD chat
- **Owner:** frontend engineer (frontend spec). No Implementer prompt file.

## 6. Data entities

| Entity | Fields | Notes |
|---|---|---|
| AdvisorySession | id, user, startup, mode {investor_dd, founder_advisor}, title, created_at, last_message_at | §7. `mentor` mode is owned by MENT. |
| AdvisoryMessage | id, session, role {user, assistant}, content, route {kb, web, none}, confidence (0–1, 3 dp), citations[{type: chunk|web, ref, title, url?, snippet}], ai_model, ai_prompt_version, usage{in, out} | §7 |
| IndexRecord | id, startup nullable (null = global KB), source_type {context, artifact, founder_doc, kb_doc}, source_id, source_version, collection, chunk_count, status {pending, indexed, failed}, indexed_at | Core bookkeeping of what is in Chroma. |

### Relationships

```mermaid
erDiagram
  USER ||--o{ ADVISORY_SESSION : "opens"
  STARTUP ||--o{ ADVISORY_SESSION : "about"
  ADVISORY_SESSION ||--o{ ADVISORY_MESSAGE : "contains"
  STARTUP ||--o{ INDEX_RECORD : "indexed as"
  PROJECT_CONTEXT ||--o{ INDEX_RECORD : "source"
  ARTIFACT ||--o{ INDEX_RECORD : "source"
```

## 7. Business rules

1. Collections: `startup_{startup_id}` per startup; `kb_global` for the knowledge base. A query may only read its own startup collection and (for founder_advisor/mentor) `kb_global` — never another startup's collection.
2. Chunking: token-based (tiktoken `cl100k_base` as a length proxy), 800 tokens with 100 overlap; metadata `{startup_id, source_type, source_id, source_version, chunk_index, title}`.
3. Re-index on `context.versioned` and `artifact.ready`: delete chunks of older versions of the same source, then add new ones.
4. Retrieve top-k=5 (`RAG_TOP_K`). Similarity = cosine mapped to [0,1] as `(cos+1)/2`. Confidence = `0.7·max_sim + 0.3·mean(top-3 sim)` (fewer than 3 hits → mean of available; 0 hits → 0).
5. Route: confidence ≥ `RAG_CONFIDENCE_THRESHOLD` (0.75) → `kb`; else web search (Tavily, 5 results) → `web` if ≥1 result; else `none` with the fixed answer "I don't have enough information to answer that reliably." and no fabricated content.
6. founder_advisor always adds a web search for market/competitor questions (classifier label `market` or `competitor`), but the route tag reflects the primary source.
7. investor_dd access: startup is published, or the investor has a Deal with it (NEGO registers this later through `advisory.register_access_rule`). founder_advisor: owner only. Else 404.
8. Every assistant message stores route, confidence, citations and the AI label; route and confidence are logged.
9. Quotas: AI throttle scope + daily token quota (PLAT-F10).
10. Questions about another named startup in investor_dd mode must be refused ("I can only answer about <startup>").
11. LI-11: output is information only (no advice on which startup to back, whether or how much to invest); the LI-11 disclaimer "AI output is informational only and is not investment advice." shown on the screen (shared `AiInfoDisclaimer` component, PLAT-F17).
12. The feasibility verdict shown to investors carries the LI-11 disclaimer.

## 8. Draft public interface

Routes are under `/api/v1` unless they start with `/health`, `/internal`, `/ws` or `/v1` (AI service). Conventions are in `02-implementer-instructions.md`.

- `POST /advisory/sessions {startup_id, mode}`, `GET /advisory/sessions?startup_id=`, `GET /advisory/sessions/{id}`
- `POST /advisory/sessions/{id}/messages {content}` (SSE stream: `token`, `meta{route, confidence, citations}`, `done`)
- `GET /startups/{id}/feasibility`
- AI service: `POST /v1/rag/index`, `POST /v1/rag/delete`, `POST /v1/rag/answer` (stream)
- Python (Core): `rag.index_source(...)`, `rag.answer(user, startup, mode, question, history)`, `advisory.register_access_rule(fn)`

## 9. Acceptance criteria

- [ ] Evaluation set per seeded startup covers four types: answerable (route `kb`), absent (route `web` or `none`), contradictory (answer flags the contradiction), other-startup (refused, no leakage).
- [ ] Route and confidence are logged for every answer.
- [ ] No cross-startup leakage in any test (assert no chunk from another collection is ever returned).

## 10. Assumptions that apply

See `00-overview.md` §3: A-03, A-04. Rules in this file marked "(A)" are module-level assumptions filling a gap in the spec.
