# POC progress

The Implementer updates this table after every feature (🟡 while working, ✅ only when every "Done when" item is checked and the existing suite is green). From AUTH on, features have no per-feature tests (A-33): the "Tests passed" column is filled when the test README is run. Rows marked FE are built by the frontend engineer and are not tracked here.

| Order | Feature ID | Name | Status | Tests passed |
|---|---|---|---|---|
| 1 | POC-F01 | PoC spec schema, validator and safety check | ✅ | 9/9 (T01–T09) |
| 2 | POC-F02 | Product-type templates | ✅ | 4/4 (T10–T13) |
| 3 | POC-F03 | Startup team members | ✅ | 6/6 (T14–T19) |
| 4 | POC-F04 | Spec generation with cache | ✅ | 9/9 (T20–T28) |
| 5 | POC-F05 | Versions, undo and rollback | ✅ | 5/5 (T29–T33) |
| 6 | POC-F06 | Runtime API and per-visitor sandbox | ✅ | 15/15 (T53–T67) |
| — | POC-F07 | Web generic PoC runtime renderer | FE | — |
| 7 | POC-F08 | Visual edits | ✅ | 6/6 (T34–T39) |
| 8 | POC-F09 | Patch-only AI chat edits | ✅ | 6/6 (T40–T45) |
| 9 | POC-F10 | Publish, unpublish, takedown and expiry | ✅ | 11/11 (T68–T78) |
| 10 | POC-F11 | Quotas, usage meter and credit slot | ✅ | 7/7 (T46–T52) |
| 11 | POC-F12 | Upgrade tier behind a flag | ✅ | 8/8 (T79–T86) |
| — | POC-F13 | Web PoC Studio | FE | — |
| — | POC-F14 | Web team members and pitch-page embed | FE | — |
| 12 | POC-F15 | PoC spec checker and fit check | ✅ | 12/12 (T87–T98) |
| — | Tests | `tests/README.md` (POC-T01 … POC-T98) | ✅ | 98/98 |
| — | Module | `poc.module.prompt.md` pipeline checks | ✅ | 13/13 (P01–P13) |
