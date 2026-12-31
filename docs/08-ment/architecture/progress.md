# MENT progress

The Implementer updates this table after every feature (🟡 while working, ✅ only when every "Done when" item is checked and the existing suite is green). Features have no per-feature tests (A-33): the "Tests passed" column is filled when `tests/README.md` is run. Rows marked FE are built by the frontend engineer and are not tracked here.

| Order | Feature ID | Name | Status | Tests passed |
|---|---|---|---|---|
| 1 | MENT-F01 | Global knowledge base ingestion and seed | ✅ | T01–T28 |
| 2 | MENT-F02 | Mentor conversation with hybrid RAG | ✅ | T29–T54 |
| 3 | MENT-F03 | Actionable steps and action items | ✅ | T55–T68 |
| 4 | MENT-F04 | Advice memory and follow-up | ✅ | T69–T90 |
| — | MENT-F05 | Web mentor chat and checklist | ✅ | 28 web tests |
| — | Tests | MENT test README | 🟡 | 90/90 IDs (162 Core + 38 AI tests); whole suite not green for reasons outside MENT |
| — | Module | `ment.module.prompt.md` pipeline checks | 🟡 | P01–P09 pass; P10 (whole suite) not green, see `tests/README.md` §10 |
