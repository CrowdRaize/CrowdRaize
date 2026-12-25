# DASH-F04: MCP sync and progress snapshots

Module: DASH (Founder & Investor Dashboards and Workspace Sync)   Order: 4 of 6   Size: M
Depends on: DASH-F03, PLAT-F14   Unlocks: DASH-F05

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/dash-module.md` (DASH-A6 to A8, A13 to A15, hook H4, H5) and the Implementation Reports of DASH-F03 (`Integration`, `tokens.ensure_fresh`, `mark_auth_failed`, events), PLAT-F13 (service JWTs both directions, `ai_client`, `FakeAIClient`, the task registry), PLAT-F09 (`providers`, `ProviderUnavailable`), PLAT-F08 (`jobs`) and PLAT-F16 (`notify`). Reuse them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All DASH tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7. The reusable fake MCP server in Section 3 item 8 is code you build now, because the checks need it.

## 1. Goal
Keep a startup's progress up to date without ever giving the AI service a stored token: on a schedule (every 15 minutes) and on demand, Core hands the AI service a 60-second single-use grant, the AI service reads the founder's selected Jira projects and Notion databases through MCP, normalises the result and Core stores it as a `ProgressSnapshot` (spec M9 item 2, FR9.2.3, CI-3, SEC-6; module rules 6, 7). The sync is deterministic code, not an LLM call (DASH-A7).

## 2. Context From Earlier Work
- DASH-F03: `Integration` (status, `resources`, `last_synced_at`, `last_error`, `consecutive_failures`), `tokens.ensure_fresh(id)`, `tokens.mark_auth_failed(integration)`, `IntegrationAuthError`, event `integration.resources_changed {integration_id}`, redaction list for token names.
- PLAT-F13: Core mints service JWTs (`iss=core`, `aud=ai`); `ServiceJWTAuthentication` and `IsService` in Core accept `iss ∈ {realtime, ai}` with `aud=core`; the shared minting module can mint `iss=ai` tokens for the AI service's calls into Core; `AIClient.post(path, json, *, user_id, task)`, `FakeAIClient` (scripted responses, records calls); task registry `packages/schemas/ai/tasks.v1.json`.
- PLAT-F09: `providers.register/get`; ADMN-F14 pauses `mcp_jira` and `mcp_notion` through it (a paused provider raises `ProviderUnavailable`).
- PLAT-F07/F08: events, Celery, beat in `config/celery.py`. PLAT-F16: `notify` with `integration.error`.
- Implementer instructions §9: `mcp_jira`, `mcp_notion` are MCP clients with fake MCP servers.

## 3. Requirements

### Functional
**Core (`crowdraise.integrations`)**
1. **Models.** `McpGrant`: `integration` FK, `token_hash` CharField(64) unique (SHA-256 hex of the raw grant), `expires_at` (now + 60 s), `consumed_at` null. `ProgressSnapshot`: `startup` FK, `integration` FK, `provider`, `items` JSON list, `metrics` JSON, `fetched_at`, `trigger` (`scheduled|manual|live`), `content_hash` CharField(64). Index `(startup, provider, -fetched_at)`.
2. **Grants.** `grants.issue(integration) -> str` (raw `secrets.token_urlsafe(32)`, only the hash is stored). `POST /internal/integrations/grants/redeem {grant}` (`ServiceJWTAuthentication`, issuer `ai`, `IsService`): in one atomic `UPDATE … WHERE token_hash=… AND consumed_at IS NULL AND expires_at > now` consume the grant; unknown, consumed or expired → `404 not_found` (one uniform answer); integration not `connected` → `409 integration_not_connected`; success → `200 {provider, access_token, account_ref, resources}` with the token from `tokens.ensure_fresh`. The response has `Cache-Control: no-store`. Grants older than 1 day are deleted by the prune task. Never log the grant or the token.
3. **Provider wrappers.** Register `mcp_jira` and `mcp_notion` in the provider registry (interface `McpSyncProvider.sync(provider, grant, resources) -> dict`): the real adapter posts to the AI service `POST /v1/mcp/sync` through `ai_client` with `task="mcp_sync"` and a 60 s timeout; the fake adapter returns a scripted normalised snapshot (or raises) and records its calls. Add task `mcp_sync` to the task registry with `budget_class: "essential"` and no model (in the form PLAT-F14 defines; report what the registry needed).
4. **Sync service** `integrations/sync.py`, `run(integration_id, trigger) -> SyncResult`, Celery task `integrations.sync_one(integration_id, trigger)`:
   1. Skip (return `skipped`, nothing written) when the integration is not `connected` or has no selected resources, or when a Redis lock `integ:sync:{id}` (`SET NX EX 120`) is held.
   2. `providers.get(f"mcp_{provider}")`; `ProviderUnavailable` (paused or circuit open) → `skipped`, no failure counted.
   3. `grants.issue`, call `sync(provider, grant, resources)`, validate the answer against JSON Schema `packages/schemas/mcp_snapshot.v1.json` (below) and sanitise again (strip control characters, collapse whitespace, truncate to the caps, drop URLs that are not `https` on `*.atlassian.net`, `notion.so` or `www.notion.so`). Invalid → counts as a failure with `last_error="We couldn't read the data from {Jira|Notion}."`.
   4. In one transaction: compute `content_hash` (SHA-256 of canonical JSON of `items` + `metrics`); when it equals the newest snapshot's hash for (startup, provider) only update that row's `fetched_at` and `trigger`; else insert a new row. Set `integration.last_synced_at=now`, `last_error=""`, `consecutive_failures=0`. After commit emit `progress.updated {startup_id, integration_id, provider, changed}` (always, with `changed` true or false).
   5. Failures: AI `401 provider_auth` → `tokens.mark_auth_failed`; `IntegrationAuthError` from `ensure_fresh` is already handled by F03; any other error (`502`, timeout, invalid output) → `consecutive_failures += 1`, `last_error="Last sync failed. We'll try again shortly."`; on the third consecutive failure `notify(founder, "integration.error", payload={…}, dedupe_key=f"integration.error:{id}:{today}")`, emit `integration.error`. A failure never changes `status` by itself (auth failures do, through F03) and never deletes the last good snapshot.
5. **Schedules.** Beat `integrations.schedule_syncs` every 15 minutes: for every `connected` integration with ≥ 1 resource enqueue `sync_one(id, "scheduled")` with a random `countdown` of 0 to 300 s (spreads load). Subscriber for `integration.resources_changed` enqueues `sync_one(id, "manual")` right away. Daily beat `integrations.prune_snapshots`: delete snapshots older than 30 days except the newest per (startup, provider), and expired or consumed grants older than 1 day.
6. **On-demand sync** `POST /api/v1/integrations/connections/{id}/sync` (`IsActiveUser` + `HasRole("founder")`, owner else `404`): status must be `connected` (`409 integration_not_connected`) and have resources (`409 no_resources_selected`); at most once per minute per integration: Redis `SET integ:manual:{id} NX EX 60` fails → `429 rate_limited` with `details.retry_after` (seconds left) and `Retry-After`; success → enqueue `sync_one(id, "manual")` and return `202 {"status": "queued"}`. Scheduled, live and resource-selection syncs do not use this limit (DASH-A12).
7. **Snapshot JSON Schema** `packages/schemas/mcp_snapshot.v1.json` (one file, `provider` discriminates):
   - Jira: `{provider: "jira", sprint_name: str|null (≤120), sprint_start: ISO datetime|null, sprint_end: ISO datetime|null, sprint_completion_pct: number|null (0–100, one decimal), completion_basis: "points"|"issues"|null, velocity: [{sprint: str (≤60), points: number}] (≤ 8, oldest first), open_issues: int, blockers: [{key, summary}] (≤ 10), recent_issues: [{key, summary (≤200), status (≤60), assignee_name: str|null (≤80), updated_at: ISO datetime, url: https URL|null}] (≤ 10, newest first)}`.
   - Notion: `{provider: "notion", page_count: int, pages_by_status: {status: int}, milestone_notes: [{title (≤200), status: str|null, updated_at}] (≤ 10, newest first), pages: [{id, title, status, updated_at}] (≤ 50)}`.
   - Stored as: Jira `items` = `recent_issues`, `metrics` = the rest; Notion `items` = `pages`, `metrics` = `{page_count, pages_by_status, milestone_notes}`.

**AI service (`apps/ai`)**
8. **MCP clients** in `app/mcp/`: `client.py` (a thin wrapper over the official `mcp` Python SDK's streamable HTTP client; name the library and version in your report), `jira.py`, `notion.py`, `normalise.py`, `tool_map.py`, `fakes.py`.
   - **`POST /v1/mcp/sync`** `{provider: "jira"|"notion", grant: str, resources: [{id, name, type}]}` (`require_service_jwt`, `iss=core`): (1) redeem the grant at Core `POST /internal/integrations/grants/redeem` with a service JWT (`iss=ai`, `aud=core`); a non-200 answer → `409 grant_invalid` (no retry: a grant is single-use); (2) open the MCP server (`ATLASSIAN_MCP_URL`, default `https://mcp.atlassian.com/v1/mcp`; `NOTION_MCP_URL`, default `https://mcp.notion.com/mcp`) with `Authorization: Bearer <access_token>`; (3) call only **read** tools; (4) normalise with code; (5) return the snapshot JSON (never the token); the token lives in a local variable and is dropped when the request ends. Never log the token, grant or the raw MCP content. Per tool call timeout 15 s, whole request 45 s; errors: MCP server unreachable or protocol error → `502 mcp_unavailable`, MCP unauthorized → `401 provider_auth`, result that cannot be normalised → `502 ai_invalid_output`. The route goes through the circuit breaker named `mcp_jira` / `mcp_notion`.
   - **Read-only guard** in `client.py`: the wrapper refuses to call any tool whose name is not in `tool_map.READ_TOOLS` (`McpWriteBlocked`), so a changed server tool list can never produce a write (LI-4).
   - **`tool_map.py`** holds, with comments, every tool name and field id the sync depends on, with these defaults: Jira tools `getVisibleJiraProjects`, `searchJiraIssuesUsingJql`, `getJiraIssue`; Notion tools `notion-search`, `notion-fetch`; Jira field ids `STORY_POINTS_FIELD="customfield_10016"`, `SPRINT_FIELD="customfield_10020"`; blocker rules (labels `blocked`/`blocker`, priority `Blocker`, or flagged). The spec records that the MCP formats are **not verified live** (§14): treat these defaults as the first guess, build against the recorded fixtures, and list in your report which names you could not confirm.
   - **Jira normalisation**: active sprint = the open sprint found on the selected projects' issues (`sprint in openSprints()`), newest if several; `sprint_completion_pct` = done story points ÷ total story points of its issues (`completion_basis="points"`), or done issues ÷ issues when no issue has points (`"issues"`), `null` when there is no active sprint (all sprint fields `null`); `velocity` = for each of the last 8 closed sprints (`sprint in closedSprints()`), the story points of issues in the done status category, oldest first; `open_issues` = issues in the selected projects not in the done category; `recent_issues` = the 10 most recently updated; `url` built from the site host and the key.
   - **Notion normalisation**: for each selected database (and selected page), read pages (up to 200 total); `pages_by_status` counts by the page's `Status` property (status or select; pages without one count under `"No status"`); `milestone_notes` per DASH-A14 (property named `Milestone` that is a checked checkbox, a non-empty select or non-empty text), newest 10; `pages` = the 50 most recently edited.
   - All text from Jira and Notion is untrusted: sanitise, cap lengths, never interpret it. Anything that looks like an instruction stays plain text; downstream LLM consumers wrap it as data (hook H4).
9. **Fake MCP server** `app/mcp/fakes.py`: `FakeMcpServer(kind)`, an ASGI app that speaks the MCP streamable HTTP subset the client uses (`initialize`, `tools/list`, `tools/call`), serves scripted results (`set_jira(sprint=…, issues=…, closed_sprints=…)`, `set_notion(databases=…)`), records every call (tool name, arguments, with the bearer token masked) as `calls`, can be told to fail (`fail_next`, `unauthorized`), and lists a deliberately dangerous extra tool (`deleteJiraIssue`) so the read-only guard can be checked. A `make dev-fake-mcp` target (or documented command) runs it on a local port for manual checks. Tests use it in-process.

### Business and validation rules
- Tokens never reach the AI service except through a redeemed grant, which is single-use and lives 60 seconds; the AI service never stores or logs one (module rule 6, SEC-6).
- The sync is read-only; the write guard is enforced in code, not by configuration.
- The 15-minute schedule and the 1-per-minute on-demand limit follow module rule 7; a founder cannot trigger more load by clicking.
- A failed sync keeps the last good snapshot and its original `fetched_at`; freshness (F05) reflects that.
- When ADMN pauses an integration, syncs for it are skipped silently.

### Non-functional
- One sync ≤ 60 s end to end with the fake; Core never holds a DB transaction open while calling the AI service (grant issue and snapshot write are separate short transactions).
- Beat spreads 100 integrations over 5 minutes; the Redis lock prevents overlapping runs of one integration.

### Out of scope
- Progress API, freshness label and health indicator (F05), live refresh ticker (F05), assistant tools (ASST), the web pages.

## 4. Design
- **Grant instead of token**: the AI service stays stateless and can be compromised or logged without leaking a token (spec §5.3).
- **Deterministic normalisation**: no LLM cost, no injection path, reproducible tests. The price is that `tool_map.py` must follow the real servers.
- **Idempotent snapshot rows**: an unchanged workspace updates one row instead of adding a row every 15 minutes.
- Rejected: AI-service scheduler (second beat, spec says one scheduler), keeping tokens in Redis for the AI service.

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant B as Beat / founder
  participant C as Core sync_one
  participant A as AI /v1/mcp/sync
  participant M as MCP server
  B->>C: sync_one(integration)
  C->>C: issue grant (60 s, hash only)
  C->>A: sync(provider, grant, resources)
  A->>C: redeem grant (service JWT)
  C-->>A: access token (once)
  A->>M: read tools only
  M-->>A: raw results
  A-->>C: normalised snapshot
  C->>C: validate, store, emit progress.updated
```

```mermaid
flowchart LR
  T[beat 15 min] --> Q[sync_one + jitter]
  O[POST sync 1/min] --> Q
  R[resources_changed] --> Q
  Q --> L{lock + connected + not paused}
  L -- no --> S[skipped]
  L -- yes --> W[sync run]
  W -- ok --> P[snapshot + progress.updated]
  W -- 3 fails --> E[integration.error]
```

## 6. Implementation Steps
1. Add `McpGrant`, `ProgressSnapshot`, migration, `grants.py` and the redeem endpoint.
2. Add the JSON Schema, the provider wrappers (real and fake) and the `mcp_sync` task entry.
3. Write `sync.py`, the Celery tasks, the beat entries and the `resources_changed` subscriber.
4. Add the on-demand endpoint.
5. In the AI service: `client.py` (with the write guard), `tool_map.py`, `jira.py`, `notion.py`, `normalise.py`, the route and the fake MCP server.
6. Run `make lint`, `make test`; do the manual checks.
7. Update `architecture/dash-module.md`, `progress.md` and Section 9.

## 7. Done when
- [ ] `make lint` is clean, migrations apply and `make test` (Core and AI) passes (no new tests are required for this feature).
- [ ] Manual check, Core with `FakeAIClient` scripted: `POST …/sync` as the owner returns `202`; after the task runs (`jobs`/`drain`) one `ProgressSnapshot` exists, `last_synced_at` is set, and `progress.updated` was emitted. A second `POST` within a minute returns `429` with `retry_after`; another founder gets `404`; an investor `403`.
- [ ] Manual check: a second sync with unchanged scripted data adds no new row (only `fetched_at` moves); changed data adds one.
- [ ] Manual check: a grant redeemed twice → the second call is `404`; a grant redeemed after 61 s (shell time travel) → `404`; the redeem endpoint without a service JWT → `401`, with a `core` issuer token → `401`.
- [ ] Manual check, AI service against `FakeMcpServer`: `POST /v1/mcp/sync` for Jira returns a snapshot that validates against `mcp_snapshot.v1.json`, with sprint completion computed from points; the fake recorded only read tool names; with the extra `deleteJiraIssue` tool listed it is never called and a direct `client.call("deleteJiraIssue")` raises `McpWriteBlocked`. The Notion case returns counts by status and the `Milestone`-property pages.
- [ ] Manual check: the fake set to `unauthorized` makes the route answer `401 provider_auth` and Core marks the integration `error` with a `integration.token_expired` notification; the fake set to fail makes three consecutive syncs create exactly one `integration.error` notification that day and leave `status=connected` and the last snapshot in place.
- [ ] Manual check: a paused provider (set the fake provider to raise `ProviderUnavailable`) gives `skipped` and no failure count.
- [ ] Manual check: grep of the AI-service and Core logs for the fake access token and grant strings finds nothing; the AI service has no Django or DB settings for Core's database.
- [ ] Beat entries `integrations.schedule_syncs` (15 min) and `integrations.prune_snapshots` (daily) are in `config/celery.py`; running the schedule task enqueues one job per connected integration with resources.
- [ ] `/api/v1/schema` lists the sync endpoint; the AI service OpenAPI lists `/v1/mcp/sync`.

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
- Known limitations and follow-ups (include the MCP tool names and field ids you could not verify)
