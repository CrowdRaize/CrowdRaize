# DASH progress

The Implementer updates this table after every feature (🟡 while working, ✅ only when every "Done when" item is checked and the existing suite is green). Features have no per-feature tests (A-33): the "Tests passed" column is filled when `tests/README.md` is run. Rows marked FE are built by the frontend engineer and are not tracked here.

| Order | Feature ID | Name | Status | Tests passed |
|---|---|---|---|---|
| 1 | DASH-F01 | Founder dashboard API | ✅ | Core tests pass (dashboards + integrations suites) |
| 2 | DASH-F02 | Investor dashboard API | ✅ | Core tests pass (dashboards + integrations suites) |
| 3 | DASH-F03 | Jira and Notion OAuth connections | ✅ | Core tests pass (dashboards + integrations suites) |
| 4 | DASH-F04 | MCP sync and progress snapshots | ✅ | Core + AI service tests pass; live MCP formats unverified |
| 5 | DASH-F05 | Progress API, live refresh and health indicator | ✅ | Core tests pass (dashboards + integrations suites) |
| 6 | DASH-F06 | Dashboard real-time wiring | ✅ | Core tests pass (dashboards + integrations suites) |
| — | DASH-F07 | Web founder dashboard | FE | — |
| — | DASH-F08 | Web investor dashboard and progress panels | FE | — |
| — | DASH-F09 | Web integrations settings | FE | — |
| — | Tests | DASH test README | ⬜ | — |
| — | Module | `dash.module.prompt.md` pipeline checks | ⬜ | — |
