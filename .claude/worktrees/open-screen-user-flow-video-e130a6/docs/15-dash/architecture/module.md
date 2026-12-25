# Module 15 DASH: Founder & Investor Dashboards and Workspace Sync

Build order: **15** of 19  ·  Code: `DASH`  ·  Features: 9 (6 backend + 3 FE)  ·  Spec source: M9 (FE-1–FE-5; FR9.2.1–9.2.4; BO-8; UIFR4.1–4.4, UIFR8.1–8.3; PER-2; LI-4); updated 2026-12-03 with the frontend engineer's mockup review (`crowdraise-frontend-spec/reviews/mockup-vs-backend-2026-12-03.md`)

Status: prompts generated 2026-12-03. Features F07–F09 are marked (FE): they are built by the frontend engineer from the frontend spec and get no Implementer prompt file. This file was hand-edited after the data-driven render (`tools/data/m15_dash.py` was not updated).

## 1. Purpose

Give founders and investors role-specific dashboards whose numbers come straight from contract records and ledger postings, connect founders' Jira and Notion workspaces through OAuth and MCP (read-only), sync progress on a schedule and live, compute a Jira health indicator, and show progress panels to investors who have no Jira or Notion account.

## 2. Scope

- Founder dashboard aggregation (FR9.2.1, UIFR4.1–4.4), now also: committed amount, active investors, deal counts, per-startup round details and pitch-view counts (both through hooks, see §7 rules 12–13).
- Investor dashboard aggregation with ROI, refunded amount, per-investment money breakdown, deals awaiting review and portfolio health (FR9.2.2, UIFR8.1).
- Jira (Atlassian OAuth 2.0 3LO) and Notion OAuth connect/disconnect with encrypted tokens and resource selection (FR9.2.3, LI-4).
- MCP clients in the AI service with single-use token grants; scheduled (15 min) and on-demand sync into `ProgressSnapshot` (PER-2).
- Live refresh (≤1 MCP poll per 60 s per startup while a progress page is open) and WS push.
- Jira health indicator (FR9.2.4).
- Progress API with relationship-based access (UIFR8.2–8.3).
- Dashboard real-time wiring (`dashboard.invalidate`).
- Web founder dashboard, investor dashboard with progress panels, integrations settings (FE).

### Not in scope

- Write access to Jira/Notion (never).
- Project tools other than Jira and Notion (§1.2).
- Portfolio value / per-startup value: no valuations exist in the product. Not built; open question DASH-Q1 for Raza.
- Pitch view tracking, funding-round fields and a cross-contract milestones list: they belong to PITCH and MILE. DASH only consumes them through hooks (architecture file, "Hooks DASH needs from other modules").

## 3. Dependencies

| Module | What this module uses from it |
|---|---|
| 01 PLAT | encryption (F11), providers (F09), AI client and service JWTs (F13), real-time (F15), notifications (F16), settings (F20), jobs, events, audit |
| 02 AUTH | roles, `IsActiveUser`, `HasRole` |
| 04 PITCH | startups, ownership |
| 09 NEGO | deals and summaries (pending offers, awaiting review) |
| 10 CNTR | contract states, transitions history |
| 12 FUND | ledger, held payment, funding phases, `fees` |
| 13 MILE | milestones, releases |
| 14 DIST | distributions and allocations (returns) |

Used by: ASST (progress snapshots, `progress.for_assistant`), ADMN (workspace, integration pause), MOB.

## 4. User stories

- As a founder, I see total raised, held payment, released, platform fees deducted, committed amount, active investors, active contracts and pending offers; my startup cards with funding progress, round details and pitch views; a contracts panel with countdowns; a milestone timeline; a funding chart and recent activity.
- As a founder, I connect Jira and Notion, pick which projects/databases belong to which startup, and disconnect at any time.
- As an investor, I see capital deployed, released, held payment balance, fees paid, total returns, ROI and portfolio health, with investment cards that show what I put in, what is held and what came back, plus a Jira indicator.
- As an investor, I open a startup's progress panel (sprint, completion, velocity, recent issues, Notion page statuses and milestone notes) without a Jira or Notion account.
- As both, the dashboards update live when contracts, payments, milestones, distributions, deals or progress change.

## 5. Features

| # | ID | Feature | Size | Depends on | Spec |
|---|---|---|---|---|---|
| 1 | DASH-F01 | Founder dashboard API | M | DIST-F06, MILE-F08 | FR9.2.1, UIFR4.1–4.4 |
| 2 | DASH-F02 | Investor dashboard API | M | DASH-F01 | FR9.2.2, UIFR8.1 |
| 3 | DASH-F03 | Jira and Notion OAuth connections | M | PITCH-F01, PLAT-F11 | FR9.2.3, LI-4, SI-8 |
| 4 | DASH-F04 | MCP sync and progress snapshots | M | DASH-F03, PLAT-F14 | FR9.2.3, CI-3 |
| 5 | DASH-F05 | Progress API, live refresh and health indicator | M | DASH-F04, DASH-F02 | FR9.2.4, UIFR8.2–8.3, PER-2 |
| 6 | DASH-F06 | Dashboard real-time wiring | S | DASH-F05, CNTR-F03 | §8 M9.6 |
| 7 | DASH-F07 | Web founder dashboard (FE) | M | DASH-F06, MILE-F09 | UIFR4.1–4.4 |
| 8 | DASH-F08 | Web investor dashboard and progress panels (FE) | M | DASH-F07 | UIFR8.1–8.3 |
| 9 | DASH-F09 | Web integrations settings (FE) | S | DASH-F08 | §12 Integrations settings |

### DASH-F01: Founder dashboard API  (M)

- **Description:** One endpoint returning founder metrics (with the new committed, active investors, deal counts and pitch views), startup cards (status, funding progress, round details, offers with deal links, PoC), contracts panel with current milestone and next deadline, milestone timeline, funding series and recent activity. Also adds the shared money aggregator and the hook registry other modules use.
- **Inputs:** `GET /dashboards/founder`.
- **Outputs:** `{as_of, metrics, startups[], contracts[], milestones_timeline[], funding_series[], activity[]}`.
- **Key rules:** §7 rules 1–2, 6, 11–13. Depends on: DIST-F06, MILE-F08 · Unlocks: DASH-F02.
- **Prompt file:** `features/DASH-F01-founder-dashboard-api.prompt.md`

### DASH-F02: Investor dashboard API  (M)

- **Description:** Investor metrics, ROI, deal counts, portfolio health and investment cards (money breakdown, next milestone, last distribution, indicator).
- **Inputs:** `GET /dashboards/investor`.
- **Outputs:** `{as_of, metrics, portfolio_health, investments[]}`.
- **Key rules:** §7 rules 3, 11. Indicator `unknown` until DASH-F05 registers its provider. Depends on: DASH-F01 · Unlocks: DASH-F05.
- **Prompt file:** `features/DASH-F02-investor-dashboard-api.prompt.md`

### DASH-F03: Jira and Notion OAuth connections  (M)

- **Description:** OAuth start/callback with state + PKCE, encrypted token storage and refresh, connection list, resource listing and selection, disconnect.
- **Inputs:** OAuth and connection endpoints.
- **Outputs:** `Integration` rows; events `integration.connected`, `integration.error`, `integration.token_expired`, `integration.disconnected`.
- **Key rules:** §7 rules 4–5. Founder owner of the startup only; provider adapters behind `WorkspaceOAuthProvider` with fakes. Depends on: PITCH-F01, PLAT-F11 · Unlocks: DASH-F04.
- **Prompt file:** `features/DASH-F03-jira-and-notion-oauth-connections.prompt.md`

### DASH-F04: MCP sync and progress snapshots  (M)

- **Description:** Single-use grants, AI-service MCP clients for Atlassian remote MCP (Jira) and Notion MCP, normalisation into `ProgressSnapshot`, scheduled and on-demand sync jobs.
- **Inputs:** Beat task, `POST /integrations/connections/{id}/sync`.
- **Outputs:** Snapshots; `progress.updated` events.
- **Key rules:** §7 rules 6–7. Integration content is stored as plain text and wrapped as data by every later LLM consumer. Depends on: DASH-F03, PLAT-F14 · Unlocks: DASH-F05, ADMN-F07.
- **Prompt file:** `features/DASH-F04-mcp-sync-and-progress-snapshots.prompt.md`

### DASH-F05: Progress API, live refresh and health indicator  (M)

- **Description:** Progress endpoint with access rules and freshness, the live-refresh hint and ticker, the `progress:` channel authorizer, and the Jira health indicator used by investor cards.
- **Inputs:** `GET /startups/{id}/progress`, `GET /startups/{id}/progress/live`, WS subscriptions.
- **Outputs:** `{jira, notion, indicator, fetched_at, stale, connections}`.
- **Key rules:** §7 rules 7–10. Depends on: DASH-F04, DASH-F02 · Unlocks: DASH-F06, ASST-F01.
- **Prompt file:** `features/DASH-F05-progress-api-live-refresh-and-health-indicator.prompt.md`

### DASH-F06: Dashboard real-time wiring  (S)

- **Description:** Push dashboard-relevant domain events to `dashboard:{user_id}` as `dashboard.invalidate {sections[]}` (coalesced) and clear the user's dashboard cache first, so a refetch after the push is never stale.
- **Inputs:** Domain events.
- **Outputs:** WS messages.
- **Key rules:** event → section map in the architecture file. Depends on: DASH-F05, CNTR-F03 · Unlocks: DASH-F07, MOB-F04.
- **Prompt file:** `features/DASH-F06-dashboard-real-time-wiring.prompt.md`

### DASH-F07 / F08 / F09 (FE)

Web founder dashboard (UIFR4.1–4.4), investor dashboard and progress panels (UIFR8.1–8.3) and integrations settings. Owner: frontend engineer (frontend spec `modules/15-dash.md`). No Implementer prompt file.

## 6. Data entities

| Entity | Fields | Notes |
|---|---|---|
| Integration | id, startup, founder, provider {jira, notion}, enc_access_token, enc_refresh_token, token_expires_at, scopes[], account_ref (cloud_id / workspace_id), account_name, resources[{id, name, type}], status {connected, error, revoked}, last_synced_at, last_error, consecutive_failures | §7; tokens encrypted (PLAT-F11). Unique (startup, provider). |
| OAuthState | id, user, startup, provider, state (unique), code_verifier (encrypted), expires_at (10 min), consumed_at | CSRF/PKCE. |
| McpGrant | id, integration, token_hash, expires_at (60 s), consumed_at | Single-use grant for the AI service (§5.3). |
| ProgressSnapshot | id, startup, integration, provider, items[], metrics{sprint_name, sprint_start, sprint_end, sprint_completion_pct, velocity[{sprint, points}], open_issues, blockers[], pages_by_status{}, milestone_notes[], recent_issues[]}, fetched_at, trigger {scheduled, manual, live} | §7. Latest per (startup, provider) is the current one; older rows are pruned after 30 days. |

DASH stores no dashboard numbers (rule 1).

### Relationships

```mermaid
erDiagram
  STARTUP ||--o{ INTEGRATION : "connects"
  INTEGRATION ||--o{ MCP_GRANT : "issues"
  INTEGRATION ||--o{ PROGRESS_SNAPSHOT : "syncs"
  USER ||--o{ OAUTH_STATE : "starts"
```

## 7. Business rules

1. Every dashboard number is computed from contract records and ledger postings at request time (or a ≤30 s cache keyed by user, cleared by DASH-F06 before each push); no separately stored totals.
2. **Founder metrics** (all USD today; money values are `{currency: amount_minor}` maps): `total_raised` = held + released = funded − refunded across own contracts (A, DASH-A3); `held_balance` = Σ held payment balances; `released` = Σ released gross; `fees_deducted` = Σ founder fee taken from releases; `refunded`; `committed` = Σ `terms_snapshot.investment_amount` of committed contracts; `active_contracts` = count of committed contracts; `active_investors` = distinct investors on committed contracts; `pending_offers` = deals in {open, summary_pending}; `deals` = counts by status {open, summary_pending, agreed, contracting}.
3. **Investor metrics:** `deployed` = Σ payments in by the investor (phase amounts, excluding the platform fee and processing cost, net of ACH returns, not reduced by refunds); `released`; `held_balance`; `fees_paid` = investor platform fees net of fee refunds; `refunded`; `total_returns` = Σ distribution allocations `sent` to the investor; `roi_pct` = `total_returns / (deployed − refunded) × 100`, half up to 2 dp, `"0.00"` when the denominator ≤ 0; `startups_count`; `deals` counts; `awaiting_my_review` = deals in `summary_pending` whose current summary the investor has not confirmed.
4. **"Committed"** (A, DASH-A4): a contract is committed from the moment both parties have signed (`AWAITING_FUNDING`) until it ends: states `AWAITING_FUNDING, PARTIALLY_FUNDED, COOLING_OFF, ACTIVE, DISPUTED`. Funding is shown separately (`funded`, `held`).
5. OAuth: Jira scopes `read:jira-work read:jira-user offline_access`; Notion read-only capability; state + PKCE validated; tokens encrypted; Jira tokens refreshed on expiry; refresh failure → status `error` + `integration.token_expired` notification.
6. Disconnect revokes tokens at the provider where supported, deletes stored tokens, status `revoked`; snapshots retained but marked stale.
7. AI service never stores tokens: Core issues a 60-second single-use `McpGrant`; the AI service exchanges it at `POST /internal/integrations/grants/redeem`, uses the token for one sync, discards it. Sync: beat every 15 min per connected integration with selected resources; on demand `POST /integrations/connections/{id}/sync` (founder, max 1/min); live refresh: while a progress page has sent a live hint in the last 5 min, poll at most once per 60 s per integration and push `progress.updated`.
8. Freshness: a snapshot older than 30 min is `stale`; older than 24 h or no connection → indicator `unknown`.
9. Jira indicator: `expected_pct` = elapsed sprint time %; `delta = sprint_completion_pct − expected_pct`; delta ≥ −10 → on_track; −25 ≤ delta < −10 → at_risk; delta < −25 → off_track; then downgrade one level if the latest velocity is more than 30% below the mean of the previous 3 sprints (needs ≥4 sprints of data).
10. Progress access: founder owner, or an investor with a non-terminal contract or a deal in {open, summary_pending, agreed} on that startup; everyone else → 404.
11. Fees: the investor dashboard shows platform fees paid; the founder dashboard shows fees deducted from releases; both from postings.
12. **Round details** (hook): `round {round_type, opens_on, closes_on, days_remaining, is_active}` per startup card. Needs fields PITCH does not have (DASH-Q2). Until a round provider is registered, `round` is `null`.
13. **Pitch views** (hook): per startup and total for the last 180 days. Needs view tracking in PITCH (DASH-Q3). Until a provider is registered, `pitch_views` is `null`.

## 8. Draft public interface

Routes are under `/api/v1` unless they start with `/health`, `/internal`, `/ws` or `/v1` (AI service). Conventions are in `02-implementer-instructions.md`.

- `GET /dashboards/founder`, `GET /dashboards/investor`
- `POST /integrations/oauth/start {provider, startup_id}` → `{authorize_url}`, `GET /integrations/oauth/callback?code=&state=` (browser redirect, no JWT)
- `GET /integrations/connections?startup_id=`, `DELETE /integrations/connections/{id}`, `GET /integrations/connections/{id}/resources`, `PUT /integrations/connections/{id}/resources {resource_ids[]}`, `POST /integrations/connections/{id}/sync`
- `GET /startups/{id}/progress`, `GET /startups/{id}/progress/live` (subscribe hint), `WS /ws/progress:{startup_id}`
- Internal: `POST /internal/integrations/grants/redeem` (service JWT from the AI service)
- AI service: `POST /v1/mcp/sync {provider, grant, resources}` → normalised snapshot
- Events: `integration.connected`, `integration.error`, `integration.token_expired`, `integration.disconnected`, `progress.updated`
- Python: `dashboards.hooks.register_pitch_views_provider/register_round_provider`, `progress.for_assistant(startup_id)`, `progress.health.indicator(...)`

## 9. Acceptance criteria

- [ ] Dashboard numbers equal sums over ledger and contract fixtures (scenario test), and equal MILE's contract statement and FUND's `fees.collected` per contract.
- [ ] A changed Jira issue (fake MCP server) appears within one sync interval with a correct freshness label.
- [ ] Investors without a relationship get 404 on progress.
- [ ] Health indicator boundaries (−10, −25, 30% velocity drop) are tested.
- [ ] A refetch after `dashboard.invalidate` never returns pre-event data.

## 10. Assumptions and open points

See `architecture/dash-module.md` (DASH-A1 …, DASH-Q1 …) and `00-overview.md` §3: A-03.
