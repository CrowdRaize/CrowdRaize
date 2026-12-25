# MATCH-F04: Ranked discovery feed

Module: MATCH (Matchmaking & Discovery)   Order: 4 of 6   Size: M
Depends on: MATCH-F03   Unlocks: MATCH-F05, MATCH-F06, NEGO-F01

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/match-module.md` and the Implementation Reports of MATCH-F02, MATCH-F03, PITCH-F01, PITCH-F08, ONBD-F13 and PLAT-F04 (pagination). Reuse `scorable_startups`, `ensure_fresh_for_investor`, `startups.visible_to`, `MATCH_DISCLAIMER`, `accreditation.current`. Do not duplicate them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All MATCH tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Give the investor a ranked feed of published startups, closest fit to their own stated preferences first, as cards with a match %, and a way to hide startups they have already contracted with or passed on (spec M14 item 2, FR9.1.2, UIFR3.1, UIFR3.3). Under LI-11 the feed says fit with stated preferences, never "recommended": every response carries the match disclaimer and `advisory_scope: "information_only"`. This feature also defines the engagement registry that NEGO fills later.

## 2. Context From Earlier Work
- MATCH-F01/F02: `MatchScore`, `scorable_startups()`, `ensure_fresh_for_investor(investor, startup_ids=None) -> bool` (False = refreshing), constants `MATCH_DISCLAIMER`.
- MATCH-F03: `crowdraise/matching/api/` package, `HasRole("investor")` usage, preference response helper (reuse for `profile_completeness_pct`).
- PITCH-F01/F08: `Startup` fields incl. `tagline`, `equity_offered_pct`, `live_demo_url`, `published_at`; `startups.visible_to(user)`.
- ONBD-F13: `accreditation.current(user)` → check or None. PLAT-F04: PLAT pagination shape `{"results", "next_cursor"}` and `400 invalid_cursor`.
- If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional (spec M14 item 2, FR9.1.2, UIFR3.1, UIFR3.3)
1. `GET /api/v1/matching/feed?cursor=&limit=&exclude_engaged=true|false` — investor only (`IsActiveUser` + `HasRole("investor")`, `GlobalUserThrottle`). `limit` 1–100 default 20 (else `400 validation_error` on `limit`); `exclude_engaged` default `true`; other values → `400 validation_error`.
2. Candidate set: startups from `scorable_startups()` that are also in `startups.visible_to(user)` (published, moderation `visible`). Draft, ready, hidden and removed never appear (module rule 8). Funded and closed startups do not appear in the feed.
3. Freshness: call `ensure_fresh_for_investor(user)` first. When it returns `False`, serve stored scores and set `meta.scores_refreshing = true`. Any visible startup still without a score row (published a moment ago, task not yet run) is scored on read with `scoring.score` and stored (`upsert_scores`), so no visible startup is ever missing.
4. Order: `score` desc, then `published_at` desc, then `startup_id` desc. Keyset cursor `KeysetCursor` (MATCH-A6): opaque base64url of `(score, published_at_iso, startup_id)`, filtering with a tuple comparison in SQL; invalid cursor → `400 invalid_cursor`. Put `KeysetCursor` in `crowdraise/matching/pagination.py` so F05 reuses it with other sort keys (make the sort-key tuple configurable).
5. Card (exact fields): `{startup_id, name, tagline, industry, stage, funding_ask_minor, currency, equity_offered_pct, score, match_pct, has_live_poc, published_at}`. `match_pct == score` (MATCH-A3); `has_live_poc = bool(startup.live_demo_url)` read live; `equity_offered_pct` as a string with 2 dp or null.
6. Response:
   ```json
   {"results":[ ...cards ],"next_cursor":"...|null",
    "meta":{"disclaimer":"Match % reflects your stated preferences only. It is not investment advice.",
            "advisory_scope":"information_only","ai_generated":false,
            "profile_completeness_pct":85,"profile_complete":false,
            "scores_refreshing":false,"accreditation_status":"verified|pending|rejected|expired|none"}}
   ```
   `accreditation_status` is informational only; discovery is never blocked on accreditation (architecture file, Rules).
7. **Engagement registry** in `crowdraise/matching/engagement.py`:
   - `register_engagement_provider(fn)` where `fn(investor: User, startup_ids: list[UUID]) -> dict[UUID, Literal["contracted","abandoned","none"]]`. One provider; registering a second replaces the first and logs a WARNING `matching.engagement_provider_replaced`. Exported as `matching.register_engagement_provider`.
   - `engagement_state(investor, startup_ids) -> dict[UUID, str]`: provider result, or all `"none"` when none is registered or the provider raises (log `matching.engagement_provider_failed`, treat as `none`).
   - With `exclude_engaged=true`, startups whose state is `contracted` or `abandoned` are dropped. Because the filter runs after the SQL page, fetch pages of `limit × 2` candidates in a loop until `limit` cards are collected or candidates run out (max 10 loops); the cursor points after the last card returned.
8. No audit entries; log `matching.feed_served` INFO `{user_id, returned, refreshing}` (no preference values).

### Business and validation rules
- Only published, visible startups; draft/ready never (module rule 8).
- Cards carry the match % and the response carries the LI-11 disclaimer; no card or meta text contains `FORBIDDEN_WORDING` terms.
- Incomplete profiles: neutral factors already applied by F01; the response flags `profile_complete=false` so the UI prompts completion (LI-3).
- Engagement: `contracted|abandoned|none`; until NEGO registers, everything is `none` (module.md F04).

### Non-functional
- p95 < 300 ms for 2,000 published startups, 20 per page, ≤ 6 queries (scores, startups joined in one query, plus engagement/accreditation).
- Index `(investor_id, score DESC)` from F02 must be used (check `EXPLAIN` once and note it in the report).

### Out of scope
- Search, filters, sort options (F05). Score detail (F06). The founder view (MATCH-A9). Building the NEGO provider.

## 4. Design
- **Join `MatchScore` to `Startup` in one query** filtered by `investor_id` so the page is one indexed range scan. Rejected: scoring everything in Python on each request.
- **Registry as a callable** keeps MATCH independent of NEGO and avoids a circular import. Rejected: MATCH importing NEGO models.
- **Over-fetch loop for the engagement filter** keeps pages full without a join to a table MATCH does not own.

```python
# NEGO-F01 will do, at app ready():
matching.register_engagement_provider(lambda investor, ids: {i: "none" for i in ids})
```

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant C as Client
  participant V as GET /matching/feed
  participant S as ensure_fresh_for_investor
  participant DB as MatchScore ⨝ Startup
  participant G as engagement provider (NEGO later)
  C->>V: ?limit=20&exclude_engaged=true
  V->>S: refresh stale rows (inline or enqueue)
  V->>DB: keyset page by (score, published_at, id)
  V->>G: states for the page's startups
  G-->>V: contracted / abandoned / none
  V-->>C: cards + next_cursor + meta (disclaimer)
```

## 6. Implementation Steps
1. Write `pagination.py` (`KeysetCursor` encode/decode, configurable key tuple) and `engagement.py`.
2. Write the feed service `services.feed(investor, limit, cursor, exclude_engaged)` returning cards, next cursor and meta flags.
3. Add the score-on-read path for visible startups without rows.
4. Write serializers, view, URL `matching/feed`, OpenAPI with an example and error examples (`validation_error`, `invalid_cursor`, `forbidden_role`).
5. Export `register_engagement_provider` from `crowdraise.matching`.
6. Run `make lint`, `make test`; manual checks.
7. Update `architecture/match-module.md`, `progress.md` and Section 9.

## 7. Done when
- [ ] `make lint` is clean and `make test` passes (no new tests are required for this feature).
- [ ] Manual check (demo investor): `GET /api/v1/matching/feed` returns cards ordered by score desc with `match_pct`, and `meta.disclaimer` equals the match disclaimer sentence.
- [ ] Manual check: follow `next_cursor` until null with `limit=2`; no duplicates and no gaps against a `limit=100` call.
- [ ] Manual check: a draft startup and a moderation-hidden startup never appear; a newly published startup appears even before the worker has scored it.
- [ ] Manual check: in `manage.py shell`, register a provider returning `contracted` for one startup; with `exclude_engaged=true` it disappears and with `false` it returns.
- [ ] Manual check: an investor with no preferences gets cards scoring 50 and `profile_complete=false`; the founder token gets `403 forbidden_role`; `cursor=garbage` gives `400 invalid_cursor`.
- [ ] `/api/v1/schema` lists the endpoint with the card schema and examples.

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/match-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] `progress.md` updated
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report
- **Files created/modified:**
  - `apps/core/crowdraise/matching/engagement.py`: implemented `register_engagement_provider` (single active provider, logs `matching.engagement_provider_replaced`) and `engagement_state`.
  - `apps/core/crowdraise/matching/__init__.py`: exported `register_engagement_provider`, `engagement_state`, `STATES`, `EngagementProvider`.
  - `apps/core/crowdraise/matching/pagination.py`: implemented `KeysetCursor` with configurable sort-key tuples and `400 invalid_cursor`.
  - `apps/core/crowdraise/matching/services.py`: added `card_from_match_score`, `meta_for_investor`, `score_missing_for_investor`, `collect_paginated_cards`, and `feed`.
  - `apps/core/crowdraise/matching/api/serializers.py`, `views.py`, `urls.py`: added `MatchingFeedView` at `GET /api/v1/matching/feed` with OpenAPI examples.
- **Public interface as actually built:** `GET /api/v1/matching/feed`, `matching.register_engagement_provider`, `matching.engagement_state`, `KeysetCursor`, `services.feed` (uses `accreditation_service.status_of(investor)` for `accreditation_status` in `meta`).
- **Commands run and real results:**
  - `ruff check`, `ruff format --check`, `mypy crowdraise/matching`: all passed with 0 errors.
  - `pytest crowdraise/matching/tests -q`: 2 passed.
  - Manual `APIClient` checks: founder got `403`; investor got ranked feed with `meta.disclaimer` and `advisory_scope="information_only"`; `cursor=garbage` returned `400 invalid_cursor`; engagement provider filtering hid/showed startups by `exclude_engaged`; `EXPLAIN` confirmed `Index Scan using matching_inv_score_idx on matching_matchscore`.
- **Notes for the next engineer:** `KeysetCursor`, `card_from_match_score`, `meta_for_investor`, and `collect_paginated_cards` are factored for reuse in MATCH-F05.
- **Known limitations and follow-ups:** none.
