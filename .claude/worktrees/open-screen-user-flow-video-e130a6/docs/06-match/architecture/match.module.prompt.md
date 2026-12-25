# Module: Matchmaking & Discovery (MATCH)

## 0. Instructions to the Implementer
All features of this module are implemented and tested. Do not add features. Your job: run a few end-to-end pipeline checks across the features, finalise the architecture file, and write the module report.
Before starting, confirm that every backend feature in `progress.md` is ✅ **and** that the MATCH test README (`tests/README.md`) row is ✅ with its gate met (MATCH-T01 … MATCH-T68 passing). Rows marked FE are the frontend engineer's and are not checked. If anything is missing, stop and report.
The module's tests live in `tests/README.md` (A-33). This file adds only the cross-feature pipeline checks in Section 4.

## 1. Module Overview
MATCH scores how well each published startup fits each investor's own stated preferences (industry 35, stage 20, investment range 25, risk appetite 20), keeps the scores fresh as preferences and startups change, tells investors about strong fits, and serves a ranked, searchable, filterable discovery feed with a "why this match" explanation. Everything is deterministic and information only (LI-11): it shows fit with stated preferences, never a recommendation. Embeddings are not used (open decision, MATCH-A1).

### Final public interface
- **HTTP (Core, `/api/v1`, investor only)**: `GET|PUT /matching/preferences`, `GET /matching/feed`, `GET /matching/search`, `GET /matching/startups/{id}/score`.
- **Python**: `matching.scoring.score`, `matching.register_engagement_provider(fn)`, `matching.engagement_state`, `matching.services.recompute_for_investor/recompute_for_startup/ensure_fresh_for_investor`.
- **Commands**: `rebuild_match_scores`, `rebuild_search_docs`. **Beat**: `matching.reconcile_scores` daily 04:15 UTC.
- **Events consumed**: `profile.preferences_changed`, `startup.published`, `context.versioned`. **Notifications sent**: `match.high`, `startup.published` (each with the LI-11 disclaimer).
- **Response fields on every list/detail**: `disclaimer`, `advisory_scope="information_only"`, `ai_generated=false`, `profile_completeness_pct`, `profile_complete`.

### How other modules consume it
NEGO-F01 registers the engagement provider (`contracted`/`abandoned`/`none`) so investors can hide startups they have dealt with. The frontend builds `/market` (MATCH-F07) and the landing page (MATCH-F08) on `GET /api/v1/schema`. PITCH's pitch page may show a match chip using `GET /matching/startups/{id}/score`.

## 2. Feature Index

| Order | ID | Feature | Prompt file |
|---|---|---|---|
| 1 | MATCH-F01 | Weighted scoring engine | [features/MATCH-F01-weighted-scoring-engine.prompt.md](features/MATCH-F01-weighted-scoring-engine.prompt.md) |
| 2 | MATCH-F02 | Score persistence and async recompute | [features/MATCH-F02-score-persistence-and-async-recompute.prompt.md](features/MATCH-F02-score-persistence-and-async-recompute.prompt.md) |
| 3 | MATCH-F03 | Matching preferences API | [features/MATCH-F03-matching-preferences-api.prompt.md](features/MATCH-F03-matching-preferences-api.prompt.md) |
| 4 | MATCH-F04 | Ranked discovery feed | [features/MATCH-F04-ranked-discovery-feed.prompt.md](features/MATCH-F04-ranked-discovery-feed.prompt.md) |
| 5 | MATCH-F05 | Search, filters and sort | [features/MATCH-F05-search-filters-and-sort.prompt.md](features/MATCH-F05-search-filters-and-sort.prompt.md) |
| 6 | MATCH-F06 | Score detail endpoint | [features/MATCH-F06-score-detail-endpoint.prompt.md](features/MATCH-F06-score-detail-endpoint.prompt.md) |
| — | MATCH-F07 | Web discovery marketplace (FE) | frontend engineer |
| — | MATCH-F08 | Web landing page (FE) | frontend engineer |
| — | Tests | MATCH test README | [tests/README.md](tests/README.md) |

## 3. Final Architecture

Update `architecture/match-module.md` so every backend node is ✅ and matches the code, then copy its final component and ER diagrams here. The major flows to show:

```mermaid
sequenceDiagram
  title Flow A: publish → scores → notification
  participant F as Founder
  participant P as PITCH publish
  participant W as Worker
  participant M as MatchScore
  participant N as notify
  participant I as Investor
  F->>P: publish startup
  P->>W: startup.published (outbox)
  W->>M: score × active investors
  W->>N: match.high (≥80) or startup.published (industry match)
  N-->>I: in-app + email with disclaimer
  I->>M: GET /matching/feed (ranked, match %)
```

```mermaid
sequenceDiagram
  title Flow B: change preferences → fresh feed
  participant I as Investor
  participant API as PUT /matching/preferences
  participant O as ONBD profile
  participant W as Worker
  I->>API: new preferences
  API->>O: update_profile → profile.preferences_changed
  API->>API: on_commit ensure_fresh_for_investor
  O->>W: recompute_investor (idempotent)
  I->>API: GET /matching/feed → new order
```

## 4. Full-Pipeline Checks

Write these as `apps/core/crowdraise/matching/tests/test_match_pipeline.py` (real Postgres, Redis, a Celery worker or `drain()`, fake providers). They chain features that the README tests check one at a time.

| ID | Journey | Expected |
|---|---|---|
| P01 | Founder publishes a fitting startup through the PITCH API → worker → investor reads feed, opens "why this match", gets `match.high` | Startup in the feed with the same score in the feed, detail and notification; one email; disclaimer on all three |
| P02 | Investor edits preferences through `PUT /matching/preferences` and through `PATCH /onboarding/profile` | Both paths emit one `profile.preferences_changed` per real change; feed order changes in both cases; no notification |
| P03 | Founder edits a published startup's ask (PITCH update → `context.versioned`) | Scores of affected investors change; at most one notification per (investor, startup) over the whole run |
| P04 | Moderation hides, then restores, a published startup (`startups.set_moderation`) | Hidden: gone from feed, search and detail (404); restored: back with the same score; no new notification |
| P05 | NEGO-like engagement provider registered; investor marks a startup contracted | `exclude_engaged` hides it in feed and search; `false` shows it |
| P06 | 2,000 published startups × 1 investor | Cold feed (inline recompute) and warm feed meet the p95 budgets in F04; `EXPLAIN` uses the `(investor, -score)` and GIN indexes |
| P07 | US-only and accreditation rules | Non-accredited investor discovers freely; a EUR startup scores neutral on range; no MATCH endpoint ever returns `accreditation_required` |
| P08 | LI-11 and privacy sweep | Every MATCH response and notification body: disclaimer present, no forbidden wording; no preference values in logs, outbox payloads or audit rows |
| P09 | OpenAPI contract | `GET /api/v1/schema` validates; the five MATCH operations match the frontend spec's API table for module 06 (differences reported) |
| P10 | Regression | `make test` | All PLAT, AUTH, ONBD, PITCH, POC and MATCH tests pass |

## 5. Implementation Steps
1. Write the pipeline checks above, reusing the README fixtures.
2. Run them. For each failure, find the real defect, fix it in the owning feature's code in the smallest way, and add a regression test next to that feature's README tests (ID `MATCH-T7x`).
3. Re-run until the pipeline checks and the full suite are green.
4. Update `architecture/match-module.md` (everything ✅), `progress.md` (module row ✅) and fill the report below.

## 6. Definition of Done
- [ ] All pipeline checks P01–P10 written and passing; full backend suite green
- [ ] `architecture/match-module.md` shows every backend node ✅ and matches the code
- [ ] `progress.md`: every backend row, the test README row and the module row ✅
- [ ] Open assumptions MATCH-A1 (embeddings) and others in the architecture file reviewed and still accurate
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 7. Module Report (left blank; the Implementer fills this in)
- Final architecture and ER diagrams as built
- Commands run and real results (`make test`, `make lint`, pipeline file)
- Defects found by the pipeline checks and how they were fixed
- Deviations from the module spec and the assumptions in the architecture file
- Notes for NEGO (engagement provider contract) and for the frontend engineer (response fields, error codes)
- Known limitations and follow-ups
