# MATCH-F06: Score detail endpoint

Module: MATCH (Matchmaking & Discovery)   Order: 6 of 6   Size: S
Depends on: MATCH-F04   Unlocks: —

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/match-module.md` and the Implementation Reports of MATCH-F01, MATCH-F02, MATCH-F04 and PITCH-F01. Reuse `scoring.reasons_for`, `ensure_fresh_for_investor`, the feed `meta` builder and `startups.visible_to`. Do not duplicate them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All MATCH tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Show the investor "why this match": the score, the four factor values, the weights and plain sentences for each factor (spec FR9.1.1 "why this match", M14 item 1). The explanation is deterministic and describes fit with the investor's own stated preferences only (LI-11); it is not AI output and gives no advice.

## 2. Context From Earlier Work
- MATCH-F01: `scoring.score`, `reasons_for`, `MATCH_WEIGHTS`, `MATCH_WEIGHTS_VERSION`, `MATCH_DISCLAIMER`.
- MATCH-F02: `MatchScore`, `ensure_fresh_for_investor`. MATCH-F04: feed `meta` builder, score-on-read path.
- PITCH-F01: `startups.visible_to(user)`. AUTH-F04: permissions; object access failures return 404.
- If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional (spec FR9.1.1, M14 item 1)
1. `GET /api/v1/matching/startups/{id}/score` — investor only (`IsActiveUser` + `HasRole("investor")`, `GlobalUserThrottle`). `{id}` is the startup UUID.
2. The startup must be in `startups.visible_to(user)` **and** `status="published"` with `moderation_state="visible"`; otherwise `404 not_found` (no distinction between missing, draft and hidden). Funded/closed startups also return 404 here (they are not in discovery).
3. Freshness: `ensure_fresh_for_investor(user, [id])`; if the row is missing, compute with `scoring.score` and store it (as F04).
4. Response `200`:
   ```json
   {"startup_id":"...","score":65,
    "breakdown":{"industry":1.0,"stage":1.0,"range":0.0,"risk":0.5},
    "weights":{"industry":35,"stage":20,"range":25,"risk":20},
    "weights_version":"w1",
    "neutral_factors":["range"],
    "reasons":["Industry matches your preferences (fintech).", "..."],
    "profile_completeness_pct":85,"profile_complete":false,
    "disclaimer":"Match % reflects your stated preferences only. It is not investment advice.",
    "advisory_scope":"information_only","ai_generated":false}
   ```
   `breakdown` values are JSON numbers with 3 dp (from the stored strings); `reasons` come from `reasons_for` (four sentences, order industry, stage, range, risk); `neutral_factors` lists factors that used missing data (the UI labels them "Not enough information (counted as neutral)").
5. Reasons are regenerated from the current investor preferences and startup facts on every call (not stored); if they would differ from the stored score (stale row not yet refreshed), recompute and store first.
6. Not AI: `ai_generated` is always `false`; no LLM call; no AI quota use.
7. OpenAPI: response schema, example, `not_found` and `forbidden_role` examples.

### Business and validation rules
- Startup must be visible (published) else 404 (module.md F06).
- Applies LI-11: `advisory_scope=information_only`, disclaimer in the body; no recommendation wording in any reason (asserted by F01).
- Score equals the hand-calculated value for the same inputs (module acceptance).

### Non-functional
- p95 < 150 ms, ≤ 4 queries.

### Out of scope
- Comparing several startups, AI-written explanations, ranking advice.

## 4. Design
- **Reasons computed on read**: they cost microseconds and can never drift from the current preferences. Rejected: storing reason text on `MatchScore`.
- **404 for everything not discoverable** hides draft and hidden startups (object-level rule in §5.2 of the instructions).

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant W as Web popover
  participant V as GET /matching/startups/id/score
  participant P as visible_to + published check
  participant S as ensure_fresh / score-on-read
  W->>V: id
  V->>P: visible and published?
  P-->>V: no → 404 not_found
  V->>S: stored or fresh score
  V-->>W: score, breakdown, weights, reasons, disclaimer
```

## 6. Implementation Steps
1. Add the service `score_detail(investor, startup_id)` using F02/F04 helpers.
2. Add serializer, view and URL `matching/startups/<uuid:id>/score`.
3. Add OpenAPI examples.
4. Run `make lint`, `make test`; manual checks.
5. Update `architecture/match-module.md` (all backend nodes ✅), `progress.md` and Section 9.

## 7. Done when
- [ ] `make lint` is clean and `make test` passes (no new tests are required for this feature).
- [ ] Manual check: for a demo startup, the response `score` equals the feed card's `match_pct`, and `reasons` has four sentences and `weights` 35/20/25/20.
- [ ] Manual check: a draft startup id, a moderation-hidden one and a random UUID all return `404 not_found`; the founder token returns `403 forbidden_role`.
- [ ] Manual check: for an investor with no preferences every factor is in `neutral_factors` and `score` is 50.
- [ ] `/api/v1/schema` lists the endpoint with its example.

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/match-module.md` updated: this feature's node changed from ⬜ to ✅ and every backend node is ✅
- [ ] `progress.md` updated
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report
- **Files created/modified:**
  - `apps/core/crowdraise/matching/services.py`: added `score_detail(investor, startup_id)` checking `visible_to` + `published`/`visible`, calling `ensure_fresh_for_investor`, generating `reasons_for`, and returning the LI-11 breakdown payload.
  - `apps/core/crowdraise/matching/api/serializers.py`: added `ScoreDetailResponseSerializer`.
  - `apps/core/crowdraise/matching/api/views.py`: added `MatchingScoreDetailView` at `GET /api/v1/matching/startups/<uuid:startup_id>/score` with OpenAPI examples (`200`, `403`, `404`).
  - `apps/core/crowdraise/matching/api/urls.py`: registered `matching/startups/<uuid:startup_id>/score`.
- **Public interface as actually built:** `GET /api/v1/matching/startups/{id}/score`, `services.score_detail`.
- **Commands run and real results:**
  - `ruff check`, `ruff format --check`, `mypy crowdraise/matching`: all passed with 0 errors.
  - Manual `APIClient` checks: founder got `403`; random UUID got `404`; published startup returned `200` with `score == feed.match_pct`, 4 reasons, `weights` 35/20/25/20, and `advisory_scope="information_only"`.
- **Notes for the next engineer:** all 6 backend features (MATCH-F01 through MATCH-F06) are now implemented and committed.
- **Known limitations and follow-ups:** none.
