# ADVS-F01: Embedding provider slot and Chroma client

Module: ADVS (Advisory Panel / Hybrid RAG)   Order: 1 of 7   Size: S
Depends on: PLAT-F13   Unlocks: ADVS-F02

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/advs-module.md` (including "Rules from spec v1.5", "Module assumptions" and "Assumptions about other modules") and the Implementation Reports of PLAT-F01 (Chroma service), PLAT-F09 (provider registry), PLAT-F13 (AI service skeleton, `AIClient`) and PLAT-F14 (task registry, error envelope). Reuse them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All ADVS tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Give the platform one place to turn text into vectors and to store and query them, so hybrid RAG can be built on top (spec M4, §4 Chroma, D-7, AD-2, AD-3). The embedding provider is **not decided** (Q-1): everything goes through an `EmbeddingProvider` interface with a deterministic fake and an empty slot for the real adapter. Chroma is wrapped so collections remember which provider and dimension filled them, and a mismatch is refused instead of silently mixing vector spaces.

## 2. Context From Earlier Work
- PLAT-F01: Compose service `chroma` (`chromadb/chroma:0.6.3`, host port 8001) and `CHROMA_URL` in `.env.example`. PLAT-F09: `providers.register(name, interface=, real=, fake=, timeout_s=)`, `ProviderNotConfigured`. PLAT-F13: `apps/ai/app/` (`create_app`, `config.py` settings, `errors.py` envelope, `auth.require_service_jwt`, `/health/ready`), Core `AIClient.post(path, json, *, user_id, task)` and provider `llm`, `FakeAIClient.script(path, ...)`.
- If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional (spec §4, AD-2, AD-3, module rules 1 and 2)
1. **Settings** (AI service `app/config.py`, documented in `infra/.env.example` with comments): `CHROMA_URL` (default `http://chroma:8000`; the value `memory://` selects an in-process ephemeral client for unit tests), `EMBEDDING_PROVIDER` (default `fake`; any other value is an adapter name), `EMBEDDING_DIM` (default `1024`, int 8–4096), `PROVIDER_EMBEDDINGS` (`fake|real`, default from `PROVIDER_MODE`). Effective adapter: `fake` when `PROVIDER_EMBEDDINGS` (or `PROVIDER_MODE`) is `fake`, otherwise the adapter named by `EMBEDDING_PROVIDER`.
2. **Interface** `apps/ai/app/providers/embeddings.py`:
   ```python
   class EmbeddingProvider(Protocol):
       name: str            # "fake" or the adapter name
       dim: int
       def embed(self, texts: list[str]) -> list[list[float]]: ...   # one vector per text, length == dim, L2-normalised
   ```
   `get_embedder() -> EmbeddingProvider` (cached singleton). `ADAPTERS: dict[str, Callable[[int], EmbeddingProvider]] = {"fake": FakeEmbeddingProvider}`. Asking for a name that is not in `ADAPTERS` raises `ProviderNotConfigured("embeddings")` → AI error envelope `503 provider_not_configured`. A real adapter is added later by writing one class and one `ADAPTERS` line; leave a commented-free, documented stub module `app/providers/embeddings_real.py` that only raises `ProviderNotConfigured` with the message "No real embedding provider has been chosen (Q-1)".
3. **`FakeEmbeddingProvider(dim)`** is deterministic and offline: lowercase the text, tokens = `re.findall(r"[a-z0-9]+", text)`; for each token compute `h = int.from_bytes(hashlib.sha256(token.encode()).digest()[:8], "big")`, index `h % dim`, sign `+1` if bit 63 of `h` is 0 else `-1`; add the sign to the vector (term frequency); also add each adjacent token pair (bigram) with weight 0.5 using the hash of `"a b"`; L2-normalise. Empty or token-less text → the unit vector at index `sha256(b"<empty>") % dim`. Rules: same text → identical vector; texts that share many tokens have higher cosine than texts that share none; unrelated texts have cosine near 0 (signed hashing); no randomness, no network. `embed([])` returns `[]`; more than 128 texts in one call → `ValueError`.
4. **Chroma wrapper** `apps/ai/app/vectorstore.py`:
   - `collection_name_for_startup(startup_id: UUID) -> str` = `startup_<uuid>`; constant `KB_GLOBAL = "kb_global"`; `validate_collection_name(name)` accepts only `^startup_[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$` or `kb_global`, else raises `CollectionNotAllowed` (`400 collection_not_allowed`).
   - `class VectorStore` built from `CHROMA_URL` (HTTP client, 10 s timeout, or `EphemeralClient` for `memory://`), with:
     `collection(name, *, create=True) -> Collection` (cosine space: metadata `{"hnsw:space": "cosine", "embedding_provider": <embedder.name>, "dim": <embedder.dim>}`; on open of an existing collection compare `embedding_provider` and `dim` with the current embedder and raise `EmbeddingMismatch` = `409 embedding_mismatch` with `details {collection, stored: {provider, dim}, current: {provider, dim}}`),
     `upsert(name, ids, documents, embeddings, metadatas)`, `query(name, embedding, n_results, where=None) -> list[Hit]` where `Hit = (id, document, metadata, similarity)` and `similarity = clamp(1 - distance/2, 0, 1)` (Chroma cosine distance is `1 - cos`, so this equals `(cos+1)/2`, module rule 4), `delete(name, where)`, `count(name)`, `drop(name)`, `exists(name)`, `heartbeat() -> bool`.
   - Querying a missing collection returns `[]` (a startup that was never indexed is not an error). `n_results` is capped to the collection size.
   - Chroma transport errors are wrapped in `VectorStoreUnavailable` → `503 ai_unavailable` with message "The knowledge store is temporarily unavailable.".
5. **Readiness**: `GET /health/ready` of the AI service adds `checks.chroma` = `"ok"` or `"unavailable"` (503 when unavailable) using `heartbeat()`; the check is skipped when `CHROMA_URL=memory://`.
6. **Embedding endpoint** `POST /v1/embeddings/embed` (service JWT): body `{"texts": [str, ...]}` with 1–64 items, each 1–8000 characters (else `400 validation_error`) → `200 {"vectors": [[float]], "dim": int, "provider": "<name>"}`. Used by Core's `embeddings` provider (next item) and by tests.
7. **Core provider** `crowdraise/advisory/embeddings.py` (new Django app `crowdraise.advisory`, add to `INSTALLED_APPS`; facade layout as in `02-implementer-instructions.md` §4): `class EmbeddingsClient` with `embed(texts) -> list[list[float]]` that calls `providers.get("llm").post("/v1/embeddings/embed", {"texts": texts}, user_id=None, task=None)` and returns `vectors`; and `providers.register("embeddings", interface=EmbeddingsClient, real=EmbeddingsClient, fake=EmbeddingsClient)` at app ready (mode comes from `PROVIDER_EMBEDDINGS`; the AI service decides whether the vectors are fake). `GET /api/v1/config` therefore shows `provider_modes.embeddings`. Nothing in Core calls it yet (ADVS-A1).

### Business and validation rules
- A query may only ever name `startup_<uuid>` or `kb_global` (module rule 1); every other name is `400 collection_not_allowed`.
- A collection filled by one provider or dimension is never queried or written with another (`embedding_mismatch`); the fix is a full re-index (ADVS-F02 command).
- The fake provider must never be used by accident with real data: `GET /health/ready` includes `checks.embeddings = "fake"` or the adapter name so operators can see it.

### Non-functional
- Fake embedding of 64 texts of 800 tokens < 100 ms. No network in fake mode.

### Out of scope
- Chunking and indexing (F02). Retrieval and routing (F03). Choosing a real embedding provider (Q-1).

## 4. Design
- **Provider slot, not a provider.** AD-3 leaves the choice open, so the interface plus a fake lets F02/F03 be built and tested; the later real adapter is a one-file change. Rejected: hard-wiring an SDK now.
- **Signed hashing** makes unrelated texts land near cosine 0 (similarity 0.5), so thresholds behave sensibly in fake mode. Rejected: unsigned hashing (all similarities would sit above 0.5).
- **Provider and dimension in collection metadata** stops two vector spaces from mixing silently when the provider is switched.
- **Core never touches Chroma** (AI service is the only reader and writer), so credentials and the vector store stay inside the AI network.

```python
emb = get_embedder()
vs = VectorStore.from_settings()
vs.upsert("startup_<uuid>", ids=["a"], documents=["We charge $49 per seat"], embeddings=emb.embed(["We charge $49 per seat"]), metadatas=[{"source_key": "context"}])
vs.query("startup_<uuid>", emb.embed(["pricing per seat"])[0], n_results=5)   # [Hit(..., similarity=0.7)]
```

## 5. Architecture Diagrams

```mermaid
flowchart LR
  CORE[Core embeddings provider] -- service JWT --> EP[POST /v1/embeddings/embed]
  EP --> EM[get_embedder]
  EM --> FK[FakeEmbeddingProvider]
  EM -. later .-> RL[real adapter slot]
  VS[VectorStore] --> EM
  VS --> CH[(Chroma 0.6)]
  VS -. checks provider+dim .-> META[collection metadata]
```

## 6. Implementation Steps
1. Add settings and `.env.example` entries; write `embeddings.py`, `embeddings_real.py`, the fake, and `ADAPTERS`.
2. Write `vectorstore.py` with the name validator, the HTTP/ephemeral client, cosine collections, metadata check, `query` similarity mapping and error wrapping.
3. Add the readiness checks and the `/v1/embeddings/embed` router with Pydantic models.
4. Create the Core app `crowdraise.advisory` (apps config, empty `models.py`, `services.py`), `embeddings.py`, the provider registration.
5. Add the `advisory` and `rag` packages to the architecture file's layout notes; update `GET /config` docs.
6. Run `make lint`, `make test`, then the manual checks below.
7. Update `architecture/advs-module.md`, `progress.md` and Section 9.

## 7. Done when
- [ ] `make lint` is clean and `make test` passes (no new tests are required for this feature).
- [ ] With `make up` running Chroma, in a Python shell of the AI app: `FakeEmbeddingProvider(64).embed(["a b c"]) == FakeEmbeddingProvider(64).embed(["a b c"])`; cosine of "monthly price per seat" vs "price per seat monthly" is clearly higher than vs "annual rainfall in Peru".
- [ ] Manual check: upsert two chunks into a test collection, query it, and see `similarity` values in [0,1]; the same query on a missing collection returns `[]`.
- [ ] Manual check: create a collection with `EMBEDDING_DIM=64`, restart with `EMBEDDING_DIM=128`, open it: `409 embedding_mismatch` with `details.stored`/`details.current`.
- [ ] Manual check: `validate_collection_name("startup_x")` and `"kb_other"` raise `collection_not_allowed`.
- [ ] `curl` with a service JWT to `POST /v1/embeddings/embed` returns `vectors`, `dim`, `provider: "fake"`; without a token `401`.
- [ ] `GET /health/ready` of the AI service shows `checks.chroma` and `checks.embeddings`; stopping Chroma makes it 503 while Core `/health/ready` stays 200.
- [ ] Core `GET /api/v1/config` lists `provider_modes.embeddings`.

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
- Notes for the next engineer: how to add a real embedding adapter, pitfalls with Chroma versions
- Known limitations and follow-ups

### Report (2026-12-24)

Built: app/providers/embeddings.py (+ embeddings_real.py stub), app/vectorstore.py, app/routers/embeddings.py, readiness checks, advisory/embeddings.py. No services.py (nothing to put in it). Added deps chromadb==0.6.3, tiktoken; compose passes CHROMA_URL and EMBEDDING_* to ai. Updated the exact-match health assertion in test_service_auth.py.

Checks run: see `architecture/progress.md`.
