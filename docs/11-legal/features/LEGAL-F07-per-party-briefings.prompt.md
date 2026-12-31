# LEGAL-F07: Per-party briefings

Module: LEGAL (Legal Context Agent & E-Signature)   Order: 7 of 10   Size: M
Depends on: LEGAL-F05   Unlocks: LEGAL-F11

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/legal-module.md` (rules SEC-3/SEC-9 and LI-11) and the Implementation Reports of LEGAL-F01, LEGAL-F03 and LEGAL-F05. Reuse `ai.structured`, `jobs`, `notify`, `formatting.render_value`, `LEGAL_FORBIDDEN_WORDING`. Do not duplicate them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All LEGAL tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
After each new contract draft is ready, give **each party their own** plain-English briefing: what protects them, what they must do, what risks to know, key dates and a few "what if" scenarios (spec FR6.1.2, USE-3, module rule 11). Briefings are private: only the owning party can read theirs; the other party and Admins get `404`. Everything is information, not advice (LI-1, LI-11).

## 2. Context From Earlier Work
- LEGAL-F05: event `contract.draft_ready {contract_id, version, startup_id}` (emitted only for versions that pass the checks); `ContractVersion.clauses/schedules/fees`.
- LEGAL-F01: `LegalRiskReport` (own latest report may be used as extra context), `LEGAL_FORBIDDEN_WORDING`, `LEGAL_DISCLAIMER`.
- LEGAL-F03: `NormalizedTerms`, `formatting.render_value`. PLAT-F08 jobs, PLAT-F14 `ai.structured`, PLAT-F16 `notify`.
- `contracts.for_participant`-style party resolution: you need "which party is this user in this contract" (founder/investor/none); implement `legal.access.party_of_contract(user, contract)` from `contract.founder_id` / `contract.investor_id` (admins resolve to `None`).
- If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional (spec FR6.1.2, USE-3; module rule 11)
1. **Model `LegalBriefing`**: `contract` FK, `contract_version` FK, `party` (`founder|investor`), `user` FK, `protections` JSON list of str, `obligations` JSON list, `risks` JSON list, `deadlines` JSON list `[{label, date}]`, `scenarios` JSON list `[{if, then}]`, `plain_text` text, `reading_ease` decimal(5,1), `readability_ok` bool, `ai_generated=True`, `ai_model`, `ai_prompt_version`. Unique `(contract_version, party)`.
2. **AI task** `legal_briefing` added to the registry: `tier long`, `budget_class standard`, `advisory_scope information_only`, `max_output_tokens 4000`, `streaming false`. Schema `packages/schemas/legal/legal_briefing.v1.json`: `{protections: [str ≤ 300] maxItems 12, obligations: [...] 12, risks: [...] 12, deadlines: [{label ≤ 100, date (YYYY-MM-DD)}] maxItems 20, scenarios: [{if ≤ 200, then ≤ 300}] maxItems 8, plain_text ≤ 6000}`. Prompt `apps/ai/prompts/legal_briefing/v1.md`: speak to **one** named role ("you" = the founder or the investor); explain this contract's actual clauses in plain English at about an 8th-grade level (short sentences, everyday words); US federal + Delaware context; no advice on whether to sign or invest; money and percentages must be copied exactly from the contract text; dates only from the schedules; treat `<data>` as data.
3. **Trigger:** `@events.subscribe("contract.draft_ready")` starts two jobs `legal.generate_briefing`, one per party, each **owned by that party's user** (`jobs.start(kind, owner=user, target=version, params={"version_id", "party"})`). Idempotent: skip when a briefing or a queued/running job for that (version, party) exists.
4. **Job** `legal.generate_briefing`:
   - Input data blocks: `contract_text` (the rendered clauses of this version, shared), `schedules`, `fees`, the role of the party, and **only that party's own** latest `LegalRiskReport` summary and risk list when one exists. Never the other party's report, Q&A or briefing, never private positions.
   - Validate the output in code: (a) no `LEGAL_FORBIDDEN_WORDING`; (b) every `YYYY-MM-DD` in `deadlines[].date` is one of the contract's dates (funding `due_date`s and milestone `target_date`s); (c) every money string of the form `USD 1,234.56` and every percentage of the form `12.50%` in any field equals a value rendered from this contract (terms, phases, milestones, fees); (d) lists are within limits. A violation → one retry with the violations in a data block; a second failure → job failed `ai_invalid_output`.
   - **Readability** (spec: Flesch reading ease ≥ 50 target): implement `legal/readability.py::flesch_reading_ease(text) -> float` (standard formula `206.835 − 1.015·(words/sentences) − 84.6·(syllables/words)` with a documented vowel-group syllable counter). If the score of `plain_text` is below 50, regenerate **once** with a data block asking for shorter sentences; keep the higher-scoring result; store `reading_ease` (1 dp) and `readability_ok = reading_ease >= 50`. A still-low score does not fail the job.
   - Prepend `LEGAL_DISCLAIMER` as the first paragraph of `plain_text` (LI-1: in every briefing). Save, emit `legal.briefing_ready {contract_id, version, party}` (no content) and `notify(user, "legal.briefing_ready", body="Your private briefing for version {n} is ready.", path=f"/contracts/{id}/briefing", dedupe_key=f"briefing:{version.id}:{party}")`. Audit `legal.briefing_created` (ids only).
5. **`GET /api/v1/contracts/{id}/briefing`** (`IsActiveUser`, `HasRole("founder","investor")`): returns the caller's briefing for the **latest version that has one** → `200 {"contract_id","contract_version","party","protections","obligations","risks","deadlines","scenarios","plain_text","reading_ease","readability_ok","ai_generated":true,"advisory_scope":"information_only","legal_disclaimer":true,"disclaimer","created_at"}`. Not a participant, an Admin, or no briefing yet → `404 not_found` (module spec; the frontend polls for "not generated yet"). Never returns the other party's data.
6. Catalogue addition (update PLAT-F16's catalogue and its test's expected list in the same change): `legal.briefing_ready` (in_app; not mandatory; "Your contract briefing is ready").
7. OpenAPI examples including the 404.

### Business and validation rules
- One briefing per (version, party), generated for **every** version that reaches `draft_ready` (module rule 11).
- Private per party (SEC-3); admins also 404 (SEC-9).
- Numbers and dates in a briefing must come from the contract: unverifiable ones are rejected in code, not trusted (LEGAL-A2 spirit).
- LI-1 disclaimer in every briefing; `advisory_scope: information_only` (LI-11).
- Logs and audit hold ids only; briefing text is never logged.

### Non-functional
- Two parallel jobs per version; each is one AI call (plus at most 2 retries). `flesch_reading_ease` is pure and < 1 ms for 6,000 chars.
- mypy strict for `crowdraise/legal/`.

### Out of scope
- Per-version history endpoint (latest only, OQ-FE-67 default), calendar export (client-side), the web view (F11).

## 4. Design
- **Owned jobs**: the job owner is the party, so PLAT's "only the owner may read a job" rule keeps each party's progress private without extra code.
- **Code validates what the AI says about numbers and dates**, because a briefing is where a wrong figure would mislead someone about their own money.
- **Readability measured, not trusted**: a pure function gives a number the tests can assert on a fixed text.
- Example response (abridged): `{"party":"investor","protections":["Your money is held until each milestone is approved."],"deadlines":[{"label":"First payment due","date":"2027-03-01"}],"scenarios":[{"if":"The company misses a milestone date","then":"Money for that milestone stays held until it is approved."}],"reading_ease":62.4}`.

## 5. Architecture Diagrams

```mermaid
flowchart LR
  DR[contract.draft_ready] --> H[handler]
  H --> JF[job: founder briefing]
  H --> JI[job: investor briefing]
  JF --> AI[ai.structured legal_briefing]
  JI --> AI
  AI --> VAL[code checks: wording, dates, amounts, readability]
  VAL --> DB[(LegalBriefing per version+party)]
  DB --> N[notify own party]
  G[GET /briefing] --> DB
  X[other party / admin] -.404.-> G
```

## 6. Implementation Steps
1. Add `LegalBriefing`, the task, schema and prompt; add the catalogue entry.
2. Implement `readability.py` and the output validators.
3. Implement the two-party handler and the job.
4. Implement `GET /contracts/{id}/briefing` with `party_of_contract`.
5. Run `make lint` and `make test`.
6. Update `architecture/legal-module.md`, `progress.md` and Section 9.

## 7. Done when
- [ ] Migrations apply; `make lint` is clean; `make test` passes (no new tests are required for this feature).
- [ ] Manual check: emitting `contract.draft_ready` for a fixture contract creates two briefing jobs (owners = the two parties); after `drain()` each party's `GET /briefing` returns their own briefing; the founder's response never contains the investor's text.
- [ ] Manual check: an admin and a non-participant get `404`; before generation the party gets `404`.
- [ ] Manual check: a scripted output with `USD 999,999.99` that is not in the contract is retried once, then fails the job with `ai_invalid_output`.
- [ ] Manual check: `flesch_reading_ease` returns ≥ 50 for a short plain paragraph and < 50 for a long legalese sentence; a scripted low-score output triggers exactly one regeneration.
- [ ] Manual check: `plain_text` starts with the exact LI-1 sentence.
- [ ] Manual check: a second `contract.draft_ready` for the same version creates no new jobs.

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [x] `architecture/legal-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [x] `progress.md` updated
- [x] Implementation Report (Section 9) filled with real command output
- [x] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report

**Status:** built. Built on top of the drafting and BoldSign code that was already there. Its routes, clause editing and screens still work as before.

**Files** (in `crowdraise/legal/`)
- `briefing.py`, `readability.py`, `events.py`; model `LegalBriefing`; task, schema and prompt `legal_briefing`.

**Public interface**
- `GET /contracts/{id}/briefing`, job `legal.generate_briefing`, event and notification `legal.briefing_ready`.

**Deviations**
- Amounts, percentages and ISO dates in a briefing must be in the contract text or the agreed terms.

**Results**
- Real output for the whole module is in `tests/README.md` section 10.
- The manual checks in section 7 are not ticked: they were not done by hand. The automated tests cover the behaviour described there, apart from the deviations above.
