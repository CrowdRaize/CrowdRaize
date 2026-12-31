# MILE progress

The Implementer updates this table after every feature (🟡 while working, ✅ only when every "Done when" item is checked and the existing suite is green). Features have no per-feature tests (A-33): the "Tests passed" column is filled when `tests/README.md` is run. Rows marked FE are built by the frontend engineer and are not tracked here.

| Order | Feature ID | Name | Status | Tests passed |
|---|---|---|---|---|
| 1 | MILE-F01 | Milestones from the signed contract | ✅ | — (T01–T04) |
| 2 | MILE-F02 | Milestone evidence submission | ✅ | — (T05–T11) |
| 3 | MILE-F03 | Approval, rejection and escalation | ✅ | — (T12–T20) |
| 4 | MILE-F04 | Founder payout onboarding | ✅ | — (T21–T25) |
| 5 | MILE-F05 | Release execution with authorization | ✅ | — (T26–T40) |
| 6 | MILE-F06 | Milestone reminders and overdue flags | ✅ | — (T41–T45) |
| 7 | MILE-F07 | Contract completion | ✅ | — (T46–T50) |
| 8 | MILE-F08 | Contract statement | ✅ | — (T51–T55) |
| — | MILE-F09 | Web milestones panel and statement | ✅ | `apps/web/src/features/milestones/milestones.test.tsx` (23); browser run on the local stack with fake payments |
| 9 | MILE-F10 | Milestone and release dispute subjects and outcomes | ✅ | — (T56–T66) |
| 10 | MILE-F11 | Payout account changes and release hold | ✅ | — (T67–T73) |
| — | Tests | MILE test README | ✅ | 73/73 IDs (80 tests); 4 defects fixed (F03 ×2, F05, F06) |
| — | Module | `mile.module.prompt.md` pipeline checks | ✅ | P01–P10 (P01–P09 9/9; P10 whole suite, environment-only failures only) |
