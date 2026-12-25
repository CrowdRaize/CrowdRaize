# Module: Founder & Investor Dashboards and Workspace Sync (DASH)

## 0. Instructions to the Implementer
All features of this module are implemented and tested. Do not add features. Your job: run end-to-end pipeline checks across the features, finalise the architecture file, and write the module report.
Before starting, confirm every backend feature in `progress.md` is ✅ **and** the DASH test README row is ✅ with its gate met (DASH-T01 … DASH-T127 passing). DASH-F07 to F09 are the frontend engineer's and are not checked. If anything is missing, stop and report.
The module's tests live in `tests/README.md` (A-33). This file adds only the cross-feature pipeline checks in Section 4.

## 1. Module Overview
DASH turns contract records and ledger postings into the founder and investor dashboards (held payment, released, fees, committed amount, active investors, deals, ROI, portfolio health), connects founders' Jira and Notion workspaces with read-only OAuth, syncs them through MCP with single-use grants and the AI service, serves the progress panels and the Jira health indicator to investors with a relationship, and pushes `dashboard.invalidate` so clients refetch live. Pitch views and round details are read through hooks that PITCH must fill; the portfolio value is deliberately not built (DASH-Q1).

### Final public interface
- **HTTP (`/api/v1`)**: `GET /dashboards/founder`, `GET /dashboards/investor`, `POST /integrations/oauth/start`, `GET /integrations/oauth/callback` (browser redirect), `GET /integrations/connections`, `DELETE /integrations/connections/{id}`, `GET|PUT /integrations/connections/{id}/resources`, `POST /integrations/connections/{id}/sync`, `GET /startups/{id}/progress`, `GET /startups/{id}/progress/live`. **Internal**: `POST /internal/integrations/grants/redeem`. **AI service**: `POST /v1/mcp/sync`. **WS**: `dashboard:{user_id}`, `progress:{startup_id}`.
- **Python**: `dashboards.money.contract_money`, `ledger.sum_postings_grouped`, `dashboards.hooks.register_pitch_views_provider/register_round_provider/register_indicator_provider`, `integrations.progress.can_view/for_assistant/latest_snapshots`, `integrations.health.indicator`, `integrations.tokens.ensure_fresh`, `dashboards.push.invalidate`.
- **Beat**: `integrations.schedule_syncs` (15 min), `integrations.live_refresh_tick` (15 s), `integrations.prune_snapshots` (daily). **Commands**: `measure_dashboard_push_latency`.
- **Events**: `integration.connected|disconnected|error|token_expired`, `integration.resources_changed`, `progress.updated`.

### How other modules consume it
ASST reads `progress.for_assistant` (and wraps the text as data); ADMN-F07 shows the same snapshots in the dispute workspace and pauses `mcp_jira` / `mcp_notion` through the provider registry; MOB-F04 listens to `dashboard.invalidate`; PITCH and MILE must provide the hooks listed in the architecture file (H1 to H3).

## 2. Feature Index

| Order | ID | Feature | Prompt file |
|---|---|---|---|
| 1 | DASH-F01 | Founder dashboard API | [features/DASH-F01-founder-dashboard-api.prompt.md](features/DASH-F01-founder-dashboard-api.prompt.md) |
| 2 | DASH-F02 | Investor dashboard API | [features/DASH-F02-investor-dashboard-api.prompt.md](features/DASH-F02-investor-dashboard-api.prompt.md) |
| 3 | DASH-F03 | Jira and Notion OAuth connections | [features/DASH-F03-jira-and-notion-oauth-connections.prompt.md](features/DASH-F03-jira-and-notion-oauth-connections.prompt.md) |
| 4 | DASH-F04 | MCP sync and progress snapshots | [features/DASH-F04-mcp-sync-and-progress-snapshots.prompt.md](features/DASH-F04-mcp-sync-and-progress-snapshots.prompt.md) |
| 5 | DASH-F05 | Progress API, live refresh and health indicator | [features/DASH-F05-progress-api-live-refresh-and-health-indicator.prompt.md](features/DASH-F05-progress-api-live-refresh-and-health-indicator.prompt.md) |
| 6 | DASH-F06 | Dashboard real-time wiring | [features/DASH-F06-dashboard-real-time-wiring.prompt.md](features/DASH-F06-dashboard-real-time-wiring.prompt.md) |
| — | DASH-F07 to F09 | Web dashboards, progress panels, integrations settings (FE) | frontend engineer |
| — | Tests | DASH test README | [tests/README.md](tests/README.md) |

## 3. Final Architecture
Update `architecture/dash-module.md` so every backend node is ✅ and matches the code, then copy its component and ER diagrams here. Major flows:

```mermaid
sequenceDiagram
  title Flow A: payment to refreshed dashboard
  participant P as FUND webhook
  participant E as events
  participant D as dashboards.push
  participant K as cache
  participant W as dashboard:{uid}
  participant C as client
  P->>E: payment.succeeded, phase.paid
  E->>D: users_for + sections
  D->>K: delete cached dashboards
  D->>W: dashboard.invalidate (coalesced)
  W-->>C: message
  C->>K: GET /dashboards/{role}
  K-->>C: fresh numbers from ledger
```

```mermaid
sequenceDiagram
  title Flow B: connect, sync, watch
  participant F as Founder
  participant C as Core
  participant A as AI service
  participant M as MCP server
  participant I as Investor
  F->>C: OAuth start + callback, pick resources
  C->>C: encrypted tokens, resources_changed
  C->>A: sync(grant)
  A->>C: redeem grant
  A->>M: read tools
  A-->>C: snapshot
  C-->>I: progress.updated on progress:{id}
  I->>C: GET progress (stale, indicator)
```

## 4. Full-Pipeline Checks
Write as `apps/core/crowdraise/dashboards/tests/test_dash_pipeline.py` (real Postgres, Redis, `drain()`, fake provider, fake OAuth, fake MCP server running the AI service app in-process).

| ID | Journey | Expected |
|---|---|---|
| P01 | A $100,000.00 contract end to end: sign → fund → cooling-off → ACTIVE → one milestone released → distribution of $5,000.00 → partial refund; read both dashboards after each step | every figure equals the contract statement and FUND fee endpoint at each step; founder `total_raised = held + released`; investor ROI by hand; ledger Σ 0 |
| P02 | Scale: 10 startups, 50 contracts, 500 ledger entries | both dashboards ≤ 30 queries and p95 < 400 ms uncached; progress ≤ 6 queries |
| P03 | Connect Jira and Notion (fake OAuth) → select resources → first sync starts by itself → investor opens progress | snapshots stored; `indicator` computed; `stale=false`; investor of another startup gets `404` |
| P04 | Token isolation sweep | scan Core logs, AI-service logs, audit rows, outbox payloads, API bodies and the AI-service process state (no token attribute on any object after the request) for the fake tokens, grants, states and verifiers: none found; the AI service never connects to Core's database |
| P05 | 20 viewers send the live hint and 3 ticks run within 60 s | one live sync per integration; `progress.updated` pushed once per sync |
| P06 | Failure path: pause `mcp_jira` (ADMN-F14 if built, else the fake provider switch) | syncs skipped silently; after 30 min the page shows `stale=true`, after 24 h `indicator=unknown`; resuming syncs recovers without manual steps |
| P07 | Real gateway round trip: WebSocket clients for `dashboard:{uid}` and `progress:{id}` (related investor) | `dashboard.invalidate` and `progress.updated` arrive; an unrelated user's subscription to either is refused |
| P08 | Hooks: none registered, then sample providers, then the real PITCH/MILE hooks if they exist | `null` before, values after; report which of H1 to H3 exist in the repo |
| P09 | Wording and privacy sweep over all DASH responses, notifications, OpenAPI and logs | no "escrow"/"custody"; no names, emails, issue text or page titles in audit rows, outbox payloads or logs |
| P10 | OpenAPI contract | schema validates; operations match the frontend spec's DASH API table; report the known differences (list envelopes, metric maps, extra fields, FE-only callback route) |
| P11 | Regression | `make test` passes for every module up to DASH |

## 5. Implementation Steps
1. Write the pipeline checks, reusing the README fixtures.
2. Run them. For each failure find the real defect, fix it in the owning feature in the smallest way, and add a regression test beside the README tests (ID `DASH-T12x` upward).
3. Re-run until the pipeline checks and the full suite are green; `manage.py ledger_check` exits 0.
4. Update `architecture/dash-module.md` (everything ✅), `progress.md` (module row ✅) and fill the report below.

## 6. Definition of Done
- [ ] P01–P11 written and passing; full backend suite green
- [ ] `architecture/dash-module.md` all ✅ and matching the code
- [ ] `progress.md`: every backend row, the test row and the module row ✅
- [ ] DASH-A1 … DASH-A18 reviewed and still accurate; DASH-Q1 … DASH-Q6 and the hook status H1 to H3 listed in the report for the project owner
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 7. Module Report (left blank; the Implementer fills this in)
- Final architecture and ER diagrams as built
- Commands run and real results (`make test`, `make lint`, `ledger_check`, pipeline file, latency command)
- Defects found and how they were fixed
- Deviations and open assumptions; the MCP tool names and Jira field ids that were not verified live; notes for ASST, ADMN, MOB, PITCH, MILE and the frontend engineer
- Known limitations and follow-ups
