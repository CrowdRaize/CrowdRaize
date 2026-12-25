# PITCH progress

The Implementer updates this table after every feature (🟡 while working, ✅ only when every "Done when" item is checked and the existing suite is green). Features have no per-feature tests (A-33): the "Tests passed" column is filled when the test README is run. Rows marked FE are built by the frontend engineer and are not tracked here.

| Order | Feature ID | Name | Status | Tests passed |
|---|---|---|---|---|
| 1 | PITCH-F01 | Startup CRUD and visibility | ✅ | — |
| 2 | PITCH-F02 | Conversational pitch engine | ✅ | — |
| 3 | PITCH-F03 | Project context file | ✅ | — |
| 4 | PITCH-F04 | Artifact framework and jobs | ✅ | — |
| 5 | PITCH-F05 | Feasibility report (content + PDF) | ✅ | — |
| 6 | PITCH-F06 | Pitch deck (content + PPTX) | ✅ | — |
| 7 | PITCH-F07 | Proposal and executive summary (PDF) | ✅ | — |
| 8 | PITCH-F08 | Publish startup and public pitch API | ✅ | — |
| — | PITCH-F09 | Web startup editor and pitch chat | FE | — |
| — | PITCH-F10 | Web generation status and documents | FE | — |
| — | PITCH-F11 | Web pitch detail page | FE | — |
| 9 | PITCH-F12 | Gold examples and document quality checker | ✅ | — |
| 10 | PITCH-F13 | Regression set and QA gate | ✅ | — |
| 11 | PITCH-F14 | Issuer details and Form D tracking | ✅ | — |
| — | Tests | `tests/README.md` (PITCH-T01 … PITCH-T94) | 🟡 | 90 of 94 IDs written, all passing (core 870, ai 70, realtime 44 across the repo); T38, T50, T57, T69 not written, see README section 10 |
| — | Module | `pitch.module.prompt.md` pipeline checks | ⬜ | — |
