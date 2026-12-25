# MATCH-F01: Weighted scoring engine

Module: MATCH (Matchmaking & Discovery)   Order: 1 of 6   Size: S
Depends on: ONBD-F05, PITCH-F01   Unlocks: MATCH-F02

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/match-module.md` (including "Rules from spec v1.5", "Module assumptions" and "Assumptions about other modules") and the Implementation Reports of ONBD-F01, ONBD-F05 and PITCH-F01. Reuse the ONBD constants (`INDUSTRIES`, `STAGES`, `RISK_APPETITES`) and `InvestorPreferences`. Do not duplicate them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All MATCH tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Give CrowdRaise one exact, explainable answer to "how well does this published startup fit this investor's own stated preferences?" as a number 0–100 with a four-factor breakdown (spec M14 item 1, FR9.1.1, BO-3). The engine is a pure function: same inputs, same output, no database, no AI. Everything else in MATCH (stored scores, feed, search, "why this match") is built on it. Under LI-11 the score describes fit with the investor's stated preferences only; it is never a recommendation to invest.

## 2. Context From Earlier Work
- ONBD-F01: app `crowdraise.onboarding`, `constants.INDUSTRIES` (13 values), `STAGES = ("idea","mvp","early_revenue","growth")`, `RISK_APPETITES = ("low","medium","high")`.
- ONBD-F05: `profiles.get_investor_preferences(user) -> InvestorPreferences | None` (frozen dataclass: `industries` tuple, `stages` tuple, `ticket_min_minor`, `ticket_max_minor`, `currency`, `risk_appetite`).
- PITCH-F01: app `crowdraise.startups`, `Startup` with `industry`, `stage`, `funding_ask_minor` (may be null before the pitch is complete), `currency`.
- PLAT-F04: `money` helpers (currency validation). The Decimal rounding convention (half-up) from `02-implementer-instructions.md` §5.8.
- If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional (spec M14 item 1, FR9.1.1, §16 weights)
1. New Django app `crowdraise.matching` (add to `INSTALLED_APPS`). This feature adds only `constants.py` and `scoring.py` (no models, no migrations, no URLs).
2. `constants.py`:
   - `MATCH_WEIGHTS = {"industry": 35, "stage": 20, "range": 25, "risk": 20}` (sum 100; assert at import).
   - `MATCH_WEIGHTS_VERSION = "w1"`.
   - `NEUTRAL = Decimal("0.5")`.
   - `APPETITE_LEVEL = {"low": 0, "medium": 1, "high": 2}`; `STAGE_RISK = {"idea": 2, "mvp": 2, "early_revenue": 1, "growth": 0}`.
   - `MATCH_HIGH_THRESHOLD = 80`.
   - `MATCH_DISCLAIMER = "Match % reflects your stated preferences only. It is not investment advice."` (LI-11, MATCH-A8).
   - `FORBIDDEN_WORDING = ("recommend", "recommended", "top pick", "you should invest", "should invest", "best investment", "buy", "must invest", "guaranteed")` — case-insensitive substrings that must never appear in any text MATCH produces (reasons, notification bodies).
3. `scoring.py` input types (frozen dataclasses, no ORM objects):
   - `InvestorPrefs(industries: tuple[str, ...], stages: tuple[str, ...], ticket_min_minor: int | None, ticket_max_minor: int | None, currency: str | None, risk_appetite: str | None)`. Classmethod `from_preferences(p: InvestorPreferences | None)` maps ONBD's dataclass (or `None` → all empty).
   - `StartupFacts(industry: str | None, stage: str | None, funding_ask_minor: int | None, currency: str | None)`. Classmethod `from_startup(startup)` reads the four fields only.
   - `ScoreResult(score: int, breakdown: dict[str, Decimal], weights: dict[str, int], weights_version: str, neutral_factors: tuple[str, ...])`. `breakdown` keys exactly `industry, stage, range, risk`, values `Decimal` quantized to 3 dp.
4. `score(prefs: InvestorPrefs, startup: StartupFacts) -> ScoreResult` computes each factor (0–1), then `score = round_half_up(Σ weight × factor)` as an int 0–100:
   - **industry:** if `prefs.industries` is empty or `startup.industry` is None → `NEUTRAL`; else 1 if `startup.industry in prefs.industries` else 0.
   - **stage:** if `prefs.stages` is empty or `startup.stage` is None → `NEUTRAL`; else 1 if `startup.stage in prefs.stages` else 0.
   - **range (MATCH-A2):** if `ticket_min_minor` or `ticket_max_minor` is None, or `funding_ask_minor` is None → `NEUTRAL`; if currencies differ (either None counts as unknown → `NEUTRAL`) → `NEUTRAL`; else 1 if `ticket_min_minor ≤ funding_ask_minor ≤ ticket_max_minor` else 0.
   - **risk:** if `risk_appetite` is None or `startup.stage` is None → `NEUTRAL`; else `1 − |APPETITE_LEVEL[appetite] − STAGE_RISK[stage]| / 2` (values 1, 0.5 or 0).
   - Use `Decimal` throughout; never float. `neutral_factors` lists factor names that took `NEUTRAL` because data was missing (not because the value happened to be 0.5 from the risk formula).
   - Unknown enum values (an industry not in `INDUSTRIES`, a stage not in `STAGES`, an appetite not in `RISK_APPETITES`) raise `ValueError` (programming error, never user input at this layer).
5. `reasons_for(result: ScoreResult, prefs: InvestorPrefs, startup: StartupFacts) -> list[str]`: one factual English sentence per factor, in the order industry, stage, range, risk. Use these templates exactly (fill `{…}`; industry and stage values shown with `_` replaced by a space; money as `USD 25,000.00` via the PLAT money formatter):
   - industry 1: "Industry matches your preferences ({industry})." · 0: "Industry ({industry}) is not in your preferred industries." · neutral: "Not enough information to compare industry (counted as neutral)."
   - stage 1: "Stage matches your preferences ({stage})." · 0: "Stage ({stage}) is not in your preferred stages." · neutral: "Not enough information to compare stage (counted as neutral)."
   - range 1: "Funding ask {ask} is within your ticket range {min}–{max}." · 0: "Funding ask {ask} is outside your ticket range {min}–{max}." · neutral (missing): "Not enough information to compare the funding ask with your ticket range (counted as neutral)." · neutral (currency): "Funding ask is in a different currency from your ticket range (counted as neutral)."
   - risk: "Stage risk is {stage_risk_label} and your risk appetite is {appetite} ({pct}% fit on this factor)." where `stage_risk_label` is high/medium/low for 2/1/0 · neutral: "Not enough information to compare risk appetite (counted as neutral)."
   - After building, assert no sentence contains a `FORBIDDEN_WORDING` term (raise `AssertionError` if a template is ever edited badly).
6. `scoring.inputs_hash(prefs) -> str` and `scoring.startup_hash(startup_facts) -> str`: SHA-256 hex of the canonical JSON of the dataclass (sorted keys, tuples as sorted lists) plus `MATCH_WEIGHTS_VERSION`. F02 uses them to detect stale scores (MATCH-A7).

### Business and validation rules
- Weights 35/20/25/20, versioned `w1` (module rule 1, MATCH-A11).
- Factor formulas exactly as above (module rules 2–5); missing data → 0.5 neutral (LI-3).
- Score = integer, half-up rounding (module rule 6).
- The engine reads only stated preferences and the startup's four facts; it never uses AI, browsing behaviour or other investors' data (LI-11).
- No reason text may contain recommendation wording (LI-11).

### Non-functional
- Pure and deterministic: no DB, network, clock or randomness. ≥ 50,000 scores per second on one core (simple Python is enough).
- mypy strict for `crowdraise/matching/`.

### Out of scope
- Storing scores, triggers, notifications (F02). Any API (F03–F06). Embeddings and related-industry partial credit (MATCH-A1).

## 4. Design
- **Pure function with explicit dataclass inputs** makes the hand-calculated acceptance check trivial and lets F02 score thousands of pairs in a batch without ORM overhead. Rejected: a model method on `MatchScore` (couples scoring to the DB).
- **Decimal, not float**, so 0.5 × 25 is exactly 12.5 and half-up rounding is exact.
- **Reasons built from fixed templates**, not generated text: factual, reproducible, and checkable against `FORBIDDEN_WORDING`.
- Worked example (keep it in the module docstring; the test README checks it):
  - Investor: industries (fintech, saas), stages (mvp, early_revenue), ticket 2,500,000–25,000,000 USD minor, risk medium.
  - Startup: fintech, mvp, ask 50,000,000 USD minor.
  - industry 1 → 35; stage 1 → 20; range 0 (ask above max) → 0; risk `1 − |1 − 2|/2 = 0.5` → 10. Score = 65.
  - Same investor with no ticket range: range neutral → 12.5; total 77.5 → **78** (half-up).

```python
result = scoring.score(InvestorPrefs.from_preferences(prefs), StartupFacts.from_startup(startup))
result.score            # 65
result.breakdown        # {"industry": Decimal("1.000"), "stage": Decimal("1.000"), "range": Decimal("0.000"), "risk": Decimal("0.500")}
```

## 5. Architecture Diagrams

```mermaid
flowchart LR
  P[InvestorPreferences<br/>ONBD-F05] --> IP[InvestorPrefs]
  S[Startup<br/>PITCH-F01] --> SF[StartupFacts]
  IP --> F{score}
  SF --> F
  F --> I[industry ×35]
  F --> G[stage ×20]
  F --> R[range ×25]
  F --> K[risk ×20]
  I & G & R & K --> SUM[Σ, round half-up] --> SR[ScoreResult 0–100 + breakdown]
  SR --> RS[reasons_for → factual sentences]
```

## 6. Implementation Steps
1. Create app `crowdraise.matching` with `apps.py`, `__init__.py`, `constants.py`; register it.
2. Write the dataclasses and `from_preferences` / `from_startup` adapters in `scoring.py`.
3. Implement the four factor functions and `score()` with Decimal math and half-up rounding.
4. Implement `reasons_for()` with the exact templates and the forbidden-wording assertion.
5. Implement `inputs_hash()` and `startup_hash()`.
6. Add the worked example to the module docstring; run `make lint` (ruff + mypy) and `make test`.
7. Update `architecture/match-module.md`, `progress.md` and Section 9.

## 7. Done when
- [ ] `make lint` is clean (ruff and mypy strict on `crowdraise/matching/`).
- [ ] `make test` passes with no failures (no new tests are required for this feature).
- [ ] Manual check in `uv run python manage.py shell`: the two worked examples in Section 4 return 65 and 78 with the breakdowns shown.
- [ ] Manual check: `score(InvestorPrefs.from_preferences(None), StartupFacts("fintech","mvp",100,"USD"))` returns 50 with all four factors in `neutral_factors`.
- [ ] Manual check: `reasons_for(...)` for the first example returns four sentences, none containing a `FORBIDDEN_WORDING` term.

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/match-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] `progress.md` updated
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report
- **Files created/modified:**
  - `apps/core/config/settings.py`: registered `crowdraise.matching` in `INSTALLED_APPS`.
  - `apps/core/crowdraise/matching/apps.py`: added `MatchingConfig` Django app configuration.
  - `apps/core/crowdraise/matching/constants.py`: defined `MATCH_WEIGHTS`, `MATCH_WEIGHTS_VERSION`, `NEUTRAL`, `APPETITE_LEVEL`, `STAGE_RISK`, `RISK_LEVEL_LABEL`, `MATCH_HIGH_THRESHOLD`, `MATCH_DISCLAIMER`, and `FORBIDDEN_WORDING`.
  - `apps/core/crowdraise/matching/scoring.py`: implemented `InvestorPrefs`, `StartupFacts`, `ScoreResult`, `score()`, `reasons_for()`, `inputs_hash()`, and `startup_hash()`.
- **Public interface as actually built:** matches Section 3 (`InvestorPrefs`, `StartupFacts`, `ScoreResult`, `score`, `reasons_for`, `inputs_hash`, `startup_hash`).
- **Commands run and real results:**
  - `ruff check`, `ruff format --check`, and `mypy crowdraise/matching`: all passed with 0 errors.
  - Manual shell checks: worked examples returned `65` and `78` with expected breakdowns; `None` preferences returned `50` with all 4 factors in `neutral_factors`; `reasons_for` returned 4 factual sentences without any `FORBIDDEN_WORDING`.
- **Notes for the next engineer:** `scoring.py` is pure Python with no ORM access; `InvestorPrefs.from_preferences` and `StartupFacts.from_startup` adapt ONBD and PITCH objects at the boundary.
- **Known limitations and follow-ups:** none.
