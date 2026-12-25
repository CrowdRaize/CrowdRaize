# MATCH progress

The Implementer updates this table after every feature (🟡 while working, ✅ only when every "Done when" item is checked and the existing suite is green). Features have no per-feature tests (A-33): the "Tests passed" column is filled when `tests/README.md` is run. Rows marked FE are built by the frontend engineer and are not tracked here.

| Order | Feature ID | Name | Status | Tests passed |
|---|---|---|---|---|
| 1 | MATCH-F01 | Weighted scoring engine | ✅ | 28 (T01–T17) |
| 2 | MATCH-F02 | Score persistence and async recompute | ✅ | 14 (T18–T34) |
| 3 | MATCH-F03 | Matching preferences API | ✅ | 4 (T35–T38) |
| 4 | MATCH-F04 | Ranked discovery feed | ✅ | 8 (T39–T49) |
| 5 | MATCH-F05 | Search, filters and sort | ✅ | 6 (T50–T57) |
| 6 | MATCH-F06 | Score detail endpoint | ✅ | 4 (T58–T61) |
| — | MATCH-F07 | Web discovery marketplace | FE | — |
| — | MATCH-F08 | Web landing page | FE | — |
| — | Tests | MATCH test README | ✅ | 74 passed |
| — | Module | `match.module.prompt.md` pipeline checks | ✅ | 7 passed |
