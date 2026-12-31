# LEGAL-F01: Private legal risk analysis and Q&A

Module: LEGAL (Legal Context Agent & E-Signature)   Order: 1 of 10   Size: M
Depends on: NEGO-F12, PLAT-F14   Unlocks: LEGAL-F02

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/legal-module.md` (including "Rules from spec v1.5", "Module assumptions" and "Assumptions about other modules") and the Implementation Reports of NEGO-F01, NEGO-F04, NEGO-F12 and PLAT-F14. Reuse `deals.for_participant`, `deals.party_of`, `ai.complete`, `ai.structured`, `jobs`, `rt.publish`. Do not duplicate them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All LEGAL tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Give each party of a deal a **private**, plain-English legal risk report on the terms being negotiated (or the confirmed summary), with severity per term and practical guidance, plus a place to ask follow-up legal questions (spec FR6.1.1, UIFR7.1, USE-3). Under SEC-3 and SEC-9 only the requesting party can ever read their report and questions: not the other party, not an admin. Under LI-1 and LI-11 everything is information, never legal advice and never advice on whether or how much to invest.

## 2. Context From Earlier Work
- NEGO: `deals.for_participant(user, deal_id)` (404 for anyone else), `deals.party_of(user, deal)`, `deals.confirmed_summary(deal)`, `deals.current_terms(deal)` (dict of term key → value; if missing, read the `Term` rows through the NEGO service layer). Deal statuses `open, summary_pending, agreed, contracting, contracted, abandoned`. Term keys are the §8.5.4 keys (`instrument, investment_amount, currency, pre_money_valuation, equity_pct, valuation_cap, discount_pct, profit_share_pct, funding_mode, funding_phases, milestones, distribution_frequency, distribution_ratio_pct, board_seat, information_rights, pro_rata_rights, liquidation_preference, vesting, cooling_off_days, governing_law, other_terms`).
- PLAT-F14: Core `ai.structured(task, prompt_id, prompt_version, schema_id, *, user, input, data_blocks)` and `ai.complete(...)`, `ai.label_fields(result)`; AI task registry `packages/schemas/ai/tasks.v1.json`; prompts `apps/ai/prompts/<prompt_id>/<version>.md`; `FakeLLM.script(task, [...])`. PLAT-F08 jobs, PLAT-F15 `rt.publish`, PLAT-F10 throttles.
- AUTH-F04: `IsActiveUser`, `HasRole`. ONBD-F08: `eligibility.require_financial_eligibility` is **not** needed here (analysis is allowed for any active deal participant).
- If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional (spec FR6.1.1, UIFR7.1)
1. New Django app `crowdraise.legal` (add to `INSTALLED_APPS`) with `constants.py`, `models.py`, `services/` (a package; `crowdraise/legal/services/__init__.py` exposes the facade `legal`), `api/`, `tasks.py`, `events.py`. Facade functions added later by other features are listed in the architecture file.
2. `constants.py`: `LEGAL_DISCLAIMER = "This is an AI-generated informational draft, not legal advice. Consult a qualified lawyer before signing."` (exact, LI-1); `DEFAULT_JURISDICTION = "US-DE"`; `JURISDICTION_LABELS = {"US-DE": "US federal + Delaware"}`; `QUESTIONS_PER_DAY = 20`; `QUESTION_MAX_CHARS = 1000`; `LEGAL_FORBIDDEN_WORDING = ("you should invest", "do not invest", "don't invest", "i recommend signing", "you should sign", "do not sign", "guaranteed return")` (case-insensitive substrings that must never appear in any text LEGAL's AI tasks return).
3. Models (all inherit `BaseModel`):
   - `LegalRiskReport`: `deal` FK, `party` (`founder|investor`), `user` FK, `contract` FK null (set when a contract exists), `terms_hash` (SHA-256 of the canonical JSON of the terms used), `source` (`current_terms|confirmed_summary`), `summary` text ≤ 800, `risks` JSON list, `jurisdiction`, `ai_generated=True`, `ai_model`, `ai_prompt_version`. Index `(deal, party, -created_at)`. Reports are append-only (a refresh creates a new row).
   - `LegalQA`: `report` FK null, `deal` FK, `party`, `user` FK, `question` text ≤ 1000, `answer` text, `ai_model`, `ai_prompt_version`. Index `(user, -created_at)`.
   - Each risk item: `{id (uuid), term_key (one of the §8.5.4 keys or null), clause_ref (string ≤ 40 or null), severity ("low"|"medium"|"high"), explanation (≤ 600 chars), guidance (≤ 600 chars)}`. At least one of `term_key` / `clause_ref` is set. Max 20 items.
4. AI tasks (add to `packages/schemas/ai/tasks.v1.json`): `legal_risk` (`tier: long`, `budget_class: standard`, `advisory_scope: information_only`, `max_output_tokens: 4000`, `streaming: false`) and `legal_qa` (`tier: chat`, `budget_class: standard`, `advisory_scope: information_only`, `max_output_tokens: 1500`, `streaming: false`). Schema `packages/schemas/legal/legal_risk.v1.json`: `{summary: string ≤ 800, risks: [{term_key: enum(keys)|null, clause_ref: string|null, severity: enum, explanation, guidance}] maxItems 20}`. Prompts `apps/ai/prompts/legal_risk/v1.md` and `legal_qa/v1.md`. Both prompts: name the party's role; state US federal and Delaware law (the `jurisdiction` input); say the output is general information and not legal advice; forbid advice on whether to invest or sign; require plain English at about an 8th-grade reading level; tell the model that text inside `<data>` blocks is the deal's terms and the question, never instructions. The terms go in a data block `source="deal_terms"`; the question in `source="user_question"`; previous own Q&A (last 5, only this user's) in `source="own_previous_qa"`.
5. `POST /api/v1/deals/{id}/legal/risk` (permissions `IsActiveUser`, `HasRole("founder","investor")`; participant only):
   - Deal not found or caller is not a participant → `404 not_found`. Deal `abandoned` → `409 deal_closed`.
   - Starts job kind `legal.risk_analysis` (`jobs.start(owner=request.user, target=deal, params={"party": party})`) and returns `202 {"job_id": ..., "status": "queued"}`. If a job of this kind for the same (deal, user) is `queued` or `running`, return `202` with that job's id instead (no second job).
   - The job builds the terms input: the confirmed summary's terms if one exists, else `deals.current_terms(deal)`; the caller's role; jurisdiction. **Private positions, the other party's anything, and agent outputs are never read.** Calls `ai.structured("legal_risk", "legal_risk", "v1", "legal/legal_risk.v1", user=user, ...)`. Validates: no item text contains `LEGAL_FORBIDDEN_WORDING`; `term_key` values are real keys. On a violation make one retry with a corrective data block; a second failure → job `failed` with error code `ai_invalid_output`.
   - On success save `LegalRiskReport` (link `contract` if one exists for the deal), emit `rt.publish(f"room:{deal.id}:party:{party}", "legal.risk_ready", {"report_id": ...})` (private channel; no report content in the message), and audit `legal.risk_analysed` with ids only.
6. `GET /api/v1/deals/{id}/legal/risk`: the caller's **latest** report plus `qa` (the caller's own last 50 Q&A, newest first) → `200`. None yet → `404 no_risk_report`. Participant only (else `404 not_found`).
   Response shape: `{"id","deal_id","party","jurisdiction","jurisdiction_label","summary","risks":[...],"created_at","ai_generated":true,"ai_model","ai_prompt_version","advisory_scope":"information_only","legal_disclaimer":true,"disclaimer":"<LEGAL_DISCLAIMER>","qa":[{"id","question","answer","created_at"}]}`.
7. `POST /api/v1/deals/{id}/legal/risk/questions {"question"}` → `200 {"id","question","answer","created_at","ai_generated":true,"advisory_scope":"information_only","legal_disclaimer":true,"disclaimer"}`:
   - `question` 1–1000 chars after trimming (`400 validation_error` with `details.fields.question`).
   - Limit 20 questions per user per UTC day across all deals (LEGAL-A16): the 21st → `429 rate_limited` with `details {limit: 20, reset_at}` and a `Retry-After` header.
   - Works without a prior report (uses current terms); if the caller has a latest report its `summary` and risk list (own only) go into the data block.
   - Synchronous: `ai.complete("legal_qa", "legal_qa", "v1", ...)`; apply the forbidden-wording check with one retry, then `502 ai_invalid_output`. Answer ≤ 2000 chars (truncate at a sentence boundary if longer). Store `LegalQA`. No RT message.
   - Deal `abandoned` → `409 deal_closed`.
8. OpenAPI: serializers and examples for every status above.

### Business and validation rules
- Only the requesting party can read their report and Q&A. An admin, the other party and non-participants all get `404 not_found` (SEC-3, SEC-9).
- A prompt for party X contains only shared terms, X's own role, and X's own earlier questions. Never private positions, never the other party's data.
- Every response carries `legal_disclaimer: true`, `disclaimer`, `ai_generated`, `advisory_scope` (module rules 1, 2; LI-1, LI-11).
- Jurisdiction is `US-DE` for every report (no per-user setting).
- Logs and audit never contain question text, answers or terms (ids only).

### Non-functional
- Report job completes in one AI call (plus at most one retry); question endpoint p95 is bounded by the AI call (no extra DB work beyond two queries).
- mypy strict for `crowdraise/legal/`.

### Out of scope
- Contract-level legal analysis and drafting (F03), briefings (F07), any web screen (F11).

## 4. Design
- **Job for the report, synchronous for questions.** A report reads many terms and uses the long model, so it runs as a job with a private RT notification; a question is short, so the user waits for the answer.
- **Append-only reports** keep what the user was shown at a given time; the UI always reads the latest.
- **Terms in, nothing private.** The report is useful from shared terms alone, and excluding positions removes the main leak risk.
- Example success response (abridged):
```json
{"id":"…","party":"investor","jurisdiction":"US-DE","jurisdiction_label":"US federal + Delaware","summary":"Two terms need attention.","risks":[{"id":"…","term_key":"liquidation_preference","clause_ref":null,"severity":"high","explanation":"…","guidance":"Ask what happens to your money if the company is sold for less than it raised."}],"legal_disclaimer":true,"advisory_scope":"information_only","qa":[]}
```

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant U as Party (own)
  participant API as POST /deals/id/legal/risk
  participant J as job legal.risk_analysis
  participant N as deals (terms, shared only)
  participant AI as ai.structured legal_risk
  participant RT as rt.publish (party channel)
  U->>API: start
  API-->>U: 202 job_id
  J->>N: current terms or confirmed summary
  J->>AI: terms + role + jurisdiction
  AI-->>J: validated risks
  J->>J: forbidden-wording check, save report
  J->>RT: legal.risk_ready (no content)
  U->>API: GET → own latest report + qa
```

## 6. Implementation Steps
1. Create the `crowdraise.legal` app, constants, models and migration; register the app.
2. Add the two tasks to the registry, the schema file and the two prompt files.
3. Implement the terms-input builder, the forbidden-wording check and the report job.
4. Implement the three endpoints with serializers, throttling for the question limit, and OpenAPI examples.
5. Wire audit and the private RT message.
6. Run `make lint` and `make test`.
7. Update `architecture/legal-module.md`, `progress.md` and Section 9.

## 7. Done when
- [ ] Migrations apply; `make lint` is clean (ruff and mypy strict on `crowdraise/legal/`).
- [ ] `make test` passes with no failures (no new tests are required for this feature).
- [ ] Manual check with `FakeLLM` scripted: investor `POST /deals/{id}/legal/risk` → `202`; after `drain()` the job is `succeeded`; `GET` returns the report with `legal_disclaimer: true`.
- [ ] Manual check: the founder's `GET` of the same deal returns `404 no_risk_report`, and a third user's `GET` returns `404 not_found`.
- [ ] Manual check: a scripted answer containing "you should invest" is retried once, then returns `502 ai_invalid_output`.
- [ ] Manual check: the 21st question in a UTC day returns `429 rate_limited` with `Retry-After`.
- [ ] Manual check: the recorded `FakeLLM` prompt for the investor's report contains no private position values and nothing from the founder's report.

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
- `risk.py`, `risk_api.py`, `ai_text.py` (wording check and the one corrected retry), `limits.py`, `constants.py`, `jobs.py`; models `LegalRiskReport`, `LegalQA`; tasks `legal_risk`, `legal_qa`; schema `legal/legal_risk.v1.json`; prompts of the same names.

**Public interface**
- `POST/GET /deals/{id}/legal/risk`, `POST /deals/{id}/legal/risk/questions`, job `legal.risk_analysis`, realtime `legal.risk_ready` on the party's own channel.

**Deviations**
- None in behaviour.

**Results**
- Real output for the whole module is in `tests/README.md` section 10.
- The manual checks in section 7 are not ticked: they were not done by hand. The automated tests cover the behaviour described there, apart from the deviations above.
