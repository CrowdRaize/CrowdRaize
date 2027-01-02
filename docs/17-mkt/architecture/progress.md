# MKT progress

The Implementer updates this table after every feature (🟡 while working, ✅ only when every "Done when" item is checked and the existing suite is green). Features have no per-feature tests (A-33): the "Tests passed" column is filled when `tests/README.md` is run. The web screens (F11, F12) have no feature file; see "Web screens as built" in `mkt-module.md`.

| Order | Feature ID | Name | Status | Tests passed |
|---|---|---|---|---|
| 1 | MKT-F01 | Seller listings and agent definitions | 🟡 built; whole suite not green for reasons outside MKT | T01–T09 (107 tests) |
| 2 | MKT-F02 | Admin listing review and moderation | 🟡 built; whole suite not green for reasons outside MKT | T10–T14 (32 tests) |
| 3 | MKT-F03 | Browse, search, filter and detail | 🟡 built; whole suite not green for reasons outside MKT | T15–T20 |
| 4 | MKT-F04 | Purchase and My agents | 🟡 built; whole suite not green for reasons outside MKT | T21–T32 |
| 5 | MKT-F05 | Portable delivery | 🟡 built; whole suite not green for reasons outside MKT | T33–T36 |
| 6 | MKT-F06 | Prepaid credits | 🟡 built; whole suite not green for reasons outside MKT | T37–T46 |
| 7 | MKT-F07 | Hosted agent runs and per-run fees | 🟡 built; whole suite not green for reasons outside MKT | T47–T60 |
| 8 | MKT-F08 | Reviews | 🟡 built; whole suite not green for reasons outside MKT | T61–T66 |
| 9 | MKT-F09 | Seller earnings and payouts | 🟡 built; whole suite not green for reasons outside MKT | T67–T75 |
| 10 | MKT-F10 | Marketplace refunds | 🟡 built; whole suite not green for reasons outside MKT | T76–T83 |
| — | MKT-F11 | Web marketplace and buyer screens | 🟡 built | `marketplace.test.tsx` |
| — | MKT-F12 | Web seller console and admin review | 🟡 built | `marketplace.test.tsx` |
| 11 | MKT-F13 | Purchase disputes and review moderation hooks | 🟡 built; whole suite not green for reasons outside MKT | T84–T92 |
| — | Tests | MKT test README | 🟡 written with each feature | T01–T98; see "Checks of F03 to F13" |
| — | Module | `mkt.module.prompt.md` pipeline checks | ⬜ | — |
