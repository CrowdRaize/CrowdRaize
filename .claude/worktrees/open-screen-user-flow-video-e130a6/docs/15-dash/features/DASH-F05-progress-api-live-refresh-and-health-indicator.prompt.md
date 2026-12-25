# DASH-F05: Progress API, live refresh and health indicator

Module: DASH (Founder & Investor Dashboards and Workspace Sync)   Order: 5 of 6   Size: M
Depends on: DASH-F04, DASH-F02   Unlocks: DASH-F06, ASST-F01

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/dash-module.md` (DASH-A6, A13, A17 and hook H4) and the Implementation Reports of DASH-F02 (`hooks.register_indicator_provider`, `readers`), DASH-F04 (`ProgressSnapshot`, `sync_one`, the `progress.updated` event, schema `mcp_snapshot.v1.json`) and PLAT-F15 (`rt.publish`, `rt.register_authorizer`). Reuse them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All DASH tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Show investors (and the founder) how a startup is progressing without a Jira or Notion account: the latest sprint, completion, velocity, recent issues, Notion page statuses and milestone notes, with an honest freshness label and a rule-based Jira health indicator; keep it fresh while someone is watching and push changes live (spec M9 items 4–6, FR9.2.4, UIFR8.2–8.3, PER-2; module rules 7–10).

## 2. Context From Earlier Work
- DASH-F04: `ProgressSnapshot(startup, integration, provider, items, metrics, fetched_at, trigger)`, `Integration(status, resources, last_synced_at)`, task `integrations.sync_one(integration_id, trigger)`, event `progress.updated {startup_id, integration_id, provider, changed}`. Jira `metrics`: `sprint_name, sprint_start, sprint_end, sprint_completion_pct, completion_basis, velocity[{sprint, points}], open_issues, blockers[]`, `items` = recent issues. Notion `metrics`: `page_count, pages_by_status, milestone_notes[]`, `items` = pages.
- DASH-F02: `hooks.register_indicator_provider(fn)` and `hooks.indicator_for(startup_ids)` used by the investor cards.
- PLAT-F15: Core `rt.publish(channel, type, data)`, `rt.register_authorizer(prefix, fn(user_id, channel) -> bool)` (prefix `progress` is reserved), the gateway path `WS /ws/{channel}`.
- CNTR statuses: non-terminal means not `COMPLETED` or `TERMINATED`. NEGO deal statuses: `open, summary_pending, agreed, contracting, contracted, abandoned`.

## 3. Requirements

### Functional
1. **Access rule** `integrations/progress.py: can_view(user, startup_id) -> bool`, used by the REST endpoints, the live hint and the WebSocket authorizer: the user is active and either (a) the startup's owner, or (b) an investor who has a contract on that startup in a non-terminal state (`DRAFT` … `DISPUTED`) or a deal on it in `open, summary_pending, agreed` (module rule 10). Engineers and admins are not allowed (admins get workspaces through ADMN-F07 and `for_assistant`). All reads go through `dashboards.readers` additions (`has_contract_with_startup`, `has_deal_with_startup`).
2. **`GET /api/v1/startups/{id}/progress`** (`IsActiveUser`; `can_view` false or unknown startup → `404 not_found`; throttle `GlobalUserThrottle`, ≤ 6 queries):
   ```json
   {
    "startup_id": "…",
    "jira": {"sprint_name": "Sprint 14", "sprint_start": "2026-11-23T09:00:00Z", "sprint_end": "2026-12-07T17:00:00Z",
             "completion_pct": "62.5", "completion_basis": "points",
             "velocity": [{"sprint": "Sprint 11", "points": 21}], "open_issues": 17,
             "blockers": [{"key": "NS-212", "summary": "…"}],
             "recent_issues": [{"key": "NS-230", "summary": "…", "status": "In Progress", "assignee_name": "Dana L.", "updated_at": "…", "url": "https://northstar.atlassian.net/browse/NS-230"}]},
    "notion": {"page_count": 38, "pages_by_status": {"Done": 20, "In progress": 11, "No status": 7},
               "milestone_notes": [{"title": "Beta ready", "status": "Done", "updated_at": "…"}]},
    "indicator": "at_risk",
    "fetched_at": "2026-12-03T09:45:00Z",
    "stale": false,
    "connections": {"jira": "connected", "notion": null}
   }
   ```
   - `jira` / `notion` are `null` when that provider never produced a snapshot. The blocks come from the newest snapshot per (startup, provider), even when the integration is now `error` or `revoked` (history is kept, and then `stale` is true). `completion_pct` is a string with one decimal (or `null`).
   - `fetched_at` = the newest `fetched_at` across the shown snapshots (`null` without data). `stale` = true when any shown snapshot is older than 30 minutes or its integration is not `connected`; `false` when there is no data. `connections` = the integration `status` per provider or `null` when there is no row.
   - `indicator` = `health.indicator(...)` over the Jira snapshot (rule 9 and 8), `unknown` without Jira data.
   - All text values are returned as plain strings; the response never contains tokens, resource ids of the founder's account or the integration id.
3. **`GET /api/v1/startups/{id}/progress/live`**: same access rule (`404` otherwise). Registers interest: Redis sorted set `progress:interest` with member `startup_id` and score `now + 300` (refreshes the score). Returns `200 {"ok": true, "expires_in": 300}`. Throttle 30 per minute per user. This is the live-refresh trigger (DASH-A6).
4. **Live ticker.** Beat `integrations.live_refresh_tick` every 15 seconds: remove expired members of `progress:interest`; for each remaining startup, for each of its `connected` integrations with resources, enqueue `sync_one(integration_id, "live")` when `SET integ:live:{integration_id} NX EX 60` succeeds (so at most one live poll per integration per 60 s) and no sync is running (the F04 lock). At most 50 enqueues per tick. Live syncs never touch the founder's on-demand limit.
5. **Push.** Subscribe to `progress.updated`: after commit `rt.publish(f"progress:{startup_id}", "progress.updated", {"startup_id", "provider", "fetched_at", "changed"})`. Register the authorizer `rt.register_authorizer("progress", fn)` where the channel suffix must be a UUID and `can_view(user_id, startup_id)` must be true; anything else is denied.
6. **Health module** `integrations/health.py` (pure functions, no I/O except the one batch query):
   - `indicator(metrics: dict | None, fetched_at: datetime | None, now: datetime) -> str` returns one of `on_track, at_risk, off_track, unknown`:
     1. `unknown` when `metrics` is missing, `fetched_at` is more than 24 hours before `now`, there is no active sprint (`sprint_completion_pct`, `sprint_start` or `sprint_end` is null, or `sprint_end <= sprint_start`).
     2. `elapsed_pct = clamp((now − sprint_start) / (sprint_end − sprint_start) × 100, 0, 100)` and `delta = sprint_completion_pct − elapsed_pct` (all `Decimal`). `delta >= −10` → `on_track`; `−25 <= delta < −10` → `at_risk`; `delta < −25` → `off_track`.
     3. Velocity downgrade: with at least 4 entries in `velocity`, `latest = velocity[-1].points`, `mean = average(velocity[-4:-1])`; when `mean > 0` and `latest < mean × 0.70` (strictly more than 30% below) lower the level once (`on_track → at_risk`, `at_risk → off_track`, `off_track` stays). Fewer than 4 entries or `mean == 0` → no downgrade.
   - `indicator_for_startups(startup_ids) -> dict[UUID, str]`: one query for the newest Jira snapshot per startup (`DISTINCT ON`) joined to its integration; a startup whose Jira integration is missing or `revoked` is `unknown`; everything else is computed with `indicator(...)`. Registered in `IntegrationsConfig.ready()` with `hooks.register_indicator_provider(...)`, which switches the investor cards from `unknown` to real values.
7. **Assistant and admin read** `progress.for_assistant(startup_id) -> dict | None`: the same payload as the REST endpoint without any access check (the caller enforces its own rule: ASST uses its allowed startup set, ADMN-F07 uses admin permissions). Plus `progress.latest_snapshots(startup_id)`. Docstring and architecture note: callers must wrap any text from it in `<data source="jira|notion">` blocks before it reaches an LLM (hook H4).
8. OpenAPI for both endpoints with the example. Logging: startup and integration ids and counts only.

### Business and validation rules
- Investors without a relationship, other investors, engineers and strangers get `404 not_found`, never `403` (existence is not revealed).
- Freshness: scheduled data older than 30 minutes is `stale` (the schedule runs every 15 minutes); older than 24 hours or no connection means `indicator = unknown` (module rule 8). A failed or paused sync therefore turns into "Data may be out of date" and later "No recent data" without any extra code.
- The indicator is rule-based and carries no AI label and no advice (LI-11).
- Live polling is at most once per 60 s per integration however many people watch.

### Non-functional
- Progress endpoint p95 < 150 ms (no cache); ticker tick < 200 ms with 50 interested startups.

### Out of scope
- Dashboard pushes (F06), the progress page (F08), the assistant (ASST), the ADMN workspace (ADMN-F07).

## 4. Design
- **The HTTP hint, not socket presence, drives live refresh** because the gateway does not report subscriptions; the frontend already re-sends the hint every 5 minutes.
- **Snapshot history is shown after disconnect**, flagged stale, so an investor does not lose context when a founder reconnects later.
- **Pure `indicator` function**: the boundaries (−10, −25, 30%) are the acceptance criteria and must be testable without a database.

## 5. Architecture Diagrams

```mermaid
flowchart TB
  UI[Progress page] -->|GET progress| P[progress endpoint]
  UI -->|GET live hint, every 5 min| H[interest zset TTL 300 s]
  UI -->|WS progress:id| G[gateway]
  T[tick every 15 s] --> H
  T -->|1 per 60 s per integration| S[sync_one live]
  S -->|progress.updated| E[event]
  E --> G
  P --> A[can_view]
  P --> I[health.indicator]
```

```mermaid
flowchart LR
  D[delta = completion − elapsed] --> OT{delta ≥ −10}
  OT -- yes --> ON[on_track]
  OT -- no --> AR{delta ≥ −25}
  AR -- yes --> AT[at_risk]
  AR -- no --> OF[off_track]
  ON --> V{latest < 70% of mean of previous 3}
  AT --> V
  V -- yes --> DG[one level worse]
```

## 6. Implementation Steps
1. Add the readers, `can_view`, the `progress` payload builder and the two endpoints.
2. Write `health.py` and register the indicator provider.
3. Add the interest set, the live ticker and its beat entry.
4. Add the `progress.updated` subscriber and the `progress` authorizer.
5. Add `for_assistant` and `latest_snapshots`.
6. Run `make lint`, `make test`; do the manual checks.
7. Update `architecture/dash-module.md`, `progress.md` and Section 9.

## 7. Done when
- [ ] `make lint` is clean, migrations apply (none expected) and `make test` passes (no new tests are required for this feature).
- [ ] Manual check with a snapshot from the fake MCP server: the founder owner and an investor with a `DRAFT`/`ACTIVE` contract both get `200`; an investor with only an `open` deal gets `200`; an investor whose deal is `abandoned`, a second investor, an engineer, an admin and a stranger get `404`.
- [ ] Manual check: `fetched_at` 29 minutes ago → `stale=false`; 31 minutes ago → `stale=true`; after `DELETE` of the integration the blocks remain and `stale=true`, `connections.jira="revoked"`; 25 hours old → `indicator="unknown"`.
- [ ] Shell checks of `health.indicator` (sprint 10 days, now = day 6 → elapsed 60.0): completion 50.0 → `on_track` (delta −10.0 exactly); 49.9 → `at_risk`; with now = day 7.5 (elapsed 75.0) completion 50.0 → `at_risk` (delta −25.0 exactly) and 49.9 → `off_track`; velocity `[10,10,10,7]` with an on-track sprint → stays `on_track` (exactly 30% below), `[10,10,10,6.9]` → `at_risk`; the same velocity on an `at_risk` sprint → `off_track`; three sprints only or mean 0 → no downgrade; no active sprint → `unknown`.
- [ ] Manual check: `GET …/progress/live` returns `200`, the member is in `progress:interest`; running the tick enqueues one live sync per connected integration, a second tick within 60 s enqueues none; after 5 minutes without a hint the member is removed and the tick does nothing.
- [ ] Manual check: a `progress.updated` event after `drain()` publishes on `progress:{startup_id}` (assert with the `rt` test spy); the authorizer allows a related investor and denies an unrelated one and a malformed channel.
- [ ] Manual check: the investor dashboard (F02) now shows real indicators for startups with Jira snapshots instead of `unknown`.
- [ ] `progress.for_assistant(startup_id)` returns the payload for a startup the caller cannot view (no access check by design) and `None` when nothing is connected.
- [ ] `/api/v1/schema` lists both endpoints with the example; responses contain no token or integration id.

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/dash-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] `progress.md` updated
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report (left blank; the Implementer fills this in)
- Files created/modified (with one-line purpose each)
- Public interface as actually built (signatures/routes), including any deviations from Section 4 and why
- Commands run and real results (`make lint`, `make test` summary line, manual checks)
- Notes for the next engineer: how to call and extend this feature, pitfalls
- Known limitations and follow-ups
