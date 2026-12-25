# DASH module architecture (living document)

The Implementer updates this file after every feature: change the feature's node from `⬜ planned` to `✅ built`, add components, edges and data that really exist, and correct anything that differs from the plan. DASH-F07, F08 and F09 (web dashboards, progress panels, integrations settings) are built by the frontend engineer (A-31) and shown for context only.

## Test pattern for this module

DASH feature files do **not** ask for new automated tests (A-33). Each feature ends with a short "Done when" checklist (Section 7): the code is built as specified, migrations apply, `make lint` passes, the existing suite (`make test`) stays green, and a few manual API/shell checks work. After the last backend feature (DASH-F06) the Implementer receives `tests/README.md`, which writes and runs the tests for all DASH features together (Core and AI service). Then `dash.module.prompt.md` runs the pipeline checks.

## Rules from spec v1.5 that shape this module

| Rule | What it means here |
|---|---|
| Numbers come from records (M9, BO-8, rule 1) | No stored totals. Money is derived from ledger postings and contract rows at request time. One aggregator (`dashboards/money.py`) serves both dashboards so the two can never disagree. |
| Held payment, not escrow (`[PAY]`, §16) | Labels and keys say "held payment" / `held_balance`. The words "escrow" and "custody" never appear in responses, notifications or logs. |
| Platform fee (D-35) | Founder sees `fees_deducted` (1% taken from releases), investor sees `fees_paid` (1% added to payments, net of refunded fee share). |
| LI-4 / SEC-6 | Jira and Notion access is read-only. Tokens are encrypted at rest, never returned by any endpoint, never logged and never held by the AI service beyond one sync. |
| LI-11 | DASH makes no recommendations. The Jira indicator is a rule-based status, not advice; it carries no AI label because no model is involved. |
| Relationship-based access (UIFR8.2) | Progress is visible to the founder owner and to investors with a non-terminal contract or an open / summary_pending / agreed deal. Everyone else gets 404. |
| US market, USD only (A-05, A-15) | Money values are still `{currency: amount_minor}` maps (OQ-FE-75 default) so the web app never has to change if another currency is ever allowed. They are never summed across currencies. |
| Integrations behind providers (§9 of the implementer instructions) | OAuth and MCP calls go through `providers.get(...)` so ADMN's integration pause (`mcp_jira`, `mcp_notion`) and circuit breakers apply and tests use fakes. |

## Module assumptions (DASH-A1 …)

Local to DASH (not in `00-overview.md`). They fill gaps in the spec or in other modules' plans.

| ID | Assumption | Why |
|---|---|---|
| DASH-A1 | Two Django apps: `crowdraise.dashboards` (F01, F02, F06: aggregator, readers, hooks, cache, push) and `crowdraise.integrations` (F03–F05: Integration, OAuthState, McpGrant, ProgressSnapshot, adapters, sync, progress API, health). The layout list in `02-implementer-instructions.md` §4 names `dashboards` and `integrations`; both are used as listed. | One app per domain area. |
| DASH-A2 | **Metric shapes follow the OQ-FE-75 defaults**: every money metric is a map `{"USD": amount_minor}` (empty map `{}` when there is nothing, never `null`); counts are integers; `roi_pct` is a map of 2-dp strings; `activity` items are `{kind, text, at, link}`; `portfolio_health` is `{worst, counts{on_track, at_risk, off_track, unknown}}`; `dashboard.invalidate` sections are listed below; the live hint lasts 5 minutes; the OAuth callback redirects the browser to `{FRONTEND_BASE_URL}/startups/{id}/integrations/callback?provider=&status=&reason=`; a second connect returns `409 already_connected`. This closes OQ-FE-75. | The frontend builds to those defaults. |
| DASH-A3 | **Founder `total_raised` = held + released = funded − refunded** (funded = phase amounts paid in, net of ACH returns, excluding the investor fee and processing cost). `module.md` (rule 2) said "Σ payments in"; the two are equal until a refund happens. After a refund the refunded money is no longer raised, so a terminated and refunded contract does not inflate the founder's tile or progress bar. The investor's `deployed` stays gross of refunds as rule 3 says, with `refunded` shown beside it. **One constant** (`dashboards/money.py: FOUNDER_RAISED_NET_OF_REFUNDS = True`) flips it back. Raza to confirm (DASH-Q4). | Spec §M9 says only "total raised". |
| DASH-A4 | **"Committed"** = a contract that both parties have signed and that has not ended: `AWAITING_FUNDING, PARTIALLY_FUNDED, COOLING_OFF, ACTIVE, DISPUTED` (the same set as `active_contracts`, so the numbers always agree). `committed` amount = Σ `terms_snapshot.investment_amount` of those contracts (the agreed amount, whether paid yet or not; excludes fees). `active_investors` = distinct investors on committed contracts. DRAFT and PENDING_SIGNATURES are not committed; COMPLETED and TERMINATED no longer are. Raza to confirm (DASH-Q5). | The mockup shows "12 committed" with no definition. |
| DASH-A5 | Cache: the dashboards use the Django cache with a 30 s TTL keyed `dash:{role}:{user_id}`. DASH-F06 deletes that key *before* it publishes `dashboard.invalidate`, so a refetch after a push is always fresh. The frontend spec assumes "up to 30 s late"; this is strictly better. | A push that is followed by a stale read looks broken. |
| DASH-A6 | The live-refresh trigger is the HTTP hint `GET /startups/{id}/progress/live` (5 min lifetime), not WebSocket subscriptions: PLAT-F15's gateway does not report who is subscribed to `progress:` channels. `module.md` said "while ≥1 socket subscribes"; the frontend already sends the hint on mount and every 5 min. The ticker polls at most once per 60 s per integration. | No presence data for `progress:`. |
| DASH-A7 | The AI service's MCP sync is **deterministic** (no LLM call): it calls MCP tools and normalises results with code. This removes AI cost and a prompt-injection path. Text from Jira and Notion is stored as plain text with length caps and control characters stripped. **Every later LLM consumer (ASST-F02/F03, ADMN-F07) must wrap snapshot text in `<data source="jira">…</data>` blocks** (implementer instructions §5.9); this file lists it under "Hooks other modules must call". | CI-3, SEC-6, LI-7. |
| DASH-A8 | Jira access tokens expire (about 1 h) and are refreshed with the refresh token (rotating). Notion public-integration tokens do not expire and have no refresh token; `token_expires_at` is null for Notion and refresh is a no-op. | Provider behaviour; module rule 4 says "refresh on expiry". |
| DASH-A9 | OAuth for workspaces uses its own interface `WorkspaceOAuthProvider` (registered as `oauth_atlassian` and `oauth_notion`, fake `FakeWorkspaceOAuth`). AUTH-F06's `OAuthProvider.exchange_code` returns only a verified identity, which is not what DASH needs (tokens, refresh, resources, revoke). §9 of the implementer instructions reserves `oauth_<provider>` names; DASH keeps the names and documents the different interface. | Different job than sign-in. |
| DASH-A10 | List endpoints return the PLAT envelope: `GET /integrations/connections` and `GET /integrations/connections/{id}/resources` return `{results, next_cursor: null}`. The frontend spec's API table shows bare arrays (`[Integration]`, `[{id, name, type, selected?}]`); same flag as FUND-A11. The frontend engineer must read `.results`. | `02-implementer-instructions.md` §5.2: cursor pagination everywhere. |
| DASH-A11 | The OAuth callback is a browser redirect without a JWT. The `OAuthState` row identifies the user. The endpoint is `AllowAny`, throttled by IP (`AuthIPThrottle`), single-use, and always answers with a 302 to the web app (success or error). | A browser navigation cannot send `Authorization`. |
| DASH-A12 | Founder on-demand sync is 1 per minute per integration (`429 rate_limited`, `details.retry_after`). Live and scheduled syncs do not count against it. | Module rule 7. |
| DASH-A13 | Indicator rules use Jira only. A startup with Notion only (or Jira without an active sprint) has indicator `unknown`. Velocity points are story points of issues completed in each closed sprint, oldest first, last 8. | Spec rule 9 is about sprints. |
| DASH-A14 | What counts as a Notion "milestone note" is not in the spec: a page in a selected database that has a property named `Milestone` that is a checked checkbox, a non-empty select or non-empty text. Returned as `{title, status, updated_at}`, newest 10. Raza to confirm the convention founders should use (DASH-Q6). | Gap. |
| DASH-A15 | The Atlassian and Notion MCP tool names and Jira field ids (story points, sprint) are kept in one mapping file `apps/ai/app/mcp/tool_map.py` with documented defaults. The spec itself says MCP formats are "not verified live"; the Implementer builds against recorded fixtures and the first live test may need only a change in that file. | §14 status note for M9. |
| DASH-A16 | Activity feed sources (rule: "audit/transition history, last 20"): `ContractTransition`, paid `FundingPhase`, `Release`, decided `Milestone`, sent `DistributionAllocation`, new `Deal`. Audit rows are hash-chained and hold ids only, so they are not used for text. Texts come from fixed templates (see DASH-F01). | Audit has no human text (A-30). |
| DASH-A17 | `dashboard.invalidate` pushes are coalesced: at most one message per user per second, with the union of sections. Target: the client sees the push within 3 s of the event (CNTR's own `contract.state` push keeps its 2 s budget and stays as it is). | Avoid event storms when one payment touches five sections. |
| DASH-A18 | Pitch views and round details come through registered providers (hooks); until PITCH registers them the response carries `null` for those fields, not zero and not an invented value. | Not in PITCH's plan; see requests below. |

## Open points for Raza (DASH-Q …)

| ID | Question | Default built | Needed from |
|---|---|---|---|
| DASH-Q1 | **Portfolio value and per-startup "Value"** (investor mockup: $245,000.00 and per-card values). The product has no valuations, so there is no honest source. Options: (a) remove the tiles; (b) relabel as "Net invested" = deployed − refunded, which DASH can return today; (c) value = net invested + returns ("total received so far"); (d) add a manual valuation field set by the founder or admin (new feature, needs a spec decision and a disclaimer because it looks like investment advice, LI-11). | Nothing built. `metrics.deployed`, `refunded`, `total_returns` exist; each investment card carries `deployed_minor`, `held_minor`, `released_minor`, `returns_minor` so (b) or (c) is a frontend label change. **Recommended: (b).** | Raza |
| DASH-Q2 | **Funding round details** (round type, start date, days remaining, "Round active"). Startup has only `stage`, `funding_ask_minor`, `equity_offered_pct`. Needs new Startup fields: `round_type` {pre_seed, seed, series_a, series_b, bridge, other}, `round_opens_on` (date), `round_closes_on` (date), set by the founder in the pitch editor. This is a spec change (§7 Startup) the SRS does not contain. | DASH computes `days_remaining` and `is_active` from a provider; `round: null` until PITCH adds the fields. | Raza, then PITCH |
| DASH-Q3 | **Pitch views.** Nothing records views of a pitch page. Needs a PITCH feature (see hook below). Privacy decision: count unique signed-in viewers per day (default) and never show who viewed. | `pitch_views: null` until registered. | Raza, then PITCH |
| DASH-Q4 | Founder `total_raised` net of refunds (DASH-A3) or gross "Σ payments in" as in `module.md`? Mockup caption "Net of fees" is also unclear: the number never includes the investor's 1% and never has the founder's 1% taken off; use the caption "Excludes platform fees" or drop it. | Net of refunds. | Raza |
| DASH-Q5 | Is "committed" the signed-contract definition (DASH-A4), or should it mean funded? | Signed (both parties signed, not ended). | Raza |
| DASH-Q6 | Notion "milestone note" convention (DASH-A14). | Property named `Milestone`. | Raza |

## Hooks DASH needs from other modules (requests, flagged)

PITCH and MILE prompts were written before the frontend review, so these do not exist yet. DASH works without them (fields are `null`) and reads them through registries, so they can be added later without touching DASH.

| # | Belongs to | What is needed | Contract DASH reads |
|---|---|---|---|
| H1 | **PITCH** (new feature, suggested `PITCH-F15 Pitch view tracking`) | Record one `PitchView(startup, viewer, day)` row per signed-in viewer per UTC day when a non-owner calls `GET /startups/{id}/public` (PITCH-F08); owners and admins are not counted; a unique constraint keeps one row per viewer per day; rows older than 12 months can be pruned. | `dashboards.hooks.register_pitch_views_provider(fn)` with `fn(startup_ids: list[UUID], since: date) -> dict[UUID, {"views": int, "unique_viewers": int}]`. `views` = number of rows in the window (one per viewer per day), `unique_viewers` = distinct viewers in the window. Startups with no rows return zeros. |
| H2 | **PITCH** (spec change, DASH-Q2) | New Startup fields `round_type`, `round_opens_on`, `round_closes_on` (nullable), editable by the owner while the startup is not `closed`, `closes_on ≥ opens_on`. | `dashboards.hooks.register_round_provider(fn)` with `fn(startup_ids) -> dict[UUID, {"round_type": str, "opens_on": date|None, "closes_on": date|None} | None]`. DASH computes `days_remaining` and `is_active`. |
| H3 | **MILE** (add to MILE-F01 or F08) | Cross-contract milestones list for the sidebar page: `GET /milestones?role=&status=&contract_id=&startup_id=&cursor=&limit=` for the signed-in founder or investor, each item `{id, contract_id, startup {id, name}, seq, title, due_at, status, release_amount_minor, currency, overdue}`, ordered by `due_at`, same visibility as `GET /contracts/{id}/milestones`. | DASH does **not** depend on it: `milestones_timeline` is read directly from the `Milestone` rows (DASH-F01). MILE's endpoint is independent. |
| H4 | **ASST, ADMN** | Every LLM prompt that includes `ProgressSnapshot` text must wrap it in a `<data source="jira|notion">` block. They read it through `progress.for_assistant(startup_id)` (DASH-F05). | — |
| H5 | **ADMN-F14** | Integration pause for `mcp_jira` / `mcp_notion` works through `providers.get`: a paused provider raises `ProviderUnavailable`. DASH treats that as "skip this run", not as a failure. | — |

## Assumptions about other modules (not final when these prompts were written)

MILE and DIST prompts were written in parallel with DASH; DASH relies on the entity names in their `module.md` §6. All reads of other modules go through **one file**, `dashboards/readers.py`, so a difference in names is fixed in one place and recorded in the Implementation Report.

| DASH uses | Expected from | Used by |
|---|---|---|
| `BaseModel`, `CursorPagination`, `DomainError`, `audit.record`, `events.emit/subscribe`, `jobs`, Django cache | PLAT-F04/F06/F07/F08/F10 | all |
| `crypto.encrypt/decrypt`, `EncryptedTextField` | PLAT-F11 | F03 |
| `providers.register/get`, `ProviderError`, `ProviderUnavailable`, circuit breakers | PLAT-F09 | F03, F04 |
| `ServiceJWTAuthentication` accepting issuer `ai` and audience `core`; `ai_client.post(path, json, user_id=, task=)` | PLAT-F13 | F04 |
| `rt.publish(channel, type, data)`, `rt.register_authorizer(prefix, fn)` (`progress` prefix reserved), built-in `dashboard` authorizer | PLAT-F15 | F05, F06 |
| `notify(user_id, event_type, payload, dedupe_key)` with catalogue entries `integration.error`, `integration.token_expired` | PLAT-F16 | F03, F04 |
| `settings.get(key)` | PLAT-F20 | (none required) |
| `HasRole`, `IsActiveUser` | AUTH-F04 | all |
| `Startup` (`owner`, `name`, `industry`, `stage`, `status`, `funding_ask_minor`, `currency`, `equity_offered_pct`, `live_demo_url`), `startups.get_owned(user, id)` | PITCH-F01 | F01–F05 |
| `Deal` (`startup`, `founder`, `investor`, `status`, `contract_id`), `DealSummary` (`status`, `founder_confirmed_at`, `investor_confirmed_at`, `version`) | NEGO-F01, F12 | F01, F02, F05 |
| `Contract` (`status`, `on_hold`, `founder`, `investor`, `startup`, `terms_snapshot.investment_amount`, `created_at`), `ContractTransition`, events `contract.created`, `contract.state_changed` | CNTR-F01, F02 | all |
| `ledger.account/post`, models `JournalEntry` (`kind`, `contract_id`, `reverses`), `Posting`, `LedgerAccount` (`kind`, `owner_type`, `owner_id`); `held.balance`; `fees.collected`; `FundingPhase` (`contract`, `seq`, `status`, `due_at`, `paid_at`, `amount_minor`); events `phase.paid`, `payment.succeeded/failed/returned`, `refund.completed` | FUND-F01–F09 | F01, F02, F06 |
| `Milestone` (`contract`, `seq`, `title`, `due_at`, `status`, `release_amount_minor`, `released_amount_minor`, `decided_at`, `submitted_at`), `Release` (`milestone`, `gross_minor`, `fee_minor`, `created_at`), `GET /contracts/{id}/statement` (used only by the module tests), events `milestone.submitted/approved/rejected/escalated/overdue`, `release.completed`, `payout.sent` | MILE-F01–F08 | F01, F02, F06 |
| `Distribution` (`pnl_report`, `startup`, `status`, `completed_at`), `DistributionAllocation` (`distribution`, `contract`, `investor`, `amount_minor`, `status`), event `distribution.completed` | DIST-F03, F06 | F01, F02, F06 |

If something DASH needs does not exist at all, stop and report.

## Deviations from `module.md` (by design)

- Money metrics are maps and several metrics were added (`refunded`, `committed`, `active_investors`, `deals`, `awaiting_my_review`, `startups_count`, `pitch_views`); the founder `total_raised` is net of refunds (DASH-A3).
- The live-refresh trigger is the HTTP hint (DASH-A6).
- Event `integration.disconnected` is added to the module's event list.
- MCP sync is deterministic, with no LLM call (DASH-A7).

## Event → section map (DASH-F06)

Sections are the names inside `dashboard.invalidate {sections[]}`: `metrics`, `startups`, `contracts`, `milestones`, `funding`, `activity`, `investments`, `progress`. The web app refetches the whole dashboard on any section (OQ-FE-75) and must not depend on specific names; they exist for mobile and future partial refetch.

| Domain event | Recipients | Sections |
|---|---|---|
| `contract.created`, `contract.state_changed` | founder, investor of the contract | `metrics, startups, contracts, milestones, investments, activity` |
| `phase.paid`, `payment.succeeded`, `payment.failed`, `payment.returned`, `payment.late_received`, `refund.completed` | founder, investor | `metrics, startups, contracts, funding, investments, activity` |
| `milestone.submitted`, `milestone.approved`, `milestone.rejected`, `milestone.escalated`, `milestone.overdue` | founder, investor | `milestones, contracts, investments, activity` |
| `release.completed` | founder, investor | `metrics, startups, milestones, contracts, funding, investments, activity` |
| `payout.sent` | founder | `activity` |
| `distribution.completed` | founder, every investor with an allocation | `metrics, investments, activity` |
| `deal.created`, `deal.agreed`, `deal.abandoned`, `deal.summary_ready`, `deal.summary_confirmed` | founder, investor of the deal | `metrics, startups, activity` |
| `startup.published`, `startup.updated` | startup owner | `startups` |
| `progress.updated` | startup owner, investors with a relationship | `progress, investments` |
| `integration.connected`, `integration.disconnected`, `integration.error`, `integration.token_expired` | startup owner | `progress` |

Pitch views and round fields change no event: they appear on the next fetch.

## Component diagram

```mermaid
flowchart TB
  subgraph EARLIER["Built earlier"]
    LED[FUND ledger + phases + fees]
    CN[CNTR contracts]
    MI[MILE milestones + releases]
    DI[DIST allocations]
    NE[NEGO deals]
    PL[PLAT crypto, providers, rt, notify]
  end
  subgraph DASH["dashboards / integrations"]
    F01[F01 founder API + money.py ⬜ planned]
    F02[F02 investor API ⬜ planned]
    F03[F03 OAuth connections ⬜ planned]
    F04[F04 MCP sync + snapshots ⬜ planned]
    F05[F05 progress, live, health ⬜ planned]
    F06[F06 dashboard push ⬜ planned]
  end
  AI[AI service MCP clients]
  WEB[F07-F09 web: frontend engineer]
  LED --> F01
  CN --> F01
  MI --> F01
  DI --> F01
  NE --> F01
  F01 --> F02
  PL --> F03
  F03 --> F04
  F04 <-->|grant redeem + normalised snapshot| AI
  F04 --> F05
  F02 --> F05
  F05 --> F06
  WEB -.REST + WS.-> F01
```

## Data model (planned)

```mermaid
erDiagram
  STARTUP ||--o{ INTEGRATION : connects
  INTEGRATION ||--o{ MCP_GRANT : issues
  INTEGRATION ||--o{ PROGRESS_SNAPSHOT : syncs
  USER ||--o{ OAUTH_STATE : starts
  INTEGRATION {
    uuid id PK
    string provider
    string status
    text enc_access_token
    datetime last_synced_at
  }
  PROGRESS_SNAPSHOT {
    uuid id PK
    string provider
    jsonb metrics
    datetime fetched_at
  }
```

## Public interface summary (update as built)

| Feature | Exposes |
|---|---|
| F01 | `GET /dashboards/founder`; `dashboards.money.contract_money(contract_ids)`, `dashboards.readers.*`, `dashboards.hooks.register_pitch_views_provider/register_round_provider`, `ledger.sum_postings_grouped` |
| F02 | `GET /dashboards/investor`; `dashboards.hooks.register_indicator_provider` |
| F03 | `Integration`, `OAuthState`, `WorkspaceOAuthProvider` + fakes, the `/integrations/oauth/*` and `/integrations/connections/*` endpoints, events `integration.connected/error/token_expired/disconnected` |
| F04 | `McpGrant`, `ProgressSnapshot`, `POST /internal/integrations/grants/redeem`, AI `POST /v1/mcp/sync`, `integrations.sync_one` task, beat `integrations.schedule_syncs`, `POST /integrations/connections/{id}/sync`, event `progress.updated` |
| F05 | `GET /startups/{id}/progress`, `GET /startups/{id}/progress/live`, `progress.health.indicator`, `progress.for_assistant`, `progress:` authorizer, beat `integrations.live_refresh_tick` |
| F06 | event subscribers, `dashboards.push.invalidate(user_ids, sections)`, beat-free (Celery flush task) |
