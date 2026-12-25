# CNTR progress

The Implementer updates this table after every feature (🟡 while working, ✅ only when every "Done when" item is checked and the existing suite is green). From F05 onward, focused tests run with each feature. Rows marked FE are built by the frontend engineer and are not tracked here.

| Order | Feature ID | Name | Status | Tests passed |
|---|---|---|---|---|
| 1 | CNTR-F01 | Contract entity and creation from a confirmed summary | ✅ | contracts suite 11 passed; full Core run: no regressions |
| 2 | CNTR-F02 | State machine transition engine | ✅ | contracts suite 11 passed; full Core run: no regressions |
| 3 | CNTR-F03 | Dashboard real-time channel and reconcile | ✅ | contracts suite 11 passed; full Core run: no regressions |
| 4 | CNTR-F04 | Cooling-off timer | ✅ | contracts suite 11 passed; full Core run: no regressions |
| 5 | CNTR-F05 | Dispute record, subject registry, raise and freeze | ✅ | 3 focused, 1052 Core |
| 6 | CNTR-F06 | Termination and draft cancellation | ✅ | 3 focused, 1055 Core |
| 7 | CNTR-F07 | Release eligibility and authorization tokens | ✅ | 3 focused, 1058 Core |
| 8 | CNTR-F09 | Contract holds and suspension freeze | ✅ | 3 focused, 1061 Core |
| — | CNTR-F08 | Web contracts list and detail | FE | — |
| — | Tests | CNTR test README | 🟡 | HTTP and gateway smoke passed. T01–T120 inventory pending. |
| — | Module | `cntr.module.prompt.md` pipeline checks | 🟡 | 33 Contracts tests passed. P08 audit rule unresolved. |
