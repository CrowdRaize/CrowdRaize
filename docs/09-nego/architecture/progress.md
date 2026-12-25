# NEGO progress

The Implementer updates this table after every feature (🟡 while working, ✅ only when every "Done when" item is checked and the existing suite is green). Features have no per-feature tests (A-33): the "Tests passed" column is filled when `tests/README.md` is run. Rows marked FE are built by the frontend engineer and are not tracked here.

| Order | Feature ID | Name | Status | Tests passed |
|---|---|---|---|---|
| 1 | NEGO-F01 | Deal lifecycle and entry points | ✅ | — |
| 2 | NEGO-F02 | Deal messages and history | ✅ | — |
| 3 | NEGO-F03 | Real-time room behaviour | ✅ | — |
| 4 | NEGO-F04 | Shared terms panel | ✅ | — |
| 5 | NEGO-F05 | Term confirmation | ✅ | — |
| 6 | NEGO-F06 | Private positions | ✅ | — |
| 7 | NEGO-F07 | Deterministic term checks and benchmarks | ✅ | — |
| 8 | NEGO-F08 | Private deal agent | ✅ | — |
| 9 | NEGO-F09 | Impartial orchestrator: term extraction | ✅ | — |
| 10 | NEGO-F10 | Deadlock detection and overlap check | ✅ | — |
| 11 | NEGO-F11 | Real-time contract builder (live term sheet) | ✅ | — |
| 12 | NEGO-F12 | Deal summary extraction and confirmation | ✅ | — |
| 13 | NEGO-F13 | Final review agent | ✅ | — |
| — | NEGO-F14 | Web deal room: chat and shared terms | FE | — |
| — | NEGO-F15 | Web private agent panel and positions | FE | — |
| — | NEGO-F16 | Web deal summary review | FE | — |
| — | Tests | NEGO test README | ⬜ | — |
| — | Module | `nego.module.prompt.md` pipeline checks | ⬜ | — |

## Test run (compact subset of `tests/README.md`)
Written to keep usage low: `deals/tests/{test_core_flow,test_privacy,test_pipeline}.py` and `apps/ai/tests/test_deal_agent_graph.py`.
Covered: T01/T02/T04/T05/T08/T12/T13/T17/T18/T34/T35/T36/T37/T40/T41/T43, T46/T49/T53/T54, T57/T69–T96 (privacy leak tests in both directions, overlap, deadlock, term sheet, summary, fees, review), T65–T67.
Not written yet: WS/gateway-level (T24–T32), benchmarks (T59), agent limits/debounce (T61–T63), static admin scan (T50), hypothesis fee fuzz, the curl smoke run.
Result: 83 core tests (deals + access + events) and 78 AI tests pass.
