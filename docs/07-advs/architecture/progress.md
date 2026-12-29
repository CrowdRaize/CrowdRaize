# ADVS progress

The Implementer updates this table after every feature (🟡 while working, ✅ only when every "Done when" item is checked and the existing suite is green). Features have no per-feature tests (A-33): the "Tests passed" column is filled when `tests/README.md` is run (ADVS-T01 … ADVS-T136). ADVS-F07 is the exception in kind: its deliverable is the RAG evaluation harness, checked by `make rag-eval`. Rows marked FE are built by the frontend engineer and are not tracked here.

| Order | Feature ID | Name | Status | Tests passed |
|---|---|---|---|---|
| 1 | ADVS-F01 | Embedding provider slot and Chroma client | 🟡 | — |
| 2 | ADVS-F02 | Indexing pipeline | 🟡 | — |
| 3 | ADVS-F03 | Retrieval and confidence routing | 🟡 | — |
| 4 | ADVS-F04 | Advisory sessions and streaming messages | 🟡 | — |
| 5 | ADVS-F05 | Founder advisor real-world evaluation | 🟡 | — |
| 6 | ADVS-F06 | Feasibility review endpoint | 🟡 | — |
| 7 | ADVS-F07 | RAG evaluation harness | 🟡 | `make rag-eval`: 60/60 |
| — | ADVS-F08 | Web advisory chat and feasibility tab | FE | — |
| — | Tests | ADVS test README | ⬜ | — |
| — | Module | `advs.module.prompt.md` pipeline checks | ⬜ | — |

F01-F06 are built (2026-12-24). They stay 🟡 because the module tests (ADVS-T01...) are not written yet, and retrieval quality cannot be judged until an embedding provider is chosen (Q-1). The 4 Core failures noted on 2026-12-24 (onboarding verification t45-t47, issuer t91) are fixed.

F07 is built (2026-12-29) and stays 🟡 for one reason: the CI step of its Section 3 item 7 is missing, because this repository has no `.github/workflows/`. `make rag-eval` is ready to be added to the AI job.

Checks (temporary scripts, removed afterwards; real Chroma, Postgres, Redis and MinIO; fake model, embeddings and web search):
- F01-F03: embedding, collection names, mismatch, readiness, indexing and replacement, every route, isolation and refusals.
- F02: AI down -> failed -> reconcile -> indexed; `kb_doc` to `kb_global`; `reindex_rag --dry-run` and `--reset` for one startup. Not run: the four generated documents and a version 2 regeneration through PITCH, and the `EMBEDDING_DIM` switch followed by `reindex_rag --reset`.
- F04: roles and visibility, the access rule, hidden and removed startups, AI down, 409 lock (simulated), 10-message history, 429 quota, schema paths. Not run: two truly parallel requests, `curl -N` against a running server.
- F05: merged citations, generic query, classifier failure, investor mode unchanged. F06: visibility, not-found codes, investor download URL.
- Not run anywhere: a real model, Tavily, `make up-app`.

Final run on the finished code: core 1499 passed, 4 failed (the 4 that fail on main); ai 115 passed; realtime 44 passed; poc-runtime 14 passed; no missing migrations; the AI Docker image builds and tokenizes with no network.
