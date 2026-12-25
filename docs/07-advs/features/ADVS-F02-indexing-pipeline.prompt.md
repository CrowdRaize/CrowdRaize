# ADVS-F02: Indexing pipeline

Module: ADVS (Advisory Panel / Hybrid RAG)   Order: 2 of 7   Size: M
Depends on: ADVS-F01, PITCH-F04, PLAT-F07   Unlocks: ADVS-F03, MENT-F01

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/advs-module.md` (including "Rules from spec v1.5", "Module assumptions" ADVS-A1…A4, A15 and "Assumptions about other modules") and the Implementation Reports of ADVS-F01, PITCH-F03 (context, `context.versioned`), PITCH-F04 (`Artifact`, `artifact.ready`, jobs) and PLAT-F07 (events, Celery). Reuse `VectorStore`, `get_embedder`, `validate_collection_name` and the Core `advisory` app from F01. Do not duplicate them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All ADVS tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Put every startup's knowledge into its own Chroma collection and keep it current: the project context file, the ready documents (feasibility report, deck, proposal, executive summary) and, later, knowledge-base documents in the global collection (spec M4.1, module rules 1–3). Indexing is automatic on `context.versioned` and `artifact.ready`, replaces older versions of the same source, and can be rebuilt from scratch with a command (needed when the embedding provider changes).

## 2. Context From Earlier Work
- ADVS-F01: `VectorStore` (`upsert`, `delete`, `count`, `drop`), `get_embedder()`, `collection_name_for_startup`, `KB_GLOBAL`, `EmbeddingMismatch`, Core app `crowdraise.advisory`.
- PITCH-F03: `startups.get_context(startup_id, version=None) -> ProjectContext | None` (fields `version`, `markdown`, `content`), event `context.versioned {startup_id, version, source_hash}`. PITCH-F04: `Artifact` (`startup`, `kind`, `version`, `status`, `content`, `context_version`), event `artifact.ready`. PITCH-F05 hook `startups.artifacts.latest_ready(startup_id, kind)`.
- PLAT-F07: `@events.subscribe`, `events.testing.drain`, Celery app and beat in `config/celery.py`. PLAT-F13: `AIClient.post`. PLAT-F14 error mapping.
- If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional (spec M4.1, module rules 1–3)
1. **Model `IndexRecord(BaseModel)`** in `crowdraise/advisory/models.py`: `startup` FK null (null = global KB), `source_type` choices `context, artifact, founder_doc, kb_doc`, `source_key` char(120), `source_id` UUID, `source_version` int, `collection` char(80), `chunk_count` int default 0, `status` choices `pending, indexed, failed` (default `pending`), `indexed_at` null, `error_code` char(60) blank, `attempts` int default 0, `content_hash` char(64) blank. Unique constraint `(collection, source_type, source_key)`; index `(status, updated_at)`. `source_key` is `context`, `artifact:<kind>`, `founder_doc:<document_id>` or `kb_doc:<doc_id>` (ADVS-A3). Delete cascades from the startup.
2. **AI endpoints** (service JWT) in `apps/ai/app/routers/rag_index.py`:
   - `POST /v1/rag/index` body `{collection, startup_id|null, source_type, source_key, source_id, source_version, title, text}`. Validation: `collection` passes `validate_collection_name`; a `startup_*` collection requires `startup_id` equal to the id inside the name, `kb_global` requires `startup_id: null` (else `400 validation_error`); `title` 1–200; `text` 0–1,000,000 characters. Steps: chunk the text (item 3); embed in batches of 64; compute chunk ids `sha1(f"{collection}|{source_key}|{source_version}|{chunk_index}")`; `upsert` the new chunks with metadata `{startup_id, source_type, source_key, source_id, source_version, chunk_index, title}` (`startup_id` is the string or `""` for global); then delete every chunk of the same `source_key` whose `source_version != source_version` (add-then-delete, ADVS-A4). Response `200 {"chunk_count": n, "replaced_chunks": m, "embedding_provider", "dim"}`. Empty `text` indexes zero chunks and still deletes older versions. Same call twice → same result (idempotent).
   - `POST /v1/rag/delete` body `{collection, source_key|null, drop_collection: bool}`: deletes the chunks of one source, or with `drop_collection=true` the whole collection (requires `source_key` null); response `{"deleted_chunks": n}`; unknown collection → `200` with `0`.
   - Errors: `409 embedding_mismatch` (F01), `503 ai_unavailable` for Chroma or embedding failures.
3. **Chunker** `apps/ai/app/rag/chunking.py`: `chunk_text(text, *, tokens=RAG_CHUNK_TOKENS (800), overlap=RAG_CHUNK_OVERLAP (100)) -> list[str]`. Tokenise with tiktoken `cl100k_base` (a length proxy, module rule 2), windows of `tokens` with stride `tokens - overlap`; decode each window; drop windows that are only whitespace; the last window ends at the end of the text and is not shorter than the overlap unless it is the only one. Text of up to 800 tokens → one chunk. Deterministic. Settings `RAG_CHUNK_TOKENS`, `RAG_CHUNK_OVERLAP` (validated: overlap < tokens).
4. **Core service** `crowdraise/advisory/rag.py` (imported as `from crowdraise.advisory import rag`):
   - `index_source(*, startup=None, source_type, source_id, version, title, text, source_key=None) -> IndexRecord`: collection = `startup_<id>` when `startup` is given, else `kb_global` (only `kb_doc` may be global; any other type with `startup=None` → `ValueError`). `source_key` defaults to `f"{source_type}:{source_id}"` except `context` → `"context"`. In one transaction: upsert the `IndexRecord` (set `source_id`, `source_version`, `content_hash = sha256(text)`, `status=pending`, `error_code=""`, `attempts=0`); skip with no task when the stored record is `indexed` for the same `(source_version, content_hash)`; on commit enqueue Celery task `advisory.index_source(record_id, text_ref)`. Text is passed to the task through the arguments only when ≤ 200 KB, otherwise the task re-reads it from its owner (see item 5) so the broker is not flooded.
   - `delete_source(source_type, source_id, startup=None, source_key=None)`: calls AI `/v1/rag/delete` and deletes the `IndexRecord` (idempotent).
   - `delete_startup(startup)`: drops the collection through AI and deletes the startup's records.
5. **Sources to text**: `crowdraise/advisory/sources.py`:
   - `context_text(ctx)` = `ctx.markdown`; title `f"Project context v{version}"`.
   - `artifact_text(artifact)`: flattens `artifact.content` deterministically: iterate keys in stored order; each top-level key becomes a heading `## <Title Case of key>`; nested dict keys become `<Parent> / <Key>:` lines; lists of scalars become `- item` bullets; lists of dicts become one line per item `key: value; key: value`; money fields ending `_minor` are rendered as `$12,345.67` (value/100, with the currency from `content.facts.currency` or `USD`); `None` and empty values are skipped; the `computed` block is rendered as "Overall score: N (verdict)". Title `f"{Kind label} v{version}"` with labels Feasibility report, Pitch deck, Proposal, Executive summary. Only artifacts with `status == ready`.
6. **Handlers** in `crowdraise/advisory/events.py` (idempotent):
   - `context.versioned` → load `startups.get_context(startup_id, version)`; `rag.index_source(startup=..., source_type="context", source_id=ctx.id, version=ctx.version, title=..., text=context_text(ctx), source_key="context")`.
   - `artifact.ready` → load the artifact; if not `ready`, ignore; `source_key = f"artifact:{kind}"`, `version = artifact.version`.
   - `startup.deleted` → `rag.delete_startup` **if** PITCH-F01 emits that event (check its report); otherwise expose the function only and note it in Known limitations.
7. **Celery task** `advisory.index_source(record_id)` in `tasks.py`: `acks_late`, loads the record and its text (via the source loaders above; for `kb_doc` the text must have been passed in the args because MENT owns the source), calls `providers.get("llm").post("/v1/rag/index", payload, user_id=None, task=None)`; on success sets `status=indexed`, `chunk_count`, `indexed_at`; on a transient error (`ProviderError`, `ai_unavailable`, `provider_unavailable`) increments `attempts` and retries with backoff 30 s, 2 min, 8 min (3 retries) then `status=failed`, `error_code`; permanent errors (`validation_error`, `embedding_mismatch`) set `failed` at once. A stale task is ignored: if the record's `source_version` is newer than the task's, do nothing. Logs `advisory.indexed` INFO `{startup_id, source_key, version, chunks, ms}` with no text.
8. **Beat** `advisory.reconcile_index` daily at 04:45 UTC: re-enqueue records that are `pending` for more than 15 minutes or `failed` with `attempts < 6` (reset `attempts` handling documented in code), and log a WARNING `advisory.index_failed_total {count}`.
9. **Command** `manage.py reindex_rag [--startup <uuid>] [--kb] [--reset] [--dry-run]`: enumerates sources (for every startup that has a context: its latest context and the latest `ready` artifact per kind; `--kb` adds nothing in this feature because KB texts belong to MENT, but must call a registry `rag.register_kb_source_lister(fn)` if one is registered, default none), with `--reset` first dropping the startup collections (needed after `embedding_mismatch`), then enqueues index tasks and prints `queued N sources (M startups)`. `--dry-run` prints the counts without calling anything. Exits non-zero if a named startup has no context.

### Business and validation rules
- Collections: `startup_<id>` per startup, `kb_global` (module rule 1). Metadata exactly as in item 2 (module rule 2).
- Re-index replaces older versions of the same source (module rule 3); older artifact versions are not kept searchable.
- Indexed text is data, never executed; no LLM call happens during indexing.
- Every startup with a context is indexed regardless of status (ADVS-A2).

### Non-functional
- Indexing a typical context (~3k tokens) + four documents (~6k tokens each) completes in under 5 s with the fake embedder.
- Handlers return in < 20 ms (they only enqueue).

### Out of scope
- Retrieval (F03). KB document ingestion and the admin UI (MENT-F01). Admin screens for index status (follow-up, ADMN).

## 4. Design
- **Handlers enqueue, tasks work**: the outbox dispatcher stays fast and a Chroma or embedding outage only delays indexing; reconcile catches stragglers.
- **Add new chunks, then delete older versions** so a question during re-indexing still finds something.
- **`source_key` as the replace key** because PITCH makes a new artifact row for each version.
- **Chunking in the AI service**, next to the tokenizer and embedder, keeps Core free of ML dependencies.

```python
rag.index_source(startup=s, source_type="context", source_id=ctx.id, version=ctx.version, title="Project context v3", text=ctx.markdown, source_key="context")
```

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant E as outbox handler
  participant R as rag.index_source
  participant T as Celery advisory.index_source
  participant A as AI /v1/rag/index
  participant C as Chroma
  E->>R: context.versioned / artifact.ready
  R->>R: IndexRecord pending (skip if same hash)
  R->>T: enqueue on commit
  T->>A: collection, source_key, version, text
  A->>C: upsert new chunks, delete older versions
  A-->>T: chunk_count
  T->>T: record indexed / retry / failed
```

## 6. Implementation Steps
1. Add the `IndexRecord` model and migration; settings `RAG_CHUNK_TOKENS`, `RAG_CHUNK_OVERLAP` in `.env.example`.
2. Write `chunking.py` and the AI index/delete router with Pydantic models and error mapping; add `tiktoken` to the AI service dependencies.
3. Write `sources.py`, `rag.py`, `tasks.py`, `events.py`, the beat entry and the management command.
4. Add OpenAPI/README notes for the AI endpoints (internal only).
5. Run `make lint`, `make test`; run the manual checks.
6. Update `architecture/advs-module.md`, `progress.md` and Section 9.

## 7. Done when
- [ ] `make lint` is clean and `make test` passes (no new tests are required for this feature); migrations apply on a fresh database.
- [ ] Manual check (demo stack, fake providers): complete a pitch for a demo startup; after `events.testing.drain()`/the worker, an `IndexRecord` `context` is `indexed` with `chunk_count ≥ 1` and the Chroma collection `startup_<id>` has that many chunks (use `VectorStore.count`).
- [ ] Manual check: generate the four documents; four `artifact:<kind>` records become `indexed`; regenerate the feasibility report (version 2): the record shows `source_version=2` and no chunk with `source_version=1` remains.
- [ ] Manual check: call `rag.index_source` twice with identical text and version: the second call enqueues nothing.
- [ ] Manual check: stop the AI service, edit a pitch answer: the record is `pending`, then `failed` after the retries; start the service and run `advisory.reconcile_index`: it becomes `indexed`.
- [ ] Manual check: `python manage.py reindex_rag --dry-run` prints counts; `--startup <id> --reset` rebuilds one startup; after switching `EMBEDDING_DIM` and running `reindex_rag --reset` there is no `embedding_mismatch`.
- [ ] Manual check: `rag.index_source(startup=None, source_type="kb_doc", ...)` writes to `kb_global`; with another `source_type` and no startup it raises `ValueError`.
- [ ] The beat schedule contains `advisory.reconcile_index` at 04:45 UTC.

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/advs-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] `progress.md` updated
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report (left blank; the Implementer fills this in)
- Files created/modified (with one-line purpose each)
- Public interface as actually built (signatures/routes), including any deviations from Section 4 and why
- Commands run and real results (`make lint`, `make test` summary line, manual checks)
- Notes for the next engineer: how MENT-F01 calls `rag.index_source`; whether PITCH emits `startup.deleted`
- Known limitations and follow-ups

### Report (2026-12-24)

Built: app/rag/chunking.py, app/routers/rag_index.py, advisory/{models,rag,sources,tasks,events}.py, reindex_rag, beat 04:45. Deviations: the task takes (record_id, version, title, text); a same-version shorter re-index also deletes the tail chunks; FakeAIClient default answers for /v1/rag/index and /v1/rag/delete were added here rather than in F03. No startup.deleted event exists, so delete_startup has no caller. Updated the beat-schedule assertion.

Checks run: see `architecture/progress.md`.
