# MATCH module architecture (living document)

The Implementer updates this file after every feature: change the feature's node from `⬜ planned` to `✅ built`, add components, edges and data that really exist, and correct anything that differs from the plan. MATCH-F07 (Startup Market web page) and MATCH-F08 (landing page) are built by the frontend engineer (A-31) and are shown for context only.

## Test pattern for this module

MATCH feature files do **not** ask for new automated tests. Each feature ends with a short "Done when" checklist (Section 7): the code is built as specified, migrations apply, `make lint` passes, the existing suite (`make test`) stays green, and a few manual API checks work. After the last backend feature (MATCH-F06) the Implementer receives `tests/README.md`, which writes and runs the tests for all MATCH features together. Then `match.module.prompt.md` runs the pipeline checks.

## Rules from spec v1.5 that shape this module

| Rule | What it means here |
|---|---|
| US market only, USD only (D-4, A-15) | Every startup and investor is US-based and amounts are USD. The scoring engine still compares currencies (a different currency scores the range factor neutral) so it stays correct if a non-USD row ever appears, but no currency conversion exists. |
| Accredited investors only (Reg D 506(c), LI-9) | Rule 506(c) allows general solicitation, so **discovery does not require accreditation**: any `active` investor can browse, search and see scores. Accreditation is enforced where money and signatures happen (LEGAL send, FUND funding via `eligibility.require_accreditation`). MATCH only reports the investor's accreditation status in the feed meta (`accreditation_status`) so the frontend can show a reminder; it never blocks on it. |
| LI-11 information only | The score measures fit with the investor's **own stated preferences**. It is not a recommendation. Every feed, search, score-detail response and every match notification carries the match disclaimer "Match % reflects your stated preferences only. It is not investment advice." and `advisory_scope: "information_only"`. No text produced by MATCH may use recommendation wording (see `FORBIDDEN_WORDING` in MATCH-F01). The score is deterministic, not AI output, so `ai_generated` is `false`. |
| LI-3 completeness | Responses carry `profile_completeness_pct` and `profile_complete` so the frontend shows the completeness prompt. Missing preference data scores a neutral 0.5 per factor. |

## Module assumptions (MATCH-A1 …)

These fill gaps in the spec or in earlier modules' plans. They are local to MATCH (they are not in `00-overview.md`).

| ID | Assumption | Why |
|---|---|---|
| MATCH-A1 | **Embeddings are not used by MATCH.** The embedding provider is still undecided (project decision 3, `EmbeddingProvider` fake only). Scoring is the deterministic four-factor formula and text search is Postgres full-text search. The spec's optional "partial credit for related industries" is not built. If an embedding provider is chosen later, semantic search or related-industry credit can be added as a new feature behind `providers.get("embeddings")` without changing the score API. | Open decision; keeps MATCH buildable now. |
| MATCH-A2 | Range factor: 1 when `[funding_ask_minor, funding_ask_minor]` overlaps `[ticket_min_minor, ticket_max_minor]` (i.e. ask within the ticket range) **or** when the investor's ticket range overlaps the startup's minimum ticket range if one exists; startups have no minimum-ticket field in the PITCH plan, so in practice the rule is "ask within [ticket_min, ticket_max]". Different currency → 0.5. Missing ticket range → 0.5. | Spec says "ask/minimum ticket overlaps"; PITCH has no minimum ticket field. |
| MATCH-A3 | Scores round half-up to an integer 0–100; `match_pct` equals `score` (kept as a separate field because the frontend contract names both). | FE contract shows both. |
| MATCH-A4 | Notifications: on **startup-side** triggers only (publish, and edits that change industry/stage/ask/equity of a published startup), an investor whose score is ≥80 gets `match.high` once per (investor, startup); an investor whose score is <80 but whose industry factor is 1 gets `startup.published` once per (investor, startup) on publish only. An investor never gets both for the same startup. Recomputes caused by the investor's own preference change send nothing (they are looking at the feed). | Spec §11 lists both types for "investor (matched)" without saying who gets which; avoids spam. |
| MATCH-A5 | Search uses a MATCH-owned table `StartupSearchDoc` (one row per startup, `search_vector` with a GIN index) kept up to date by event handlers and a nightly rebuild, instead of adding a column and DB trigger to PITCH's `startups_startup` table. Filters and visibility always read the live `Startup` row. | Do not change another module's table. |
| MATCH-A6 | Feed and search use a MATCH keyset cursor (`(sort_key, published_at, startup_id)` encoded opaquely) with the PLAT response shape `{results, next_cursor}` and PLAT's `400 invalid_cursor`. PLAT's `CursorPagination` orders by `created_at` only. | Correct paging on score/ask sort without duplicates. |
| MATCH-A7 | Freshness on read: if an investor's stored scores were computed from an older preference hash or weights version, the feed/search recomputes that investor's scores inline when the number of visible published startups ≤ `MATCH_INLINE_RECOMPUTE_MAX` (2,000), else enqueues a recompute and serves stored scores with `scores_refreshing: true`. | Investors see the effect of a preference change immediately in the pilot. |
| MATCH-A8 | The match disclaimer text lives in MATCH (`matching/constants.py` `MATCH_DISCLAIMER`) and is returned in responses as `disclaimer`, because PLAT's `GET /config` `texts` has only the three PLAT texts and PLAT files are not changed by this module. | Keep PLAT unchanged. |
| MATCH-A9 | Discovery is investor-only (`HasRole("investor")` + `IsActiveUser`); founders and engineers get `403 forbidden_role` (OQ-FE-54 default). The founder "interested investors" view (spec MAY) is not built. | OQ-FE-54 default. |
| MATCH-A10 | Multi-value filters accept repeated params (`industry=a&industry=b`) and also a comma list (`industry=a,b`); cards include `tagline` (OQ-FE-55 default extended: the field is cheap and UIFR3.1 cards show a short description). | OQ-FE-55. |
| MATCH-A11 | Weights stay in code (`MATCH_WEIGHTS`, `MATCH_WEIGHTS_VERSION = "w1"`), not in platform settings, because they are not a pilot operating switch. Changing them means a new version and `rebuild_match_scores`. | Spec §16 lists weights as a fixed assumption. |

## Assumptions about other modules (not final when these prompts were written)

AUTH, ONBD, PITCH and POC prompts were written in parallel with MATCH. MATCH relies on the names in their `module.md` §8 (and ONBD-F01's prompt where it existed). If a module was built with different names, adapt the call sites and record the difference in your Implementation Report; do not change another module's code to fit MATCH unless a MATCH feature file says so. If something MATCH needs does not exist at all, stop and report.

| MATCH uses | Expected from | Used by |
|---|---|---|
| `JWTAuthentication`, `IsActiveUser` (DRF defaults), `HasRole(*roles)` | AUTH-F04 | F03–F06 |
| `User.role`, `User.status` (`active` etc.) | PLAT-F04, AUTH | F02–F06 |
| App `crowdraise.onboarding`; `InvestorProfile` fields `industries`, `stages`, `ticket_min_minor`, `ticket_max_minor`, `currency`, `risk_appetite`, `completeness_pct` | ONBD-F01 | F01–F04 |
| `constants.INDUSTRIES`, `STAGES`, `RISK_APPETITES` in `crowdraise/onboarding/constants.py` | ONBD-F01 | F01, F03, F05 |
| `profiles.get_profile(user)`, `profiles.update_profile(user, data, *, actor, source)` raising `400 validation_error` with `details.fields` | ONBD-F01 | F03 |
| `profiles.get_investor_preferences(user) -> InvestorPreferences \| None` (frozen dataclass: `industries` tuple, `stages` tuple, `ticket_min_minor`, `ticket_max_minor`, `currency`, `risk_appetite`; `None` when never set; individual fields may be empty/None) and the full preference validation (ticket rule, 1–10 industries, 1–4 stages) | ONBD-F05 | F01–F03 |
| `profiles.completeness(user) -> (pct, missing_fields)` | ONBD-F01/F05 | F03, F04 |
| Event `profile.preferences_changed {user_id, changed_fields}` emitted only on a real change | ONBD-F05 | F02 |
| `accreditation.current(user)` returning the current check or `None` | ONBD-F13 | F04 (meta only) |
| App `crowdraise.startups`; `Startup` fields `name`, `tagline`, `industry`, `stage`, `status`, `funding_ask_minor`, `currency`, `equity_offered_pct`, `live_demo_url`, `moderation_state`, `published_at`, `owner` | PITCH-F01 | F01, F02, F04–F06 |
| `startups.visible_to(user)` (published/funded/closed and moderation `visible` for non-owners) | PITCH-F01 | F04–F06 |
| Events `startup.published {startup_id}` and `context.versioned {startup_id, version}` (startup field edits create a new context version) | PITCH-F03, PITCH-F08 | F02, F05 |
| `startups.set_moderation(...)`; MATCH does not rely on a moderation event because visibility is read live | PITCH-F01 | F04–F06 |
| `startup.live_demo_url` set/cleared by POC; events `poc.live`, `poc.unpublished`, `poc.expired` | POC (publish feature) | F04, F05 (`has_live_poc` read live; no handler needed) |
| `matching.register_engagement_provider(fn)` is **called by** NEGO-F01 (provider returns `contracted`, `abandoned` or `none`) | NEGO-F01 (later) | F04 defines it; until NEGO exists everything is `none` |
| Notification catalogue entries `match.high` ("New match (80% or higher)") and `startup.published` ("A new startup matches your interests"), channels in_app + email | PLAT-F16 | F02 |

If PITCH emits a dedicated `startup.updated` event, subscribe to it too in F02 (same handler as `context.versioned`).

## Deviations from `module.md` (by design)

- `module.md` §5 MATCH-F02 lists the trigger `startup.updated`; PITCH's plan has no such event, so MATCH listens to `context.versioned` and compares the scored fields (MATCH-A4/A5).
- `module.md` §5 MATCH-F05 says "GIN index on a `search_vector` column maintained by trigger" on the startup table; MATCH uses its own `StartupSearchDoc` table instead (MATCH-A5).
- Responses add `disclaimer`, `advisory_scope`, `ai_generated: false`, `profile_complete`, `accreditation_status` and card `tagline` beyond the draft interface (LI-11, LI-3, MATCH-A10).

## Component diagram

```mermaid
flowchart TB
  subgraph EARLIER["Built earlier"]
    ONBD[ONBD InvestorProfile + preferences service<br/>profile.preferences_changed]
    PITCH[PITCH Startup + visible_to<br/>startup.published, context.versioned]
    POC[POC sets live_demo_url]
    PLAT[PLAT events, Celery, notify, audit, pagination, throttles]
    AUTH[AUTH IsActiveUser + HasRole]
  end
  subgraph MATCH["crowdraise.matching"]
    F01[F01 scoring.score pure engine ✅ built]
    F02[F02 MatchScore store, recompute tasks,<br/>notifications, rebuild command ✅ built]
    F03[F03 GET/PUT /matching/preferences ✅ built]
    F04[F04 GET /matching/feed + engagement registry ✅ built]
    F05[F05 GET /matching/search + StartupSearchDoc ✅ built]
    F06[F06 GET /matching/startups/id/score ✅ built]
  end
  WEB[F07 /market + F08 landing<br/>frontend engineer]
  NEGO[NEGO-F01 registers engagement provider]
  ONBD --> F01
  PITCH --> F01
  F01 --> F02
  ONBD -- profile.preferences_changed --> F02
  PITCH -- startup.published / context.versioned --> F02
  F02 --> PLAT
  F03 --> ONBD
  F02 --> F04
  F03 --> F04
  POC -.live_demo_url.-> F04
  F04 --> F05
  F04 --> F06
  NEGO -.-> F04
  WEB -.REST.-> F03
  WEB -.REST.-> F04
  WEB -.REST.-> F05
  WEB -.REST.-> F06
```

## Data model (planned)

```mermaid
erDiagram
  USER ||--o{ MATCH_SCORE : "investor scored"
  STARTUP ||--o{ MATCH_SCORE : "scored for"
  USER ||--o| INVESTOR_PROFILE : "prefers"
  STARTUP ||--o| STARTUP_SEARCH_DOC : "indexed as"
  MATCH_SCORE {
    uuid id PK
    uuid investor_id FK
    uuid startup_id FK
    smallint score
    jsonb breakdown
    string weights_version
    string prefs_hash
    string startup_hash
    datetime computed_at
  }
  STARTUP_SEARCH_DOC {
    uuid id PK
    uuid startup_id FK
    tsvector search_vector
    string source_hash
  }
```

## Public interface summary (update as built)

| Feature | Exposes |
|---|---|
| F01 | `matching.scoring.score(prefs, startup) -> ScoreResult`, `InvestorPrefs`, `StartupFacts`, `MATCH_WEIGHTS`, `MATCH_WEIGHTS_VERSION`, `MATCH_DISCLAIMER`, `FORBIDDEN_WORDING`, `reasons_for(result, prefs, startup)` |
| F02 | `MatchScore`, `matching.services.recompute_for_investor/recompute_for_startup/ensure_fresh_for_investor`, tasks `matching.recompute_investor`, `matching.recompute_startup`, `matching.reconcile_scores` (nightly), `manage.py rebuild_match_scores`, notifications `match.high`, `startup.published` |
| F03 | `GET/PUT /api/v1/matching/preferences` |
| F04 | `GET /api/v1/matching/feed`, `matching.register_engagement_provider(fn)`, `matching.engagement_state(investor, startup_ids)`, `KeysetCursor` |
| F05 | `GET /api/v1/matching/search`, `StartupSearchDoc`, `manage.py rebuild_search_docs` |
| F06 | `GET /api/v1/matching/startups/{id}/score` |
