# CrowdRaise implementation prompts

Package built 2026-12-02 06:28 UTC. Product: CrowdRaise (slug `crowdraise`).

## Reading order

1. `00-overview.md`: product summary, architecture decisions, assumptions, open questions, glossary.
2. `01-module-map.md`: every module and feature in build order, with dependencies.
3. `system-context.md`: system, container, module-dependency and contract-lifecycle diagrams.
4. `02-implementer-instructions.md`: **paste this into the Implementer LLM first**, before any feature file.
5. Module packages in build order (below).

## How to use with the Implementer

1. Create the repo and copy this package's contents into `docs/prompts/` (unzip each module zip into `docs/prompts/modules/<NN>-<code>/`).
2. Start a session with the Implementer and paste `02-implementer-instructions.md`.
3. Give it the feature prompt files one at a time, in order (`<CODE>-F01`, `F02`, …). Wait for its report and a green test run before giving the next one.
4. After the last feature of a module, give it `<code>.module.prompt.md` for the full-pipeline test.
5. Move to the next module only when the module prompt's Definition of Done is complete.

## Modules

| NN | Code | Module | Backend features (+ FE-owned) | Status | Package |
|---|---|---|---|---|---|
| 01 | PLAT | Platform Foundation | 19 (+2 FE) | ✅ prompts generated | `01-plat.zip` |
| 02 | AUTH | Authentication & Authorization | 10 (+2 FE) | ⬜ not generated | `modules/02-auth/module.md` (spec only) |
| 03 | ONBD | Profile Onboarding & User Verification | 10 (+4 FE) | ⬜ not generated | `modules/03-onbd/module.md` (spec only) |
| 04 | PITCH | Startup Pitch & Documents | 11 (+3 FE) | ⬜ not generated | `modules/04-pitch/module.md` (spec only) |
| 05 | POC | PoC Runtime & Studio | 13 (+2 FE) | ⬜ not generated | `modules/05-poc/module.md` (spec only) |
| 06 | MATCH | Matchmaking & Discovery | 6 (+2 FE) | ⬜ not generated | `modules/06-match/module.md` (spec only) |
| 07 | ADVS | Advisory Panel / Hybrid RAG | 7 (+1 FE) | ⬜ not generated | `modules/07-advs/module.md` (spec only) |
| 08 | MENT | Startup Mentorship | 4 (+1 FE) | ⬜ not generated | `modules/08-ment/module.md` (spec only) |
| 09 | NEGO | Assisted Chat Mode / Negotiation | 13 (+3 FE) | ⬜ not generated | `modules/09-nego/module.md` (spec only) |
| 10 | CNTR | Contract Core & State Machine | 8 (+1 FE) | ⬜ not generated | `modules/10-cntr/module.md` (spec only) |
| 11 | LEGAL | Legal Context Agent & E-Signature | 10 (+1 FE) | ⬜ not generated | `modules/11-legal/module.md` (spec only) |
| 12 | FUND | Ledger, Held Payments & Contract Funding | 9 (+1 FE) | ⬜ not generated | `modules/12-fund/module.md` (spec only) |
| 13 | MILE | Milestones, Releases & Founder Payouts | 10 (+1 FE) | ✅ prompts generated | `13-mile/` (architecture, features, tests) |
| 14 | DIST | P&L Reporting & Investor Distributions | 7 (+1 FE) | ✅ prompts generated | `14-dist/` (architecture, features, tests) |
| 15 | DASH | Founder & Investor Dashboards and Workspace Sync | 6 (+3 FE) | ⬜ not generated | `modules/15-dash/module.md` (spec only) |
| 16 | ASST | Investor Assistance Panel | 4 (+1 FE) | ✅ prompts generated | `16-asst/` (architecture, features, tests) |
| 17 | MKT | Agentic Marketplace | 11 (+2 FE) | ✅ prompts generated | `17-mkt/` (architecture, features, tests) |
| 18 | ADMN | Admin Panel & Dispute Resolution | 15 (+5 FE) | ✅ prompts generated | `18-admn/` (architecture, features, tests) |
| 19 | MOB | Mobile App (Flutter) | 7 (+0 FE) | ✅ prompts generated | `19-mob/` (architecture, features, tests) |

Features marked (FE) are built by the frontend engineer from the frontend spec and have no Implementer prompt file.
Status ⬜ means only the module specification (`module.md`) exists. Its feature prompt files are written with `Generate module: <code>`.
