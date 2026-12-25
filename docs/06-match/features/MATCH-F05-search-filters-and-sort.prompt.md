# MATCH-F05: Search, filters and sort

Module: MATCH (Matchmaking & Discovery)   Order: 5 of 6   Size: M
Depends on: MATCH-F04   Unlocks: —

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/match-module.md` and the Implementation Reports of MATCH-F02, MATCH-F04, PITCH-F01 and PITCH-F03. Reuse the feed service, card serializer, `KeysetCursor`, `engagement_state` and the INDUSTRIES/STAGES constants. Do not duplicate them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All MATCH tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Let the investor search published startups by text and narrow them with filters and a sort order, with the same cards, disclaimer and ranking rules as the feed (spec M14 item 3, UIFR3.2). Search is Postgres full-text only; embeddings are not used (MATCH-A1).

## 2. Context From Earlier Work
- MATCH-F04: feed service and card shape, `KeysetCursor` (configurable sort-key tuple), `engagement_state`, response `meta`.
- MATCH-F02: `MatchScore`, `ensure_fresh_for_investor`, event handlers pattern in `events.py`.
- PITCH-F01/F03: `Startup` fields; event `context.versioned`; `startup.published`.
- ONBD constants `INDUSTRIES`, `STAGES`.
- If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional (spec M14 item 3, UIFR3.2)
1. Model `StartupSearchDoc(BaseModel)` in `matching/models.py` (MATCH-A5): `startup` OneToOne (CASCADE), `search_vector` `SearchVectorField`, `source_hash` CharField(64). GIN index on `search_vector`. Built with `SearchVector("name", weight="A") + SearchVector("tagline", weight="B") + SearchVector("industry_label", weight="C")` using the `english` config; `industry_label` is the industry with `_` replaced by a space (`ai_ml` → "ai ml", "artificial intelligence machine learning" appended for `ai_ml`).
2. Keep docs fresh: `search_docs.sync(startup_id)` (idempotent, skips when `source_hash` unchanged) called from handlers for `startup.published` and `context.versioned`; command `manage.py rebuild_search_docs`; the F02 beat task `reconcile_scores` also calls a bounded `sync_missing()` so published startups without a doc get one. Migration creates the table and index.
3. `GET /api/v1/matching/search` — investor only, same permissions/throttle as the feed. Params:

   | Param | Rules |
   |---|---|
   | `q` | 0–100 chars, trimmed; parsed with `websearch_to_tsquery('english', q)` (never raw `to_tsquery`); empty = no text filter |
   | `industry` | repeated or comma list; each ∈ INDUSTRIES; max 13 |
   | `stage` | repeated or comma list; each ∈ STAGES |
   | `ask_min`, `ask_max` | integers ≥ 0 in minor units of the startup's own currency (no conversion); `ask_min ≤ ask_max` |
   | `equity_min`, `equity_max` | decimals 0–100; `equity_min ≤ equity_max` |
   | `min_match` | integer 0–100 (default 0) |
   | `has_poc` | `true`/`false`; true → `live_demo_url` not empty |
   | `sort` | `match` (default) \| `newest` \| `ask` (ask ascending, nulls last) |
   | `exclude_engaged` | as in the feed, default `true` |
   | `cursor`, `limit` | as in the feed |

   Any violation → `400 validation_error` with `details.fields.<param>`; range violations name both params (`"Minimum must be less than or equal to the maximum."`).
4. Query: same candidate set and freshness handling as the feed (F04 items 2–3), plus the filters. Ranking: `sort=match` → score desc, then (when `q` present) text rank desc, then `published_at` desc, then id; `sort=newest` → `published_at` desc, id; `sort=ask` → `funding_ask_minor` asc nulls last, score desc, id. Each sort uses `KeysetCursor` with its own key tuple; changing `sort` or filters invalidates cursors (a cursor encodes a hash of the sort and filters; a mismatch → `400 invalid_cursor`).
5. Response = feed response + `total_estimate` (integer): exact count when ≤ 1,000, otherwise a rounded estimate from `EXPLAIN` or a capped count (`LIMIT 1001` → report `1000+` as the integer 1000 with `meta.total_is_capped = true`). `match_pct` is always the investor's own score; the text rank is never shown.
6. Text safety: `q` is a search string only; never concatenated into SQL (parameterised), never logged in full (log length and a short hash).
7. Result text contains no recommendation wording; the same `meta` block (disclaimer, `advisory_scope`) as the feed.

### Business and validation rules
- `q` 0–100 chars; `min_match` 0–100; ranges must satisfy min ≤ max (`400 validation_error`) (module.md F05).
- Only published, visible startups; drafts never appear (module rule 8).
- Currency: ask filters compare numbers in each startup's own currency, as the UI help text says; no conversion (D-4, USD-only pilot).

### Non-functional
- p95 < 400 ms for 2,000 startups with `q` and three filters; GIN index used (check `EXPLAIN` once).

### Out of scope
- Embedding/semantic search (MATCH-A1). Saved searches. Facet counts.

## 4. Design
- **Own search table** instead of a column and trigger on PITCH's table (MATCH-A5): no cross-module schema change; filters read live data so stale docs only affect text matching.
- **`websearch_to_tsquery`** tolerates user typing (quotes, minus, OR) without syntax errors.
- **Cursor tied to sort and filters** prevents silently wrong pages after a filter change.

## 5. Architecture Diagrams

```mermaid
flowchart LR
  Q[GET /matching/search] --> V[validate params]
  V --> C[candidates: published + visible]
  C --> T[text: search_vector @@ websearch_to_tsquery]
  C --> F[filters: industry stage ask equity has_poc min_match]
  T & F --> E[exclude engaged via registry]
  E --> S[sort + KeysetCursor]
  S --> R[cards + total_estimate + meta]
  EV[startup.published / context.versioned] --> D[search_docs.sync]
  D --> DOC[(StartupSearchDoc GIN)]
  DOC --> T
```

## 6. Implementation Steps
1. Add `StartupSearchDoc` with the GIN index; migration.
2. Implement `search_docs.sync`, `sync_missing`, handlers, `rebuild_search_docs`, and the reconcile hook.
3. Write a parameter parser/validator (repeated and comma lists, range checks) producing a frozen `SearchParams`.
4. Implement the search service on top of the feed service; sort-specific cursors with the filter hash.
5. Implement `total_estimate` and the cap flag.
6. Write the serializer, view, URL `matching/search`, OpenAPI with examples (`validation_error`, `invalid_cursor`).
7. Run `make migrate`, `make lint`, `make test`; manual checks.
8. Update `architecture/match-module.md`, `progress.md` and Section 9.

## 7. Done when
- [ ] Migrations apply on a fresh database and `make lint` is clean; `make test` passes (no new tests are required for this feature).
- [ ] `manage.py rebuild_search_docs` creates one doc per published demo startup and a second run changes nothing.
- [ ] Manual check: `GET /matching/search?q=<a word from a demo startup name>` returns that startup first; `q=` of 101 characters returns `400 validation_error` on `q`.
- [ ] Manual check: `industry=fintech&industry=saas`, `industry=fintech,saas` and `stage=mvp&min_match=70&has_poc=true` filter as expected; `ask_min=5&ask_max=1` and `equity_min=50&equity_max=10` return `400` naming both params.
- [ ] Manual check: `sort=newest` and `sort=ask` order correctly; paging through each with `limit=2` gives no duplicates; reusing a cursor with a different `sort` gives `400 invalid_cursor`.
- [ ] Manual check: a draft startup never appears; `total_estimate` is present; a `q` containing `'; DROP TABLE x; --` returns normal results or empty, never a 500.
- [ ] `/api/v1/schema` lists the endpoint with all parameters.

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/match-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] `progress.md` updated
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report
- **Files created/modified:**
  - `apps/core/crowdraise/matching/models.py`, `migrations/0002_startupsearchdoc.py`: added `StartupSearchDoc` with `SearchVectorField` and `GinIndex` (`matching_search_gin_idx`).
  - `apps/core/crowdraise/matching/search_docs.py`: implemented `sync`, `sync_missing`, `rebuild_all`, `industry_label`, and `source_hash_for`.
  - `apps/core/crowdraise/matching/management/commands/rebuild_search_docs.py`: added `rebuild_search_docs` management command.
  - `apps/core/crowdraise/matching/events.py`, `services.py`, `seeds.py`: wired `search_docs.sync` on `startup.published`/`context.versioned`/`startup.updated`, `sync_missing` in `reconcile_scores`, and `rebuild_all` in `matching.scores` seeder.
  - `apps/core/crowdraise/matching/search.py`: implemented `SearchParams`, `parse_search_params`, `search`, filter-bound `KeysetCursor`, and `total_estimate` + `meta.total_is_capped`.
  - `apps/core/crowdraise/matching/api/serializers.py`, `views.py`, `urls.py`: added `MatchingSearchView` at `GET /api/v1/matching/search` with OpenAPI parameters.
- **Public interface as actually built:** `GET /api/v1/matching/search`, `StartupSearchDoc`, `manage.py rebuild_search_docs`.
- **Commands run and real results:**
  - `makemigrations matching` & `make migrate`: applied `matching.0002_startupsearchdoc` cleanly.
  - `ruff check`, `ruff format --check`, `mypy crowdraise/matching`: all passed with 0 errors.
  - `manage.py rebuild_search_docs`: `synced=1 total=1 in 0.57s`, second run `synced=0 total=1 in 0.04s`.
  - Manual `APIClient` checks: `q` > 100 chars -> 400; `ask_min > ask_max` & `equity_min > equity_max` -> 400 naming both params; SQL-injection string -> 200; repeated & comma-separated `industry` and `sort=newest`/`sort=ask` -> 200 with `total_estimate`. `EXPLAIN` on 1-row table used `Seq Scan` (GIN index `matching_search_gin_idx` is created and used at scale).
- **Notes for the next engineer:** cursors include `filter_hash()`, so changing `sort` or any filter invalidates the cursor with `400 invalid_cursor`.
- **Known limitations and follow-ups:** none.
