# ADVS progress

The Implementer updates this table after every feature (🟡 while working, ✅ only when every "Done when" item is checked and the existing suite is green). Features have no per-feature tests (A-33): the "Tests passed" column is filled when `tests/README.md` is run (ADVS-T01 … ADVS-T136). ADVS-F07 is the exception in kind: its deliverable is the RAG evaluation harness, checked by `make rag-eval`. Rows marked FE are built by the frontend engineer and are not tracked here.

| Order | Feature ID | Name | Status | Tests passed |
|---|---|---|---|---|
| 1 | ADVS-F01 | Embedding provider slot and Chroma client | ⬜ | — |
| 2 | ADVS-F02 | Indexing pipeline | ⬜ | — |
| 3 | ADVS-F03 | Retrieval and confidence routing | ⬜ | — |
| 4 | ADVS-F04 | Advisory sessions and streaming messages | ⬜ | — |
| 5 | ADVS-F05 | Founder advisor real-world evaluation | ⬜ | — |
| 6 | ADVS-F06 | Feasibility review endpoint | ⬜ | — |
| 7 | ADVS-F07 | RAG evaluation harness | ⬜ | — |
| — | ADVS-F08 | Web advisory chat and feasibility tab | FE | — |
| — | Tests | ADVS test README | ⬜ | — |
| — | Module | `advs.module.prompt.md` pipeline checks | ⬜ | — |
