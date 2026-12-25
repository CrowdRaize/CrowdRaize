# FUND progress

The Implementer updates this table after every feature (🟡 while working, ✅ only when every "Done when" item is checked and the existing suite is green). Features have no per-feature tests (A-33): the "Tests passed" column is filled when `tests/README.md` is run. Rows marked FE are built by the frontend engineer and are not tracked here.

| Order | Feature ID | Name | Status | Tests passed |
|---|---|---|---|---|
| 1 | FUND-F01 | Double-entry ledger core | ✅ | 9/9 (T01–T09) |
| 2 | FUND-F02 | Payment provider interface and fake | ✅ | 7/7 (T10–T16) |
| 3 | FUND-F03 | Per-contract held payment | ✅ | 5/5 (T17–T21) |
| 4 | FUND-F04 | Funding phases and ACH payment requests | ✅ | 13/13 (T22–T34) |
| 5 | FUND-F05 | Payment webhooks and funding transitions | ✅ | 10/10 (T35–T44) |
| 6 | FUND-F06 | Investment platform fee | ✅ | 5/5 (T45–T49) |
| 7 | FUND-F07 | Treasury moves, ACH returns and unmatched payments | ✅ | 6/6 (T50–T55) |
| 8 | FUND-F08 | Phase reminders and overdue default | ✅ | 8/8 (T56–T63) |
| 9 | FUND-F09 | Refunds | ✅ | 10/10 (T64–T73) |
| — | FUND-F10 | Web funding panel | FE | — |
| — | Tests | FUND test README | ✅ | 74/74 IDs (88 tests, incl. FUND-T74) |
| — | Module | `fund.module.prompt.md` pipeline checks | ✅ | P01–P11 (P01–P10 10/10; P11 whole suite, environment-only failures only); FUND-T74 added |
