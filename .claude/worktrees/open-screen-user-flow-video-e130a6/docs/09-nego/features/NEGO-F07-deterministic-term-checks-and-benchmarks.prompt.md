# NEGO-F07: Deterministic term checks and benchmarks

Module: NEGO (Assisted Chat Mode / Negotiation)   Order: 7 of 13   Size: M
Depends on: NEGO-F04, ADVS-F03   Unlocks: NEGO-F08

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/nego-module.md` (assumptions NEGO-A1 …, rules, planned design) and the Implementation Reports of NEGO-F04 (TERM_SPECS, term shape), ADVS-F03 (AI endpoint `/v1/rag/answer`, route and confidence fields), ADVS-F04 (SSE event names), PLAT-F13 (AI client). Reuse what they built; do not duplicate it. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All NEGO tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Give the private agent (and tests) a reliable, explainable core: a table of rule-based checks that flag risky or below-market terms with a severity and a reason for the right party, and a benchmark lookup that finds market norms for valuation and equity by stage and industry from the knowledge base first, then the web (FR5.1.2 b, spec M5 item 3). No LLM is involved in the checks.

## 2. Context From Earlier Work
- NEGO-F04: `TERM_SPECS`, the stored term values (normalised: money as integers, percentages as 2-dp strings, `funding_phases` and `milestones` arrays), `Term` model.
- PITCH-F01: `Startup.stage` ∈ idea|mvp|early_revenue|growth and `Startup.industry` (ONBD constants). NEGO-F01 `deals.party_of`.
- ADVS-F03/F04: AI service `POST /v1/rag/answer` (SSE) with request `{collections[], question, history[], mode, threshold}`; events `token`, `meta {route, confidence, citations}`, `done`. `route` ∈ kb|web|none (read ADVS's report for the exact spelling). PLAT-F13 `ai_client.stream(path, json, user_id=None, task=...)`.
- If any of these is missing or named differently, adapt the call site and say so in your report; if something is missing entirely, stop and report.

## 3. Requirements
### Functional (FR5.1.2 b, spec M5 item 3)
1. **Check table** `crowdraise/deals/checks.py`: a module-level list `CHECKS` of frozen `Check(id, parties, severity, term_keys, applies, reason)` so tests can enumerate every rule. `applies(ctx) -> bool` is pure; `reason(ctx) -> str` builds an informational sentence (no advice wording; say "may", "is above", "is below"). `ctx` is a frozen `CheckContext(terms: dict[str, Any], stage: str | None, industry: str | None)` built from current terms (any state) and the startup. A check whose inputs are missing does not apply.
   | ID | Applies when | Severity | Party |
   |---|---|---|---|
   | NEGO-C01 | `equity_pct` > 30 and stage in idea, mvp | high | founder |
   | NEGO-C02 | `liquidation_preference` > 1.00 | medium | founder |
   | NEGO-C03 | `discount_pct` < 10 and instrument in safe, convertible_note | medium | investor |
   | NEGO-C04 | `funding_mode == phased` and `milestones` missing | high | both |
   | NEGO-C05 | `cooling_off_days` < 7 | medium | investor |
   | NEGO-C06 | instrument `equity`, with `investment_amount`, `pre_money_valuation`, `equity_pct` all set, and `abs(investment_amount / (pre_money_valuation + investment_amount) × 100 − equity_pct)` > 0.5 (Decimal math) | medium | both |
   | NEGO-C07 | `funding_phases` and `investment_amount` set and Σ phase amounts ≠ investment_amount | high | both |
   | NEGO-C08 | `milestones` and `investment_amount` set and Σ `release_amount` ≠ investment_amount | high | both |
   | NEGO-C09 | instrument `revenue_share` and `profit_share_pct` > 50 | high | founder |
   | NEGO-C10 | instrument `equity`, `investment_amount` set, and no `vesting` term | low | investor |
   | NEGO-C11 | instrument in safe, convertible_note and neither `valuation_cap` nor `discount_pct` set | medium | both |
   | NEGO-C12 | `investment_amount` set and `governing_law` missing | low | both |
   Reason texts are templates in the same file and may quote the shared term values (they are shared data) but never positions.
2. **`run_checks(deal, party) -> list[Flag]`**: builds the context, evaluates every check, keeps those whose `parties` contains `party` or `both`, sorted by severity (high, medium, low) then id. `Flag = {id, term_key (first of term_keys), term_keys, severity, reason, source: "rule"}`. Exported as `deals.checks.run_checks`. It reads shared data only (no positions, no agent outputs) and never calls the network.
3. **Benchmarks** `crowdraise/deals/benchmarks.py`:
   - `BENCHMARK_TERMS = ("pre_money_valuation", "equity_pct", "valuation_cap", "discount_pct", "liquidation_preference")`.
   - `lookup(stage, industry, term_keys) -> dict[term_key, Benchmark]` with `Benchmark = {summary, source: "kb"|"web"|"none", confidence, citations[{title, url?}], retrieved_at}`; `cached(stage, industry, term_key) -> Benchmark | None` reads the cache only.
   - Per term key (only keys in `BENCHMARK_TERMS`): cache key `deals:bench:{stage}:{industry}:{term_key}` in Redis, TTL `NEGO_BENCHMARK_TTL_HOURS` (default 24). On a miss, build the question from a fixed template using only stage, industry and the term label, for example "What are typical {label} for {stage} stage {industry} startups in the United States? Answer in at most two sentences and say if no reliable figure exists." Call the AI service `POST /v1/rag/answer` with `collections=["kb_global"]`, `history=[]`, `mode="benchmark"` and read the stream until `done`, collecting the text and the `meta` event. KB route → `source "kb"`; web route → `"web"`; insufficient information → `"none"` with an empty summary. **The question never contains startup names, deal terms, positions or user data.**
   - Any AI/ADVS failure (`ai_unavailable`, timeout, malformed stream) returns `source "none"` and is not cached for more than 5 minutes. A benchmark failure never raises into the caller (the checks and the agent must still work).
   - At most 5 uncached lookups per call and a 20 s total timeout.
4. **Structured logging**: `deals.checks.run` DEBUG `{deal_id, party, flags}` (counts only); no term values, no messages.

### Business and validation rules
- Checks are informational (LI-11): no sentence tells a party what to decide; reason texts avoid the `FORBIDDEN_WORDING` list in `deals/constants.py` (create it now: "you should invest", "we recommend", "recommended for you", "best investment", "should you invest", "I advise you", "you must accept").
- A flag for `parties = founder` is never shown to the investor and the reverse; `both` flags go to each side. Severity values are exactly `low`, `medium`, `high`.
- Benchmarks are market information with citations; they are not a recommendation and never mention the deal's own numbers.

### Non-functional
- `run_checks` < 5 ms. `lookup` with a warm cache < 20 ms; cold path bounded by the 20 s timeout.

### Out of scope
- Using the output in the agent prompt and storing outputs (F08). Any endpoint (the results reach the user only through F08).

## 4. Design
- **A table of frozen `Check` objects** lets tests enumerate every rule and check both parties' views (spec: "rules as a table so tests enumerate them").
- **Benchmark cache keyed by stage/industry/term** means the lookup contains no deal-specific data, so one party's lookup can never leak anything and many deals share one answer.
- **Failure-tolerant lookup**: ADVS or Tavily outages must not stop negotiation.

## 5. Architecture Diagrams

```mermaid
flowchart LR
  T[Current terms] --> C[CHECKS table]
  S[Startup stage, industry] --> C
  C --> F[Flags for party]
  S --> B{Redis cache?}
  B -- hit --> R[Benchmark]
  B -- miss --> Q[/v1/rag/answer kb_global/]
  Q -->|kb| R
  Q -->|web| R
  Q -->|none or error| R
  F --> A[F08 agent input]
  R --> A
```

## 6. Implementation Steps
1. `constants.py` (`FORBIDDEN_WORDING`, stage/industry helpers) and `checks.py` with the 12 checks.
2. `benchmarks.py` with the cache, question template, stream reader and failure handling.
3. Wire `run_checks` and `lookup/cached` as exported functions; add structured logs.
4. Run `make lint`, `make test`; do the shell checks below; update architecture, progress and Section 9.

## 7. Done when
- [ ] `make lint` clean; `make test` passes (no new tests required).
- [ ] In `manage.py shell` on a prepared deal: `run_checks(deal, "founder")` returns NEGO-C01 for `equity_pct=35` at stage `mvp`, and `run_checks(deal, "investor")` does not include it; set `liquidation_preference="2.00"` → NEGO-C02 only for the founder; `discount_pct="5.00"` on a SAFE → NEGO-C03 only for the investor; `cooling_off_days=3` → NEGO-C05 for the investor.
- [ ] Same shell: phased funding without milestones → NEGO-C04 for both; phases summing to the wrong amount → NEGO-C07 high for both; an equity deal with 1,000,000.00 USD, pre-money 9,000,000.00 USD and equity 25% → NEGO-C06 (implied ≈ 10%).
- [ ] `[c.id for c in CHECKS]` lists NEGO-C01 … NEGO-C12 exactly once each; no reason text contains a `FORBIDDEN_WORDING` entry.
- [ ] With `PROVIDER_MODE=fake` and the fake AI client scripted for `/v1/rag/answer`: `benchmarks.lookup("mvp", "fintech", ["equity_pct"])` returns `source "kb"`; a second call hits the cache (no new AI call recorded); an `insufficient` route returns `source "none"`; with the fake raising `ai_unavailable` it returns `none` without raising.
- [ ] The recorded AI request contains only the stage, industry and term label (inspect `FakeAIClient.calls`).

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
