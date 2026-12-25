# DASH-F03: Jira and Notion OAuth connections

Module: DASH (Founder & Investor Dashboards and Workspace Sync)   Order: 3 of 6   Size: M
Depends on: PITCH-F01, PLAT-F11   Unlocks: DASH-F04

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/dash-module.md` (DASH-A1, A8 to A12, A15) and the Implementation Reports of PLAT-F09 (`providers`), PLAT-F11 (`crypto`, `EncryptedTextField`), PLAT-F16 (`notify`), PLAT-F10 (throttles), AUTH-F06 (how `oauth_google` is registered, for the pattern only) and PITCH-F01 (`startups.get_owned`). Reuse them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All DASH tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Let a founder connect a Jira or Notion workspace to one of their startups with read-only OAuth, choose which projects or databases are shared, see the connection's state and disconnect at any time (spec M9 item 2, FR9.2.3, LI-4, SI-8; module rules 4, 5). Tokens are encrypted at rest and never leave Core.

## 2. Context From Earlier Work
- PLAT-F09: `providers.register(name, interface=, real=, fake=)`, `providers.get(name)`, `providers.http_client(name)`, `ProviderError`, `ProviderUnavailable` (also raised when ADMN has paused the integration).
- PLAT-F11: `crypto.encrypt/decrypt`, `EncryptedTextField`. PLAT-F16: `notify(user_id, event_type, payload, dedupe_key)` with catalogue entries `integration.error` and `integration.token_expired` (in-app and email). PLAT-F10: `AuthIPThrottle`, `GlobalUserThrottle`. PLAT-F07: events, outbox.
- PITCH-F01: `startups.get_owned(user, startup_id)` (owner only, else `404 not_found`).
- AUTH-F06 registers `oauth_google` / `oauth_linkedin` with `OAuthProvider` (identity only). DASH uses a different interface (DASH-A9).
- Settings from the environment (document in `infra/.env.example`): `ATLASSIAN_CLIENT_ID`, `ATLASSIAN_CLIENT_SECRET`, `NOTION_CLIENT_ID`, `NOTION_CLIENT_SECRET`, `INTEGRATIONS_OAUTH_REDIRECT_URI` (default `{API_BASE_URL}/api/v1/integrations/oauth/callback`), `FRONTEND_BASE_URL`, `PROVIDER_OAUTH_ATLASSIAN`, `PROVIDER_OAUTH_NOTION` (`fake` or `real`).

## 3. Requirements

### Functional
1. **App and models.** Create Django app `crowdraise.integrations` (add to `INSTALLED_APPS`), all models inherit `BaseModel`:
   - `Integration`: `startup` FK (PROTECT), `founder` FK User (PROTECT), `provider` (`jira`|`notion`), `enc_access_token` (`EncryptedTextField`, blank when revoked), `enc_refresh_token` (`EncryptedTextField`, blank), `token_expires_at` null, `scopes` JSON list, `account_ref` CharField(100) (Jira `cloud_id`, Notion `workspace_id`), `account_name` CharField(200), `resources` JSON list of `{id, name, type}` (default `[]`), `status` (`connected`|`error`|`revoked`), `last_synced_at` null, `last_error` CharField(300, blank; user-safe text only), `consecutive_failures` PositiveSmallInteger default 0. Unique `(startup, provider)`. `__repr__`, `__str__` and admin never show tokens.
   - `OAuthState`: `user` FK, `startup` FK, `provider`, `state` CharField(64) **unique**, `code_verifier` (`EncryptedTextField`), `expires_at` (now + 10 min), `consumed_at` null.
2. **Provider interface** `integrations/providers.py` (Protocol `WorkspaceOAuthProvider`), registered as `oauth_atlassian` and `oauth_notion` with fakes:
   - `authorize_url(*, state, code_challenge, redirect_uri) -> str`
   - `exchange_code(*, code, code_verifier, redirect_uri) -> WorkspaceTokens`
   - `refresh(*, refresh_token) -> WorkspaceTokens` (Notion: raises `NotSupported`)
   - `list_resources(*, access_token, account_ref) -> list[Resource]`
   - `revoke(*, access_token, refresh_token) -> bool` (best effort; `False` when the provider has no revoke call)
   - `WorkspaceTokens(access_token, refresh_token | None, expires_in | None, scopes, account_ref, account_name)`, `Resource(id, name, type)`; `type` is `project` (Jira) or `database` / `page` (Notion).
   - **Real adapters** use `providers.http_client(name)` with a 10 s timeout. Atlassian: authorize `https://auth.atlassian.com/authorize` with `audience=api.atlassian.com`, `scope=read:jira-work read:jira-user offline_access`, `prompt=consent`, `response_type=code`; token `https://auth.atlassian.com/oauth/token`; site from `https://api.atlassian.com/oauth/token/accessible-resources` (first site; `account_ref` = its id, `account_name` = its name); projects from `…/ex/jira/{cloud_id}/rest/api/3/project/search`. Notion: authorize `https://api.notion.com/v1/oauth/authorize` with `owner=user`; token `https://api.notion.com/v1/oauth/token` (HTTP basic with client id and secret); `account_ref` = `workspace_id`, `account_name` = `workspace_name`; resources from `POST https://api.notion.com/v1/search` (databases and pages the user shared, up to 200). Both send the PKCE `code_challenge` (S256) and `code_verifier`; whether each provider enforces PKCE for these app types is **not verified live**: keep it behind one flag per adapter and report what you saw. Notion access is read-only through the capabilities set on the integration at Notion, not through a scope.
   - **Fake** `FakeWorkspaceOAuth(provider)`: deterministic; `exchange_code` accepts `code="ok"` (access `fake-access-N`, refresh `fake-refresh-N`, `expires_in=3600` for Jira and `None` for Notion, `account_ref` `cloud-1` / `ws-1`) and raises `ProviderError` for `code="boom"`; helpers `set_resources(list)`, `fail_next(op, times=1)`, `expire_now()`, `calls` (recorded, tokens masked), `reset()`.
3. **`POST /api/v1/integrations/oauth/start`** `{provider, startup_id}` (`IsActiveUser` + `HasRole("founder")`; `provider` ∈ `jira|notion` else `400 validation_error`): the caller must own the startup (`startups.get_owned`, else `404 not_found`). If an `Integration` for (startup, provider) exists with status `connected` → `409 already_connected`. Otherwise create an `OAuthState` (`state = secrets.token_urlsafe(32)`, `code_verifier = secrets.token_urlsafe(64)`; delete the caller's expired states first), audit `integration.oauth_started` (ids and provider only), return `200 {"authorize_url": "…"}`. A row in `error` or `revoked` may be started again (the callback reuses the row). Throttle `GlobalUserThrottle`.
4. **`GET /api/v1/integrations/oauth/callback?code=&state=&error=`** (`AllowAny`, no JWT because it is a browser redirect; throttle `AuthIPThrottle`; response `302`, headers `Cache-Control: no-store`, `Referrer-Policy: no-referrer`). Never returns JSON. Steps:
   1. Unknown, expired or already consumed `state` → redirect `{FRONTEND_BASE_URL}/dashboard?integration_error=invalid_state`. Compare states with a constant-time lookup (unique index, no partial matches).
   2. Atomically consume the state (`UPDATE … WHERE consumed_at IS NULL`); a lost race → same invalid_state redirect.
   3. `error=access_denied` (or any `error`) → redirect `…/startups/{id}/integrations/callback?provider=…&status=error&reason=access_denied` (other values map to `reason=provider_error`).
   4. Re-check that the state's user is still the active owner of the startup (else `reason=not_allowed`).
   5. `exchange_code` (with `redirect_uri` equal to the configured value and the stored verifier). `ProviderUnavailable` → `reason=provider_unavailable`; `ProviderError` or invalid response → `reason=exchange_failed`.
   6. In one transaction upsert the `Integration` for (startup, provider): encrypt tokens, `token_expires_at = now + expires_in` (null for Notion), `scopes`, `account_ref`, `account_name`, `status=connected`, `last_error=""`, `consecutive_failures=0`; keep the stored `resources` only when `account_ref` is unchanged, else `[]`. Audit `integration.connected` (ids, provider), emit `integration.connected {integration_id, startup_id, provider}`.
   7. Redirect to `{FRONTEND_BASE_URL}/startups/{startup_id}/integrations/callback?provider={jira|notion}&status=connected` (OQ-FE-75 default; the page then asks for the resources).
5. **`GET /api/v1/integrations/connections?startup_id=`** (founder owner; `startup_id` required; not owner `404 not_found`): `{"results": [Integration], "next_cursor": null}` (PLAT envelope, DASH-A10). Includes rows in every status, so the frontend can show "Disconnected". Integration JSON: `{id, startup_id, provider, status, account_name, account_ref, scopes, resources[{id, name, type}], last_synced_at, last_error, created_at, updated_at}`. No token, expiry or verifier is ever returned.
6. **`GET /api/v1/integrations/connections/{id}/resources`** (owner else `404`; status must be `connected` else `409 integration_not_connected`): get a fresh token (below), `list_resources`, return `{"results": [{id, name, type, selected}], "next_cursor": null}` with `selected` from the stored resources. `ProviderUnavailable` or `ProviderError` → `503 provider_unavailable` (message "We couldn't load your resources from {Jira|Notion}. Try again.").
7. **`PUT /api/v1/integrations/connections/{id}/resources`** `{resource_ids: []}`: 1 to 20 unique non-empty strings (else `400 validation_error` with `details.fields.resource_ids`); each must appear in the live provider listing (else `400 validation_error`, `details.fields.resource_ids` names the unknown ids). Store the matching `{id, name, type}` list, audit `integration.resources_set` (counts only), emit `integration.resources_changed {integration_id}` (DASH-F04 starts a first sync from it), return the Integration.
8. **`DELETE /api/v1/integrations/connections/{id}`** (owner; idempotent): `revoke` at the provider best-effort (a failure is logged and does not block), set `enc_access_token` and `enc_refresh_token` to empty, `token_expires_at=null`, `resources=[]`, `status=revoked`, `last_error=""`, audit `integration.disconnected` (ids, `revoked_at_provider` boolean), emit `integration.disconnected`, return `204`. Snapshots are kept (marked stale by F04/F05).
9. **Token service** `integrations/tokens.py`: `ensure_fresh(integration_id) -> str` returns the decrypted access token. When `token_expires_at` is null or more than 60 s away it returns it. Otherwise it locks the row (`select_for_update`), re-checks, calls `refresh` and stores the new tokens (rotating refresh token included). Failure handling: an invalid or revoked refresh token (provider answers 400/401, `invalid_grant`) → `status=error`, `last_error="Your Jira connection expired. Reconnect to keep syncing."` (Notion text names Notion), `notify(founder, "integration.token_expired", payload={"integration_id", "startup_id", "provider"}, dedupe_key=f"integration.token_expired:{integration_id}:{today}")` with path `/startups/{startup_id}/integrations`, emit `integration.token_expired`, raise `IntegrationAuthError`; a transient failure (timeout, 5xx, `ProviderUnavailable`) → raise `ProviderUnavailable` and change nothing. `mark_auth_failed(integration)` does the same state change for a 401 seen at use time (used by F04 and by Notion, which has no refresh).
10. Logging: provider, integration id, status transitions; never tokens, codes, states, verifiers or `Authorization` headers (add these names to the structlog redaction list).

### Business and validation rules
- Only the startup's founder can connect, list, select resources and disconnect (module rule 4). Object failures are `404`, role failures `403 forbidden_role`.
- Scopes are exactly the read scopes in module rule 4 for Jira; Notion has no scope parameter. No write capability is ever requested.
- One connection per (startup, provider). A `connected` row blocks a second start with `409 already_connected`.
- State is single-use, expires after 10 minutes and is bound to user, startup and provider.

### Non-functional
- Callback p95 < 1.5 s with the fake provider; list endpoints ≤ 5 queries.

### Out of scope
- Syncing (F04), the progress API (F05), the web pages (F09), the ADMN pause UI.

## 4. Design
- **Callback without JWT, state as the identity**: a browser redirect cannot carry a bearer token; the single-use bound state plus the re-check of ownership gives the same guarantee.
- **Token refresh under a row lock**: rotating refresh tokens would be lost if two workers refreshed at once.
- **Row kept on disconnect**: a reconnect updates the same row, and snapshot history keeps a stable `integration` reference.
- Rejected: storing tokens in the AI service (violates SEC-6 and spec §5.3); reusing AUTH's `OAuthProvider` (identity only).

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant W as Web
  participant C as Core
  participant P as Provider
  W->>C: POST oauth/start
  C-->>W: authorize_url (state, PKCE)
  W->>P: user consents
  P->>C: GET callback?code&state (browser)
  C->>P: exchange code + verifier
  C->>C: encrypt, upsert Integration
  C-->>W: 302 /startups/id/integrations/callback?status=connected
  W->>C: GET resources, PUT resources
```

```mermaid
stateDiagram-v2
  [*] --> connected: callback ok
  connected --> error: refresh failed / 401
  error --> connected: reconnect
  connected --> revoked: disconnect
  error --> revoked: disconnect
  revoked --> connected: reconnect
```

## 6. Implementation Steps
1. Create the app, models, migration, redaction names and env documentation.
2. Write `providers.py` (interface, real adapters, fakes) and register both names.
3. Write `tokens.py`.
4. Write the service functions and the six endpoints with OpenAPI examples.
5. Run `make lint`, `make test`; do the manual checks.
6. Update `architecture/dash-module.md`, `progress.md` and Section 9.

## 7. Done when
- [ ] `make lint` is clean, migrations apply and `make test` passes (no new tests are required for this feature).
- [ ] Manual check with `PROVIDER_OAUTH_*=fake`: as the startup's founder `POST /api/v1/integrations/oauth/start {"provider":"jira","startup_id":…}` returns an `authorize_url` containing a `state`; calling the callback with `code=ok` and that state returns `302` to `/startups/{id}/integrations/callback?provider=jira&status=connected`; `GET /integrations/connections?startup_id=` shows one `connected` row without any token field.
- [ ] Replaying the same callback URL redirects to `/dashboard?integration_error=invalid_state`; a state older than 10 minutes (use `time-machine` in a shell) does the same; `error=access_denied` redirects with `reason=access_denied`; `code=boom` redirects with `reason=exchange_failed`.
- [ ] A second `start` for a `connected` provider returns `409 already_connected`; another founder gets `404`; an investor gets `403 forbidden_role`.
- [ ] Shell: the stored `enc_access_token` starts with `v1:` and does not contain the fake token; `str(integration)` and the DRF response contain no token.
- [ ] Shell: with `token_expires_at` in the past, `tokens.ensure_fresh` refreshes once (fake call count 1) even when two threads call it; after `fail_next("refresh")` with an invalid grant the status is `error`, one `integration.token_expired` notification exists (and no second one the same day) and `IntegrationAuthError` is raised.
- [ ] `GET …/resources` lists the fake resources; `PUT` with an unknown id returns `400` naming it, with 21 ids returns `400`, with a valid set stores them and emits `integration.resources_changed`.
- [ ] `DELETE` returns `204`, tokens are empty, status `revoked`, a second `DELETE` also `204`; the fake recorded one `revoke` call.
- [ ] `/api/v1/schema` lists all six endpoints; no log line from the flow contains `fake-access`.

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
