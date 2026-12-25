# Module 06 MATCH: Matchmaking & Discovery

Build order: **06** of 19  ·  Code: `MATCH`  ·  Features: 8  ·  Spec source: M14 (BO-3; FR9.1.1–9.1.3 [X]; UIFR1.1–1.4, UIFR3.1–3.3; LI-3); LI-11 [PAY]

Status: Phase 1 (decomposition, rebuilt from spec v1.5). Feature prompt files are written on `Generate module: MATCH`. 2 feature(s) marked (FE) are built by the frontend engineer from the frontend spec and get no Implementer prompt file; the backend features provide every API they need.

## 1. Purpose

Score how well each published startup fits each investor (weighted on industry, stage, ticket range and risk appetite), keep the scores fresh, and give investors a ranked, searchable, filterable discovery feed that leads to pitch pages; plus the public landing page.

## 2. Scope

- Deterministic weighted scoring engine with breakdown (FR9.1.1).
- Score persistence and async recompute on preference/profile changes and on publish; new-match notification ≥80 (§11).
- Matching preferences API over the investor profile.
- Ranked feed with match % and card data; engagement filters (FR9.1.2, UIFR3.1, UIFR3.3).
- Search, filters, sort, cursor pagination (UIFR3.2).
- Score detail "why this match".
- Web discovery screen and public landing page (UIFR1.1–1.4, UIFR3.x).

### Not in scope

- Deal creation (NEGO). The "already contracted/abandoned" filter uses an engagement registry that NEGO fills.
- Founder-side "interested investors" view (spec MAY; not built, listed as follow-up).

## 3. Dependencies

| Module | What this module uses from it |
|---|---|
| 01 PLAT (Platform Foundation) | events, jobs, notifications, web shell |
| 02 AUTH (Authentication & Authorization) | permissions |
| 03 ONBD (Profile Onboarding & User Verification) | investor preferences, completeness |
| 04 PITCH (Startup Pitch & Documents) | published startups, PoC status |

Used by: NEGO

## 4. User stories

- As an investor, I see published startups ranked by how well they match my preferences, with a match % and why.
- As an investor, I search by text and filter by industry, stage, ask range, equity range, match threshold and has-PoC, and sort by match, newest or ask.
- As an investor with an incomplete profile, I see neutral scores and a prompt to complete my profile.
- As an investor, I get notified when a newly published startup matches me at ≥80%.
- As a visitor, I see a landing page that explains CrowdRaise for founders and investors.

## 5. Features

Ordered so each feature depends only on earlier features (in this module or in earlier modules).

| # | ID | Feature | Size | Depends on | Spec |
|---|---|---|---|---|---|
| 1 | MATCH-F01 | Weighted scoring engine | S | ONBD-F05, PITCH-F01 | FR9.1.1, BO-3 |
| 2 | MATCH-F02 | Score persistence and async recompute | M | MATCH-F01, PITCH-F08, PLAT-F07 | FR9.1.1 |
| 3 | MATCH-F03 | Matching preferences API | S | MATCH-F02 | §8 M14 API |
| 4 | MATCH-F04 | Ranked discovery feed | M | MATCH-F03 | FR9.1.2, UIFR3.1, UIFR3.3 |
| 5 | MATCH-F05 | Search, filters and sort | M | MATCH-F04 | UIFR3.2 |
| 6 | MATCH-F06 | Score detail endpoint | S | MATCH-F04 | FR9.1.1 ("why this match") |
| 7 | MATCH-F07 | Web discovery marketplace (FE) | M | MATCH-F05, MATCH-F06, PITCH-F11 | UIFR3.1–3.3 |
| 8 | MATCH-F08 | Web landing page (FE) | S | PLAT-F17, AUTH-F09 | UIFR1.1–1.4 |

### MATCH-F01: Weighted scoring engine  (S)

- **Description:** Pure, deterministic function computing the four factors, the weighted 0–100 score and the breakdown.
- **Inputs:** Investor preferences (may be partial), startup {industry, stage, funding_ask_minor, currency}.
- **Outputs:** `ScoreResult{score, breakdown, weights_version}`.
- **Key rules:**
  - Formulas exactly per module rules.
  - No DB access; 100% branch coverage.
- **Depends on:** ONBD-F05, PITCH-F01  ·  **Unlocks:** MATCH-F02
- **Spec:** FR9.1.1, BO-3
- **Prompt file (Phase 2):** `features/MATCH-F01-weighted-scoring-engine.prompt.md`

### MATCH-F02: Score persistence and async recompute  (M)

- **Description:** Store `MatchScore` rows, recompute on the trigger events via Celery, provide a full rebuild command, and notify investors of high matches.
- **Inputs:** Events `profile.preferences_changed`, `startup.published`, `startup.updated`.
- **Outputs:** Upserted scores; `match.high` notifications.
- **Key rules:**
  - Upsert by (investor, startup); batch 500 per task.
  - `manage.py rebuild_match_scores` recomputes all.
  - Notification dedupe key `match.high:{investor}:{startup}`.
- **Depends on:** MATCH-F01, PITCH-F08, PLAT-F07  ·  **Unlocks:** MATCH-F03
- **Spec:** FR9.1.1
- **Prompt file (Phase 2):** `features/MATCH-F02-score-persistence-and-async-recompute.prompt.md`

### MATCH-F03: Matching preferences API  (S)

- **Description:** Investor-only read/update of matching preferences, delegating to the investor profile and its change event.
- **Inputs:** `PUT {industries, stages, ticket_min_minor, ticket_max_minor, currency, risk_appetite}`.
- **Outputs:** Preferences + `profile_completeness_pct`.
- **Key rules:**
  - Same validation as ONBD-F01/F05.
  - Non-investors → 403 `forbidden_role`.
- **Depends on:** MATCH-F02  ·  **Unlocks:** MATCH-F04
- **Spec:** §8 M14 API
- **Prompt file (Phase 2):** `features/MATCH-F03-matching-preferences-api.prompt.md`

### MATCH-F04: Ranked discovery feed  (M)

- **Description:** Cursor-paginated feed of published startups ordered by score desc, then published_at desc, with card fields and an engagement filter.
- **Inputs:** `exclude_engaged=true|false` (default true).
- **Outputs:** Cards `{startup_id, name, industry, stage, funding_ask_minor, currency, equity_offered_pct, score, match_pct, has_live_poc, published_at}`.
- **Key rules:**
  - Startups with no score yet are scored on read and stored.
  - Engagement registry returns `contracted|abandoned|none`; until NEGO registers, everything is `none`.
- **Depends on:** MATCH-F03  ·  **Unlocks:** MATCH-F05, MATCH-F06, NEGO-F01
- **Spec:** FR9.1.2, UIFR3.1, UIFR3.3
- **Prompt file (Phase 2):** `features/MATCH-F04-ranked-discovery-feed.prompt.md`

### MATCH-F05: Search, filters and sort  (M)

- **Description:** Postgres full-text search on name, tagline and industry combined with filters and sort options.
- **Inputs:** Query params per interface.
- **Outputs:** Same card shape + `total_estimate`.
- **Key rules:**
  - `q` 0–100 chars; `min_match` 0–100; ranges must satisfy min ≤ max (`400 validation_error`).
  - GIN index on a `search_vector` column maintained by trigger.
- **Depends on:** MATCH-F04  ·  **Unlocks:** MATCH-F07
- **Spec:** UIFR3.2
- **Prompt file (Phase 2):** `features/MATCH-F05-search-filters-and-sort.prompt.md`

### MATCH-F06: Score detail endpoint  (S)

- **Description:** Return the score, breakdown, weights and human-readable reasons for one startup for the calling investor.
- **Inputs:** `GET /matching/startups/{id}/score`.
- **Outputs:** `{score, breakdown, weights, reasons[]}` e.g. "Industry matches your preference (fintech)".
- **Key rules:**
  - Startup must be visible (published) else 404.
  - Applies LI-11 (`advisory_scope=information_only`, disclaimer on screen).
- **Depends on:** MATCH-F04  ·  **Unlocks:** MATCH-F07
- **Spec:** FR9.1.1 ("why this match")
- **Prompt file (Phase 2):** `features/MATCH-F06-score-detail-endpoint.prompt.md`

### MATCH-F07: Web discovery marketplace (FE)  (M)

- **Description:** Startup Market page: ranked feed, search box, filter panel, sort, cards with match % and live-demo badge, "why this match" popover and View Pitch.
- **Inputs:** Matching APIs.
- **Outputs:** Route `/market`.
- **Key rules:**
  - Infinite scroll by cursor.
  - Completeness banner when investor profile <100%.
  - Applies LI-11 (`advisory_scope=information_only`, disclaimer on screen).
- **Depends on:** MATCH-F05, MATCH-F06, PITCH-F11  ·  **Unlocks:** —
- **Spec:** UIFR3.1–3.3
- **Owner:** frontend engineer (frontend spec). No Implementer prompt file.

### MATCH-F08: Web landing page (FE)  (S)

- **Description:** Public landing page with Sign In and Get Started CTAs, founder/investor journey tabs, process overview and capability tiles.
- **Inputs:** —
- **Outputs:** Route `/`.
- **Key rules:**
  - Product name CrowdRaise (never Venturify.ai).
  - Tiles: AI intake, due diligence, equity calculator, PoC viewer, real-time chat, portfolio tracking; tiles whose feature is not yet built are hidden via a feature-flag map in `src/config/features.ts`.
- **Depends on:** PLAT-F17, AUTH-F09  ·  **Unlocks:** —
- **Spec:** UIFR1.1–1.4
- **Owner:** frontend engineer (frontend spec). No Implementer prompt file.

## 6. Data entities

| Entity | Fields | Notes |
|---|---|---|
| MatchScore | id, investor (user), startup, score:int 0–100, breakdown{industry, stage, range, risk} (each 0–1, 3 dp), weights_version, computed_at | Unique (investor, startup). |

### Relationships

```mermaid
erDiagram
  USER ||--o{ MATCH_SCORE : "investor scored"
  STARTUP ||--o{ MATCH_SCORE : "scored for"
  USER ||--o| INVESTOR_PROFILE : "prefers"
```

## 7. Business rules

1. Weights: industry 35, stage 20, range 25, risk 20 (`MATCH_WEIGHTS`, versioned).
2. industry = 1 if startup.industry ∈ investor.industries else 0; stage = 1 if startup.stage ∈ investor.stages else 0.
3. range = 1 if `funding_ask_minor` is within [ticket_min, ticket_max] or the startup ask overlaps the ticket range, in the same currency; different currency → 0.5 (unknown) (A).
4. risk = `1 − |appetite − stage_risk| / 2` with appetite low=0, medium=1, high=2 and stage_risk idea=2, mvp=2, early_revenue=1, growth=0.
5. Missing investor data for a factor → factor = 0.5 (neutral).
6. score = round(Σ weight × factor) as integer 0–100 (half-up).
7. Recompute triggers: `profile.preferences_changed` (that investor × all published startups), `startup.published` and startup edits to industry/stage/ask (that startup × all active investors). Recompute is async and idempotent.
8. Only `published` startups appear in the feed and search; draft/ready never.
9. New match notification once per (investor, startup) when score ≥80 after publish.
10. Landing capability tiles must link only to implemented features (UIFR1.4).
11. LI-11: output is information only (no advice on which startup to back, whether or how much to invest); the LI-11 disclaimer "AI output is informational only and is not investment advice." shown on the screen (shared `AiInfoDisclaimer` component, PLAT-F17).

## 8. Draft public interface

Routes are under `/api/v1` unless they start with `/health`, `/internal`, `/ws` or `/v1` (AI service). Conventions are in `02-implementer-instructions.md`.

- `GET /matching/preferences`, `PUT /matching/preferences`
- `GET /matching/feed?cursor=&limit=&exclude_engaged=`
- `GET /matching/search?q=&industry=&stage=&ask_min=&ask_max=&equity_min=&equity_max=&min_match=&has_poc=&sort=match|newest|ask&cursor=`
- `GET /matching/startups/{id}/score`
- Python: `scoring.score(investor_prefs, startup) -> ScoreResult`, `matching.register_engagement_provider(fn)`
- Events: `match.high` (score ≥80)

## 9. Acceptance criteria

- [ ] A hand-calculated score (fixtures in the test plan) equals the API score.
- [ ] Incomplete profiles get neutral factors and `profile_completeness_pct` + a prompt flag in responses.
- [ ] Search and filter results are correct and paginated.
- [ ] Draft startups never appear.

## 10. Assumptions that apply

See `00-overview.md` §3: A-16. Rules in this file marked "(A)" are module-level assumptions filling a gap in the spec.
