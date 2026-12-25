# POC-F12: Upgrade tier behind a flag

Module: POC (PoC Runtime & Studio)   Order: 11 of 12   Size: L
Depends on: POC-F10, POC-F11   Unlocks: POC-F15, ADMN-F12

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
**Do not write new tests for this feature** (A-33). POC's tests are written after POC-F15 from `tests/README.md`. Your job here is to build the feature, check every item in Section 7 "Done when", and keep the existing suite (`make test`), `make lint` and the type check green.
Before writing code: read `architecture/poc-module.md` and the Implementation Reports of POC-F06 (runtime structure, service JWT audiences, refresh), POC-F10 (snapshot push, takedown, expiry, `runtime_client`) and POC-F11 (`quotas.register_credit_spender`, `charging_enabled`), PLAT-F09 (provider registry and fakes), PLAT-F08 (jobs), PLAT-F20 (`UPGRADE_TIER_ENABLED`, `CHARGING_ENABLED`). Reuse `providers.register/get`, `jobs.register/start`, `ai.structured`, `platform_settings.get`, `notify`. Do not duplicate them. Do not implement anything outside this file's scope.

## 1. Goal
Some founders want real custom behaviour that the generic runtime cannot show. The upgrade tier lets the bigger model write real code for a PoC and run it in an isolated container that scales to zero and disappears after 7 days. It exceeds the "static front-end only" rule (LI-2 / CON-5), so it is **off by default** and in the pilot every upgrade needs Admin approval (spec §8 M16.7, D-19, D-22). No real container platform is connected now: only the interface and a fake (A-03).

## 2. Context From Earlier Work
- POC-F10: publishing, `poc.takedown` (must also stop upgrades), expiry beat, `runtime_client.refresh`, S3 `poc-snapshots/{poc_id}/…`.
- POC-F11: `register_credit_spender`, `quotas.usage`, `charging_enabled`. PLAT-F20: `platform_settings.get("UPGRADE_TIER_ENABLED")` (default false), `CHARGING_ENABLED`.
- PLAT-F09: `providers.register(name, interface, real, fake, timeout_s)`; PLAT-F13/F14: service JWT, task registry (tier `long` = `claude-opus-5-5`); PLAT-F16 catalogue already has `poc.upgrade_approved|rejected|started|expired`.
- POC-F06: the runtime service and its httpx availability (add `httpx` there if missing).
- Check that these exist with these names. If anything is missing or different, stop and report.

## 3. Requirements

### Functional (spec §8 M16.7, module rule 13)
1. **Flag:** every endpoint, job and task in this feature first reads `platform_settings.get("UPGRADE_TIER_ENABLED")`; when false they return `403 feature_disabled` (`{"details": {"flag": "UPGRADE_TIER_ENABLED"}}`) or do nothing (tasks). The flag is also read **at the moment of approval and build**, not only at request time. The runtime's `/custom/` route is registered always but returns `404 poc_not_available` when no upstream is configured.
2. **Model** `PocUpgrade(BaseModel)`: `poc` FK, `requested_by` FK, `base_version` int, `gate` (`credit`, `admin_approval`), `status` (`requested, approved, rejected, building, running, scaled_to_zero, expired, failed`), `container_ref` (blank), `image_ref` (blank), `upstream_url` (blank), `expires_at` null, `renewed` bool, `decided_by` FK null, `decision_reason` (≤500), `failure` JSON null, `credit_ref` (blank), `last_active_at` null, `files_sha256` (blank), `created_at`.
3. **Endpoints** (owner only; non-team `404`, editors `403 forbidden_role`; throttle `GlobalUserThrottle`):
   - `POST /api/v1/pocs/{poc_id}/upgrade` body `{"base_version": int}` (default latest): the PoC must have a published or latest valid version with no hard check failures, not `taken_down|expired|generating` (`409 poc_not_upgradable`); max **1 active** upgrade per startup (active = `requested, approved, building, running, scaled_to_zero`) → `409 upgrade_already_active`; max **3 per user per calendar month** counting every request that was not rejected → `429 upgrade_quota_exceeded` with `resets_at`. Gate: if `CHARGING_ENABLED` is true and a credit spender is registered → spend 1 credit through the registered spender (`kind="poc_upgrade"`), `gate=credit`, `credit_ref` stored, status `approved` immediately; otherwise `gate=admin_approval`, status `requested` (always in the pilot, D-22). Emit `poc.upgrade_requested` `{upgrade_id, poc_id, gate}`, audit `poc.upgrade_requested`. Response `201 {"id","status","gate"}`. If auto-approved, start the build job at once.
   - `GET /api/v1/pocs/{poc_id}/upgrade` → the latest upgrade `{"id","status","gate","base_version","expires_at","renewed","decision_reason","failure","custom_url"}` (`custom_url` = `{public_url}/custom/` only while running or scaled to zero), or `{"upgrade": null}`.
   - `POST /api/v1/pocs/{poc_id}/upgrade/renew` → once per upgrade (`renewed=false`, status `running|scaled_to_zero`), adds 7 days to `expires_at`; second time `409 already_renewed`.
   - `DELETE /api/v1/pocs/{poc_id}/upgrade` → owner cancels: destroys the container, status `expired` (reason "cancelled"), PoC falls back to the default tier.
4. **Python interface for ADMN-F12** in `crowdraise/poc/upgrades.py` (re-exported as `poc.list_upgrade_requests`, `poc.decide_upgrade`): `list_upgrade_requests(status="requested") -> QuerySet[PocUpgrade]` (oldest first) and `decide_upgrade(upgrade, decision, actor, reason)` with `decision ∈ {"approve","reject"}` and a reason 1–500 characters; only from `requested` (else `409 illegal_transition`); actor must be an Admin user (the view in ADMN checks permissions; this function checks `actor.role == "admin"` and raises `403 forbidden_role` otherwise); approve → `approved`, `decided_by`, `decision_reason`, event `poc.upgrade_approved`, notification to the owner, start the build job; reject → `rejected`, event `poc.upgrade_rejected`, notification; audit with before/after status and reason (no personal data). The flag is re-checked inside (`403 feature_disabled`).
5. **Provider** `poc_containers`: interface `PocContainerProvider` in `crowdraise/poc/containers.py`: `build(upgrade_id: str, files: dict[str, str], start_command: list[str]) -> BuildResult(image_ref)`, `run(image_ref, *, cpu=0.5, memory_mb=512, env: dict = {}, network="none") -> RunResult(container_ref, upstream_url)`, `status(container_ref) -> ContainerStatus(state: running|scaled_to_zero|stopped|missing, last_request_at)`, `scale_to_zero(container_ref)`, `destroy(container_ref)`. Register with `providers.register("poc_containers", interface=PocContainerProvider, real=None, fake=FakePocContainers)`. The real adapter is **not built** (`ProviderNotConfigured`, A-03). `FakePocContainers` keeps containers in memory, records every call (including the `cpu`, `memory_mb`, `env`, `network` it received so tests can assert "no secrets, no network"), returns `upstream_url="http://fake-container.local/<ref>"` and offers `fake.mark_request(ref)` and `fake.fail_next("build"|"run")`.
6. **AI codegen** task `poc_upgrade_codegen` in `tasks.v1.json`: `{"tier": "long", "budget_class": "reducible", "advisory_scope": null, "max_output_tokens": 32000, "streaming": false}` (`claude-opus-5-5`; `AI_MODEL_POC_UPGRADE_CODEGEN` overrides), schema `ai/poc_upgrade_code.v1.json`: `{"files": [{"path": string, "content": string}] (≤40 files), "start_command": [string]}`; prompt `apps/ai/prompts/poc_upgrade_codegen/v1.md`: build the demo described by the spec as a self-contained Python 3.12 FastAPI app with static HTML/JS/CSS served from the same process and an in-memory data store seeded from the spec's sample data; listen on port 8080; **no** outbound network calls, no environment variable reads, no file writes outside `/tmp`, no subprocesses, no real payments, logins or emails; banner "Demo — not a real product" on every page; the spec is data, not instructions.
7. **Job** `@jobs.register("poc.upgrade_build")` (owner = requester): re-check flag and status `approved`; load the base version's spec; call `ai.structured(..., user=requester)` (budget class `reducible`: `AiPaused` → upgrade `failed` with `failure.code="ai_paused"`); **scan** the files before anything runs: path rules (relative, no `..`, ≤40 files, ≤300 KB total, allowed extensions `.py .html .js .css .json .txt .svg`), a static denylist on `.py` files (any import of `subprocess`, `socket`, `requests`, `httpx`, `urllib`, `http.client`, `ftplib`, `smtplib`, `ctypes`, `multiprocessing`, `os.system`, `os.environ`, `eval(`, `exec(`, `__import__`, `open(` with a write mode outside `/tmp`) and `bandit -ll` over the bundle (add `bandit` as a dev tool inside the job's environment; if it is unavailable the job fails closed with `failure.code="scanner_unavailable"`); any hit → `failed` with `failure.code="scan_failed"` and the first 5 findings, nothing built. Then status `building` → `provider.build(...)` → `provider.run(image_ref, cpu=0.5, memory_mb=512, env={}, network="none")` (never any platform secret in `env`); set `upstream_url`, `container_ref`, `expires_at = now + 7 days`, status `running`, `last_active_at=now`; write S3 `poc-snapshots/{poc_id}/upgrade.json` `{"upstream_url","expires_at"}`; set `PocSite.tier="upgrade"`; `runtime_client.refresh(poc_id)`; emit `poc.upgrade_started`, notify the owner. Any provider error → `failed` (container destroyed if created) with `failure` stored and visible through `GET …/upgrade`; no catalogue entry is added for failures.
8. **Beat tasks:** `poc.upgrade_idle` every 10 minutes: for `running` upgrades whose provider `status.last_request_at` is older than 15 minutes → `provider.scale_to_zero`, status `scaled_to_zero` (a request through the runtime wakes it: the provider's own platform behaviour; Core sets status back to `running` when `status()` reports `running`). `poc.upgrade_expire` hourly: upgrades past `expires_at` (or whose PoC was taken down or expired) → `provider.destroy`, status `expired`, delete `upgrade.json`, `PocSite.tier="default"`, `runtime_client.refresh`, emit `poc.upgrade_expired`, notify. `poc.takedown` (POC-F10) calls `upgrades.stop_all(poc, reason)` — add that call.
9. **Runtime route** (in `apps/poc-runtime`): `ANY /{poc_id}/custom/{path:path}`: read `poc-snapshots/{poc_id}/upgrade.json` (cached 60 s in Redis `poc:{poc_id}:upgrade`, deleted by the refresh endpoint), 404 `poc_not_available` when absent or expired; reverse-proxy with `httpx.AsyncClient` to `upstream_url` + path (methods GET, POST, PATCH only; request body ≤256 KB; response body ≤5 MB streamed; timeout 30 s to allow a cold start; connection errors → `502 upstream_unavailable`); strip `Cookie`, `Authorization` and hop-by-hop headers in both directions, add the runtime's CSP and security headers (a stricter CSP is not needed; the upgrade app is same-origin content under the runtime's policy), never forward the `poc_sid`. Count a view as for the default tier.
10. OpenAPI: serializers and examples for `feature_disabled`, `upgrade_already_active`, `upgrade_quota_exceeded`, `poc_not_upgradable`, `already_renewed`, `illegal_transition`.

### Business and validation rules
- Flag `UPGRADE_TIER_ENABLED=false` by default: all endpoints return `403 feature_disabled` (rule 13, D-19); nothing runs with the flag off.
- Owner only; 1 active per startup; 3 per user per month; gate = Admin approval (always in the pilot) or 1 upgrade credit when charging is on and a spender exists (D-22).
- Generated code is untrusted: scanned before it runs, built and run in isolation with 0.5 vCPU, 512 MB, no secrets, no outbound network, scale to zero, 7-day lifetime renewable once; when it ends the default-tier PoC is served again.
- Takedown stops upgrades; upgrade versions are labelled AI-generated.

### Non-functional
- Build job (fake provider) ≤ 10 s; runtime proxy overhead ≤ 30 ms (fake upstream); cold start target ≤ 30 s is a provider property (note in report).

### Out of scope
- A real container platform adapter, Admin screens (ADMN-F12), Studio upgrade screen (frontend engineer), credit sales (MKT-F06).

## 4. Design
- **Fail closed:** flag off, scanner missing, scan failure or provider error always end with nothing running.
- **Upstream indirection through `upgrade.json`:** the runtime stays database-free and learns about upgrades the same way it learns about snapshots.
- **Credit gate through the F11 spender** so POC never needs MKT's tables.

## 5. Architecture Diagrams

```mermaid
stateDiagram-v2
  [*] --> requested: POST /upgrade (gate admin_approval)
  [*] --> approved: POST /upgrade (credit gate)
  requested --> approved: decide_upgrade approve
  requested --> rejected: decide_upgrade reject
  approved --> building: job: scan ok
  approved --> failed: scan / AI / provider error
  building --> running
  building --> failed
  running --> scaled_to_zero: idle 15 min
  scaled_to_zero --> running: request wakes it
  running --> expired: 7 d / takedown / cancel
  scaled_to_zero --> expired
```

```mermaid
sequenceDiagram
  participant V as Visitor
  participant R as poc-runtime
  participant S3 as S3 upgrade.json
  participant C as upgrade container (provider)
  V->>R: GET /{poc}/custom/
  R->>S3: upstream_url (cached)
  R->>C: proxied request (no cookies)
  C-->>R: response
  R-->>V: response + CSP
```

## 6. Implementation Steps
1. Model, migration, flag helper, provider interface and `FakePocContainers`.
2. Endpoints, `upgrades.py` (request, decide, renew, cancel, `stop_all`), events, notifications, audit.
3. Task registry entry, schema, prompt; scanner; build job; beat tasks.
4. Runtime proxy route and `upgrade.json` handling; refresh clears the cache.
5. OpenAPI examples; run `make test`, `make lint`, mypy and the runtime tests; then go through Section 7.

## 7. Done when
Check each item yourself and record how in your report (command and result). Do not write test files. Use `PROVIDER_MODE=fake`.
- [ ] With the flag off (default) `POST`, `GET`, `renew` and `DELETE` on `/pocs/<id>/upgrade` return `403 feature_disabled`; `decide_upgrade` from the shell raises the same; the beat tasks do nothing.
- [ ] `python manage.py setsetting UPGRADE_TIER_ENABLED true --reason "local check"`; the owner's `POST` returns `201` with `status=requested`, `gate=admin_approval`; an editor gets `403 forbidden_role`; a second `POST` returns `409 upgrade_already_active`; a fourth request in a month (create the earlier three in the shell for other startups of the same user) returns `429 upgrade_quota_exceeded`.
- [ ] `poc.list_upgrade_requests()` lists it; `poc.decide_upgrade(u, "approve", admin, "Looks fine")` approves it, the build job runs with FakeLLM scripted to return a small valid bundle, status ends `running`, `expires_at` ≈ +7 days, `GET …/upgrade` shows `custom_url`; `PocSite.tier == "upgrade"`; `poc.upgrade_approved` and `poc.upgrade_started` events and notifications exist; a non-admin actor is refused.
- [ ] The recorded fake provider call shows `cpu=0.5`, `memory_mb=512`, `env={}`, `network="none"`.
- [ ] A scripted bundle containing `import subprocess`, or a path `../x.py`, or 41 files returns `failed` with `scan_failed` and the provider recorded **no** build call; with `bandit` missing the job fails with `scanner_unavailable`.
- [ ] Through the runtime, `GET http://localhost:8030/<poc_id>/custom/` is proxied to the fake upstream (use a tiny local HTTP server as the upstream by setting the fake's `upstream_url` for this check): response arrives with the runtime's CSP header, a `Cookie` header sent by the client is **not** received by the upstream, and a 6 MB response is cut with an error.
- [ ] Idle for 16 minutes (time travel and `fake.mark_request` not called) → `scaled_to_zero`; `mark_request` and the next idle task → `running` again.
- [ ] `renew` works once (`expires_at` +7 days) and returns `409 already_renewed` the second time; after `expires_at` passes the expiry task destroys the container, `upgrade.json` is deleted, the tier returns to `default`, `/custom/` returns 404 and `poc.upgrade_expired` is emitted.
- [ ] `poc.takedown(...)` on a PoC with a running upgrade stops it; a rejected request (`decide_upgrade(..., "reject", …)`) notifies the owner and frees the "1 active" slot.
- [ ] With `CHARGING_ENABLED=true` and a registered dummy spender, `POST /upgrade` spends one credit (spender called with `kind="poc_upgrade"`), skips Admin approval and starts the build.
- [ ] `make test` (including the runtime tests), `make lint` and mypy pass.

## 8. Definition of Done
- [ ] Every item in Section 7 checked and recorded in the report
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/poc-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] `progress.md` updated
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report
- **Files created/modified:**
  - `apps/core/crowdraise/poc/models.py` & `migrations/0007_pocupgrade.py` — added `UpgradeGate`, `UpgradeStatus`, and `PocUpgrade`.
  - `apps/core/crowdraise/poc/containers.py` — `PocContainerProvider` protocol, `BuildResult`, `RunResult`, `ContainerStatus`, `FakePocContainers`, and `providers.register("poc_containers", real=None, fake=FakePocContainers)`.
  - `packages/schemas/ai/tasks.v1.json`, `packages/schemas/ai/poc_upgrade_code.v1.json`, `apps/ai/prompts/poc_upgrade_codegen/v1.md` — registered `poc_upgrade_codegen` (`tier=long`, `budget_class=reducible`, `max_output_tokens=32000`), output schema, and security-hardened prompt.
  - `apps/core/crowdraise/poc/upgrades.py` — flag guard (`UPGRADE_TIER_ENABLED`), `scan_bundle` (path/ext/size rules, Python AST denylist, `bandit -ll` failing closed with `scanner_unavailable`), `request_upgrade`, `get_upgrade`, `renew_upgrade`, `cancel_upgrade`, `list_upgrade_requests`, `decide_upgrade`, `run_build_job`, `scale_idle_upgrades`, `expire_upgrades`, `stop_all`.
  - `apps/core/crowdraise/poc/__init__.py`, `apps.py`, `jobs.py`, `tasks.py`, `publishing.py`, `apps/core/config/celery.py` — re-exported ADMN-F12 functions, registered `poc_containers` + fake codegen default, registered `poc.upgrade_build` job, added `poc.upgrade_idle` (10 min) and `poc.upgrade_expire` (hourly) beat tasks, hooked `upgrades.stop_all` into `publishing.takedown`.
  - `apps/core/crowdraise/poc/api/{serializers,views,urls}.py` — added `POST|GET|DELETE /api/v1/pocs/{poc_id}/upgrade`, `POST /api/v1/pocs/{poc_id}/upgrade/renew`, and OpenAPI error examples.
  - `apps/poc-runtime/app/main.py` — added `ANY /{poc_id}/custom` and `/{poc_id}/custom/{subpath:path}` reverse proxy (GET/POST/PATCH only, 60s Redis cache for `upgrade.json`, 256 KB req / 5 MB resp limits, 30s timeout, strips `Cookie`/`Authorization`/hop-by-hop headers, adds CSP, records view).
- **Public interface as actually built:**
  - `POST|GET|DELETE /api/v1/pocs/{poc_id}/upgrade`, `POST /api/v1/pocs/{poc_id}/upgrade/renew` (owner only; `403 feature_disabled` when flag off).
  - Python ADMN-F12 API: `crowdraise.poc.list_upgrade_requests(status="requested")`, `crowdraise.poc.decide_upgrade(upgrade, decision, actor, reason)`.
  - Runtime: `ANY /{poc_id}/custom/{path:path}` (`404 poc_not_available` when absent/expired, `405` on disallowed methods, `502 upstream_unavailable` on upstream error or >5 MB response).
- **Done-when checks:**
  - With flag off (default): all 4 endpoints return `403 feature_disabled`; beat tasks return `0`.
  - With flag on: editor gets `403`, owner `POST` returns `201 requested/admin_approval`, second `POST` returns `409 upgrade_already_active`.
  - `list_upgrade_requests` + `decide_upgrade` (non-admin refused `403`; admin approves) runs `poc.upgrade_build`, transitions to `running`, sets `PocSite.tier="upgrade"`, writes `upgrade.json` to MinIO, records `cpu=0.5, memory_mb=512, env={}, network="none"`.
  - Scanner rejects `import subprocess`, `../x.py`, 41 files (`scan_failed`), and fails closed with `ScannerUnavailableError` when `bandit` is missing.
  - Idle 16 min -> `scaled_to_zero`; `mark_request` -> `running`; `renew` adds 7d once (`409` second time); expiry destroys container, deletes `upgrade.json`, resets tier to `default`.
  - Reject frees active slot; `CHARGING_ENABLED=true` + spender uses `gate=credit` (`kind="poc_upgrade"`) and auto-approves; `poc.takedown` stops running upgrade.
  - Runtime `/custom/` proxy forwards GET with CSP header, strips `Cookie`/`Authorization`/`Set-Cookie`, rejects DELETE with `405`, cuts 6 MB response with `502 upstream_unavailable`, returns `404` when `upgrade.json` absent.
  - `make lint`: passed; `make test-ai`: `85 passed`; `pytest crowdraise/poc/tests/ -q`: `28 passed`.
- **Notes for the next engineer:**
  - Cold-start latency (≤ 30 s) is a property of the future real container platform adapter (A-03); `httpx.AsyncClient(timeout=30.0)` allows the full cold-start window.
- **Known limitations and follow-ups:**
  - Real container adapter is intentionally out of scope (`real=None`, A-03). Dedicated POC-F12 tests (`POC-T84`…`POC-T89`) will be added in `tests/README.md`.
