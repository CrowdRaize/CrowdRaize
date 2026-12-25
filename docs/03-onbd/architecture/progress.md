# ONBD progress

The Implementer updates this table after every feature (🟡 while working, ✅ only when every "Done when" item is checked and the existing suite is green). From AUTH on, features have no per-feature tests (A-33): the "Tests passed" column is filled when the test README is run. Rows marked FE are built by the frontend engineer and are not tracked here.

| Order | Feature ID | Name | Status | Tests passed |
|---|---|---|---|---|
| 1 | ONBD-F01 | Role profiles and completeness | ✅ | see report |
| 2 | ONBD-F02 | Onboarding wizard state and status transitions | ✅ | see report |
| 3 | ONBD-F03 | AI onboarding interview | ✅ | see report |
| 4 | ONBD-F04 | CV upload and field extraction | ✅ | see report |
| 5 | ONBD-F05 | Investor preferences and change events | ✅ | see report |
| 6 | ONBD-F06 | Identity verification submission and auto-checks | ✅ | see report |
| 7 | ONBD-F07 | Admin verification console API | ✅ | see report |
| 8 | ONBD-F08 | US eligibility guard | ✅ | see report |
| — | ONBD-F09 | Web onboarding wizard and CV review | FE | — |
| — | ONBD-F10 | Web AI interview and identity upload | FE | — |
| — | ONBD-F11 | Web admin verification console | FE | — |
| 9 | ONBD-F12 | KYC image retention and deletion | ✅ | see report |
| 10 | ONBD-F13 | Accredited-investor verification | ✅ | see report |
| — | ONBD-F14 | Web accreditation flow | FE | — |
| — | Tests | `tests/README.md` (ONBD-T01 … ONBD-T78) | 🟡 | 78 of 78 passing; smoke run done |
| — | Module | `onbd.module.prompt.md` pipeline checks | ⬜ | — |
