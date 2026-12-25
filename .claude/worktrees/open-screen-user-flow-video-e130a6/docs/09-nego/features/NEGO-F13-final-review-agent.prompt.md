# NEGO-F13: Final review agent

Module: NEGO (Assisted Chat Mode / Negotiation)   Order: 13 of 13   Size: S
Depends on: NEGO-F12   Unlocks: NEGO-F16, MOB-F05

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/nego-module.md` (assumptions NEGO-A1 …, rules, planned design) and the Implementation Reports of NEGO-F04 (allowed keys, `legal.template_terms` use), NEGO-F07 (checks C06–C08 share maths), NEGO-F11 (required rules), NEGO-F12 (review hooks, confirm gate), PLAT-F14/F21. Reuse what they built; do not duplicate it. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All NEGO tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Before confirmation is possible, check the summary for missing or inconsistent terms: deterministic invariants that can block confirmation, plus an advisory LLM pass, shown to both parties as `review_findings` (spec M5 items 8–9, module rules 10 and 16). Agreed terms with no template placeholder block confirmation so the parties remove them or keep negotiating.

## 2. Context From Earlier Work
- NEGO-F12: `summary.register_review_hooks(deterministic_fn, async_fn)`, `DealSummary.review_status/review_findings`, confirm gate (`409 review_pending`, `422 summary_invalid` on `blocking` findings), `publish summary.updated`.
- NEGO-F11: `required.required_keys/missing_required`, `format_money`. NEGO-F04: `terms.allowed_keys(deal, instrument)`, `validate_value`. NEGO-F07: `FORBIDDEN_WORDING`.
- PLAT-F14: `ai.structured`, task registry, FakeLLM. PLAT-F21: `essential` budget class.
- If any of these is missing or named differently, adapt the call site and say so in your report; if something is missing entirely, stop and report.

## 3. Requirements
### Functional
1. **Finding shape**: `{id, source: "deterministic"|"llm", severity: "low"|"medium"|"high", message, term_keys[], blocking: bool, ai_generated: bool, advisory_scope: "information_only"}`. `blocking` is `true` only for deterministic `high` findings; LLM findings never exceed `medium` and are never blocking.
2. **Deterministic review** `review.deterministic(summary) -> list[Finding]`, pure, run inside the F12 creation transaction. Rules (ids stable, `NEGO-R..`):
   | ID | Check | Severity |
   |---|---|---|
   | NEGO-R01 | a key from `required_keys` is missing from `summary.terms` (defence in depth) | high |
   | NEGO-R02 | `funding_mode = phased` and (fewer than 2 `funding_phases`, or Σ phase `amount` ≠ `investment_amount`); `lump_sum` with `funding_phases` present | high |
   | NEGO-R03 | Σ milestone `release_amount` ≠ `investment_amount` (gross, the founder's 1% fee is deducted at each release, A-19) | high |
   | NEGO-R04 | `currency` not in `SUPPORTED_CURRENCIES` | high |
   | NEGO-R05 | `template_only` mode: a summary term (confirmed or AI-filled) whose key is not in `terms.allowed_keys(deal, instrument)`; message names the term label and says it has no placeholder in the contract template and must be removed or negotiated out (module rule 16) | high, `term_keys=[key]` |
   | NEGO-R06 | instrument `equity`: implied equity from amount and pre-money differs from `equity_pct` by more than 0.5 points | medium |
   | NEGO-R07 | a milestone `due_date` earlier than the first funding date, or any due date in the past | medium |
   | NEGO-R08 | `conflicts` is not empty (one finding per conflicting key) | medium |
   | NEGO-R09 | AI-filled terms present (one finding listing the keys: "Filled from the chat, please check") | low |
   | NEGO-R10 | `unconfirmed_terms` not empty (they are not in the summary) | low |
   R05 uses the same allowed-set function as F04, so any agreed term outside the template set (e.g. `other_terms`, or `vesting` on a SAFE) is caught, and removing the term in the panel supersedes the summary and clears the finding on the next Finalise.
3. **LLM review** (advisory): task `deal_review` (tier `chat`, `budget_class` `essential`, `advisory_scope` `information_only`, max 1,000 output tokens), prompt `deal_review` v1, schema `ai/deal_review_findings.v1` = `{findings: [{severity: "low"|"medium", message (≤300), term_keys: [enum]}]}` (max 8). Input data blocks: `summary_terms`, `deterministic_findings` (so it does not repeat them), and the last 30 shared messages. It looks for missing or inconsistent terms the rules cannot see (for example a milestone description that contradicts the funding mode, or a distribution ratio that does not fit the instrument) and explains risks in plain English; **it never advises whether to invest or accept**. Registered as the async function: set `review_status = pending` at creation, run Celery `deals.review_llm(summary_id)` after commit with a 60 s limit; success → append findings (`source "llm"`, `ai_generated true`), `review_status = complete`; failure or timeout → `llm_unavailable`, deterministic findings remain. Publish `summary.updated` when it finishes. A guard drops any finding whose message matches `FORBIDDEN_WORDING` or the F08 `RECOMMENDATION_PATTERNS`.
4. **Hook-up**: register both functions with F12's `summary.register_review_hooks` in `DealsConfig.ready()`. Registry entry in `packages/schemas/ai/tasks.v1.json`, schema file and prompt file.
5. **Confirm gate** behaviour (already in F12, verified here): `confirm` returns `409 review_pending` while `review_status == pending`, `422 summary_invalid {findings}` when any `blocking` finding exists, otherwise proceeds. Deterministic findings are never removed by the LLM pass.
6. **Display**: findings are returned in the summary response sorted by severity then id, with `blocking` first; the web summary page (NEGO-F16) disables Confirm while any blocking finding exists.

### Business and validation rules
- Deterministic invariants always run; LLM findings are advisory only (module acceptance).
- Findings never contain private data: the inputs are the summary and shared messages only.
- LI-11: findings are risk explanations, not recommendations; `advisory_scope: "information_only"` and the disclaimer text appear in the UI.

### Non-functional
- Deterministic review < 20 ms; LLM pass within 60 s or marked unavailable.

### Out of scope
- Any change to the summary content; a manual re-run endpoint (creating a new version re-runs everything).

## 4. Design
- **Deterministic findings block, LLM findings inform**: a hallucinated blocker would stall a real deal, a missed hallucination is harmless because both parties still read the summary.
- **Template-set check here, not in F12**, because it is a review rule the spec assigns to the final review agent.
- **Fail-soft LLM** so the review never makes confirmation impossible.

## 5. Architecture Diagrams

```mermaid
flowchart TD
  S[Summary created F12] --> D[deterministic review inline]
  D --> F[(review_findings)]
  S --> L[Celery review_llm after commit]
  L -->|ok| F
  L -->|error or timeout| U[review_status llm_unavailable]
  F --> G{confirm}
  G -- blocking high finding --> E[422 summary_invalid]
  G -- review pending --> W[409 review_pending]
  G -- clear --> OK[confirmation accepted]
```

## 6. Implementation Steps
1. `review.py` with the ten deterministic rules and the finding builder.
2. Registry entry, schema, prompt file; LLM task with guard and timeout.
3. Register the hooks; verify the confirm gate and `summary.updated` publish.
4. Run `make lint`, `make test`, `make test-ai`, manual checks; update architecture, progress and Section 9.

## 7. Done when
- [ ] `make lint`, `make test` and `make test-ai` pass (no new tests required).
- [ ] Manual check: build a deal where milestones sum to less than the investment → the summary shows NEGO-R03 `high` with `blocking true`; `confirm` returns 422 `summary_invalid` with that finding; fix the milestone, Finalise again → no blocking findings and `confirm` works.
- [ ] Manual check (`template_only`): a confirmed `other_terms` (or `vesting` on a SAFE) yields NEGO-R05 naming the term; remove the term in the panel (DELETE) → the summary is superseded; the next summary has no R05.
- [ ] Manual check (FakeLLM scripted): the LLM pass adds two `llm` findings with `ai_generated true`, none blocking; scripting `ai_unavailable` gives `review_status llm_unavailable` and the deterministic findings remain; `confirm` during `pending` → 409 `review_pending`.
- [ ] Manual check: a scripted LLM finding containing "you should invest" is dropped; scripting a `high` severity is rejected by the schema (one retry, then `llm_unavailable`).
- [ ] Manual check: `conflicts` and AI-filled terms produce NEGO-R08 and NEGO-R09; unconfirmed terms produce NEGO-R10.
- [ ] `GET /deals/{id}/summary` lists findings sorted blocking-first; both parties see the same list.

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/nego-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] `progress.md` updated
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report (left blank; the Implementer fills this in)
- Files created/modified (with one-line purpose each)
- Public interface as actually built (signatures/routes), including any deviations from Section 4 and why
- Commands run and real results (`make lint`, `make test` summary line, manual checks)
- Notes for the next engineer: how to call and extend this feature, pitfalls
- Known limitations and follow-ups
