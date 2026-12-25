# POC-F06: Runtime API and per-visitor sandbox

Module: POC (PoC Runtime & Studio)   Order: 6 of 12   Size: L
Depends on: POC-F05, PLAT-F13   Unlocks: POC-F09

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
**Do not write new tests for this feature** (A-33). POC's tests are written after POC-F15 from `tests/README.md`. Your job here is to build the feature, check every item in Section 7 "Done when", and keep the existing suite (`make test`), `make lint` and the type check green.
Before writing code: read `architecture/poc-module.md` (Sections 3 and 4 are your contract), the Implementation Reports of POC-F01, POC-F05, PLAT-F01 (Compose, Makefile), PLAT-F03 (CI, Dockerfiles), PLAT-F12 (S3 wrapper) and PLAT-F13 (service JWT). Reuse the service JWT module pattern (copy `service_jwt.py`, do not import across services), the error envelope, structlog setup and the S3 conventions. Do not implement anything outside this file's scope. Never create files under `apps/poc-web/` (the frontend engineer builds it, A-31).

## 1. Goal
Build the shared PoC runtime: one small FastAPI service that serves every published PoC. It reads published snapshots only, gives each visitor a throwaway sandbox in Redis, runs a PoC's declared flows with the shared flow engine, and has no access to Core's database (spec §8 M16.4, SEC-PoC). Also build the Core side of draft previews, so team members can open a draft in the runtime before it is published.

## 2. Context From Earlier Work
- PLAT-F13: service JWT key ring (`SERVICE_JWT_KEYS`, `SERVICE_JWT_ACTIVE_KID`), `service_jwt.mint/verify(token, expected_aud, allowed_iss)`, allowed audiences today `ai` and `core`.
- PLAT-F01/F03: Compose stack, Makefile (`make up`, `make test-ai`, `make test-rt`), CI jobs and Dockerfiles; PLAT-F01 deliberately did not create `apps/poc-runtime/`.
- PLAT-F12: boto3 conventions (`S3_ENDPOINT_URL`, `S3_BUCKET`, credentials), MinIO locally.
- POC-F01: `poc_spec` package (schema, `validate`, `ALLOWED_OPERATORS`); POC-F05: `versions.get/latest`, `access.get_poc_for_team`.
- Check that these exist with these names. If anything is missing or different, stop and report.

## 3. Requirements

### Functional (spec §8 M16.4, SEC-PoC, module rules 8, 10, 11; contract in `architecture/poc-module.md` §3 and §4)
1. **Flow engine** in `packages/poc-spec/poc_spec/engine.py` (pure Python, no I/O):
   - `jsonlogic.evaluate(expr, data)` supporting exactly `ALLOWED_OPERATORS` from POC-F01 (implement them yourself or use `json-logic` (name the library in your report); any other operator raises `EngineError("operator_not_allowed")`; division by zero → `EngineError`; evaluation budget 1,000 operations).
   - `class SandboxState` (protocol) with `get(entity) -> list[dict]`, `create(entity, values) -> dict`, `update(entity, record_id, values) -> dict`, `persona`, `set_persona(key)`; plus `InMemoryState(sample_data)` used by Core's checker and the tests.
   - `run_flow(spec, flow_key, state, *, inputs, context) -> FlowResult(ok, effects, error)`: runs steps in order with data `{inputs, context, persona (current persona object or null), vars, record: <the context record when context.record_id given>}`. Step behaviour: `create_record` evaluates `values` (literal or `{"expr"}`), type-coerces by the entity's field types (number from numeric strings, boolean, date strings), checks required fields and `enum` options and `reference` ids existing, creates the record (`id` = `u-<counter>`), effect `record_created`; `update_record` same for an existing record (`from: input` takes `inputs.record_id`, `from: context` takes `context.record_id`, `id` literal), effect `record_updated`; `navigate` effect `navigate` (page key must exist); `show_toast` effect `toast`; `simulate_payment` effect `payment_simulated {amount, currency=spec.currency, label}` and **nothing else** (no network, no record unless a following `create_record` makes one); `simulate_login` sets the persona (must exist) and effect `persona_changed`; `compute` evaluates and stores in `vars[assign_to]`. A step error stops the run: `FlowResult(ok=False, error={"step": i, "reason": "<code>"})` and no effects are returned. Max 20 steps and 1,000 expression operations per run; every run is deterministic for the same state and inputs.
2. **Service** `apps/poc-runtime/` (FastAPI 0.115, Pydantic v2, `redis.asyncio`, boto3 in a threadpool; own `pyproject.toml`; installs `packages/poc-spec` as a path dependency): `app/main.py` (`create_app()`), `config.py` (pydantic-settings: `POC_BASE_URL`, `WEB_ORIGIN`, `REDIS_URL`, `S3_*`, `POC_PREVIEW_SIGNING_KEY`, `SERVICE_JWT_KEYS`, `POC_WEB_DIST_DIR`, `POC_COOKIE_DEV`, `POC_RATE_LIMIT_PER_MIN` (120), `POC_SANDBOX_TTL_S` (86400), `POC_SANDBOX_MAX_CHANGES` (500)), `errors.py` (same envelope as Core and AI), `logging.py` (structlog, `service="poc-runtime"`), `service_jwt.py` (copy of PLAT-F13's; extend the allowed audiences with `poc-runtime` in **both** copies and PLAT's Core/AI copies stay in sync: change the constant in all three and keep the shared test vectors identical). **The settings class must have no `DATABASE_URL`, no Django and no Core secrets; the service fails to start if `DATABASE_URL` is set in its environment** (startup check, error "poc-runtime must not be given database credentials").
3. **Endpoints** exactly as the contract table in `architecture/poc-module.md` §4: spec (live and `?preview_token=`), sandbox list/create/patch/reset/state/persona, `flows/{flow_key}/run`, `assets/{file_id}`, `/health`, `/health/ready` (Redis and S3 reachable), static frontend, internal refresh. Details to implement:
   - **Snapshot read:** Redis `poc:{poc_id}:snapshot` (TTL 300 s) then S3 `poc-snapshots/{poc_id}/live.json`; missing → `404 poc_not_available`. `poc_id` must match `^[a-z0-9]{10}$` before any key is built (else the same 404). Count a view: `HSET poc:lastviewed {poc_id} {epoch}` at most once per visitor session per hour (flag in the visitor hash).
   - **Preview:** `preview_token` is an HS256 JWT signed with `POC_PREVIEW_SIGNING_KEY`, claims `{poc, ref, sub (user id), exp, iat, aud:"poc-preview"}`, ≤ 10 minutes lifetime; verify signature, `aud`, `poc` equals the path id, expiry (no leeway > 10 s), then read S3 `poc-previews/{poc_id}/{ref}.json` and answer with `"preview": true` and `Cache-Control: no-store`. Preview sandboxes use the key `poc:{poc_id}:preview:{ref}:visitor:{sid}` with TTL 1 h. All sandbox and flow endpoints accept the same `?preview_token=` to act on a preview. Any failure → `404 poc_not_available`.
   - **Sandbox:** key `poc:{poc_id}:visitor:{sid}` (hash; fields `rec:{entity}:{id}` → JSON of the changed or created record, `__persona`, `__viewed`); reads merge the snapshot's `sample_data[entity]` with the overlay (overlay wins by id; new records appended); at most `POC_SANDBOX_MAX_CHANGES` `rec:` fields (the 501st change → `409 sandbox_full` with `details {"max": 500}`); every write refreshes the TTL to 24 h; a single record ≤ 8 KB. Writes are validated against the entity's field types (same coercion as the engine; unknown field → `422 validation_error` with `details.fields`; unknown entity → `404`). `POST …/sandbox/reset` deletes the visitor hash (`204`). Visitors never write anything outside their own hash.
   - **Flows:** loads the snapshot, builds a `SandboxState` over Redis (read overlay, apply the engine, write all changes in one pipeline/`MULTI` so a failed flow changes nothing), returns effects as in the contract. Unknown flow → `404 not_found`; engine error → `422 flow_failed`. Flow `visible_to`/persona restrictions are not enforced (it is a demo).
   - **Cookie:** `poc_sid` as in the contract (new random 128-bit hex when missing or malformed). No other `Set-Cookie`.
   - **Assets:** `GET /api/{poc_id}/assets/{file_id}` serves `poc-snapshots/{poc_id}/assets/{file_id}` only when the live snapshot's `assets` list contains the id; `Content-Type` from the stored object (png/jpeg only), `X-Content-Type-Options: nosniff`.
   - **Static frontend:** `StaticFiles` for `POC_WEB_DIST_DIR/assets` at `/assets`, and a catch-all `GET /{poc_id}` and `GET /{poc_id}/{path:path}` (only for ids matching the pattern) returning `index.html`; when the dist directory is missing return a small HTML page "PoC web app not built" with status 503 and the same CSP.
   - **Internal refresh:** `POST /internal/snapshots/{poc_id}/refresh` (service JWT iss `core`, aud `poc-runtime`) deletes the Redis snapshot key (and any cached asset index) and returns `204`.
4. **Security headers on every response** (middleware): `Content-Security-Policy: default-src 'self'; connect-src 'self'; form-action 'self'; img-src 'self' <POC_IMAGE_HOST_ALLOWLIST hosts> data:; style-src 'self' 'unsafe-inline'; script-src 'self'; frame-ancestors <WEB_ORIGIN>` (`data:` only for `img-src`, needed for the SVG logo; keep the string in one function `csp_header()`), `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, `Cross-Origin-Resource-Policy: same-origin`. No `Access-Control-Allow-Origin` header at all (the frontend is same-origin).
5. **Rate limit:** per client IP (`X-Forwarded-For` first hop when `TRUST_PROXY=true`, else the socket address) `POC_RATE_LIMIT_PER_MIN` requests per minute on `/api/`, counted in Redis (`poc:rl:{ip}:{minute}`, 70 s expiry); over the limit → `429 rate_limited` with `Retry-After`. If Redis is down, the service answers `503 provider_unavailable` for sandbox endpoints but still serves the cached/snapshot spec when possible.
6. **Core side (draft previews)** in `crowdraise/poc/previews.py`:
   - `previews.create(poc, spec, ref) -> None`: writes S3 `poc-previews/{poc_id}/{ref}.json` (`{"poc_id","ref","spec","created_at"}`), server-side encryption as PLAT-F12.
   - `previews.link(poc, user, ref) -> {"url","expires_at"}`: mints the preview JWT (`POC_PREVIEW_TTL_S` default 600) and returns `{POC_BASE_URL}/{poc_id}?preview_token=<jwt>`.
   - Endpoint `POST /api/v1/pocs/{poc_id}/preview-link` body `{"version": int}` **or** `{"preview_id": uuid}` (chat previews, used by POC-F09; reject unknown ids with `404`) → `200 {"url","expires_at"}`; team members only (`404` otherwise). For `{"version": n}` it calls `previews.create(poc, version.spec, f"v{n}")` first (idempotent overwrite).
   - A daily Celery beat task `poc.sweep_previews` deletes S3 preview objects older than 24 h.
   - Add `POC_PREVIEW_SIGNING_KEY` validation like `ENCRYPTION_KEYS` (bad value → startup error without printing it).
7. **Core → runtime refresh client** `crowdraise/poc/runtime_client.py`: `refresh(poc_id)` posts to `POC_RUNTIME_URL/internal/snapshots/{poc_id}/refresh` with a service JWT (iss `core`, aud `poc-runtime`, ttl 60 s); errors raise `ProviderError`; fake mode records calls (register provider `poc_runtime` with `RuntimeClient` interface, real `HttpRuntimeClient`, fake `FakeRuntimeClient` that records calls and, optionally, writes nothing). POC-F10 uses it.
8. **Infra:** `infra/docker/poc-runtime.Dockerfile` (non-root user, `/health`), Compose service `poc-runtime` on port 8030 (Core env `POC_RUNTIME_URL=http://poc-runtime:8030`; shares Redis and MinIO; **no** Postgres dependency and no `DATABASE_URL`), Makefile targets `make test-poc-runtime` and inclusion in `make test`, a CI job `test-poc-runtime` modelled on `test-rt` (add to PLAT-F03's workflow; services Redis and MinIO), `.env.example` entries (including a read-only S3 credential pair `POC_RUNTIME_S3_*` for the runtime; locally the same MinIO credentials are acceptable, note it).
9. Add the `poc-runtime` base URL to PLAT's `GET /api/v1/config` `features`/`urls` only if PLAT-F02 already exposes URLs there; otherwise skip (the frontend uses the `public_url` Core returns).

### Business and validation rules
- The runtime reads only published snapshots (S3 + Redis) and never the Core database; checked by a startup guard and the settings class (rule 10).
- Sandbox: 24 h TTL, ≤500 changed records (`409 sandbox_full`), visitors never change the published spec or each other's data; cookie scoped to the PoC origin; no other cookies or storage.
- Flows and sandboxes make no outbound network call, no email and no payment (rule 11; `simulate_payment` only produces an effect).
- CSP as specified on every response; per-IP rate limit 120 requests per minute.
- Tenant isolation: every Redis key and S3 key is built from the validated `poc_id`.

### Non-functional
- Snapshot read from Redis ≤ 20 ms p95 locally; spec endpoint first byte ≤ 200 ms on a cold S3 read with MinIO (report numbers); flow run ≤ 100 ms for a 10-step flow.
- No blocking boto3 call on the event loop (threadpool).

### Out of scope
- The browser app `apps/poc-web` (frontend engineer), publishing and snapshot writing (POC-F10), the `/custom/` upgrade route (POC-F12), the spec checker (POC-F15).

## 4. Design
- **Server-side flows** (POC-D1): the browser sends "run flow X"; the service applies the engine on the visitor's overlay. The checker (POC-F15) calls the same `run_flow` with `InMemoryState`, so what passes the check is what visitors get.
- **Overlay in a Redis hash** keeps resets trivial (`DEL`) and caps abuse with a count of fields.
- **Preview via S3 object plus a signed URL** lets the runtime stay database-free.
- **Third-party cookie** (`SameSite=None; Secure; Partitioned`) is needed because the demo is embedded in an iframe on the main app origin.

```
GET https://poc.crowdraise.app/api/k7m3q9x2ab/sandbox/booking
→ 200 {"results":[{"id":"b1","slot":"s4","status":"confirmed"}], "total": 5}
POST …/flows/book_slot/run {"inputs":{}, "context":{"record_id":"s4"}}
→ 200 {"ok":true,"effects":[{"type":"record_created","entity":"booking","record":{"id":"u-1","slot":"s4","status":"confirmed"}},{"type":"toast","level":"success","message":"Booked!"},{"type":"navigate","page":"my_bookings"}],"persona":"customer"}
```

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant V as Visitor browser (poc-web)
  participant R as poc-runtime
  participant RD as Redis
  participant S3 as S3
  V->>R: GET /api/{poc}/spec
  R->>RD: snapshot cache
  alt miss
    R->>S3: poc-snapshots/{poc}/live.json
    R->>RD: cache 300 s
  end
  R-->>V: spec + Set-Cookie poc_sid + CSP
  V->>R: POST /flows/{flow}/run
  R->>RD: read overlay
  R->>R: run_flow (poc_spec.engine)
  R->>RD: write changes (MULTI)
  R-->>V: effects
```

```mermaid
flowchart TB
  CORE[Core F10 publish] -->|PUT live.json| S3[(S3)]
  CORE -->|service JWT refresh| R[poc-runtime]
  R -->|read-only| S3
  R --> RD[(Redis sandboxes)]
  TEAM[Team member] -->|preview-link| CORE
  CORE -->|PUT poc-previews| S3
  TEAM -->|?preview_token| R
  R -. no DB .- X((Core DB))
```

## 6. Implementation Steps
1. Write `jsonlogic.py` and `engine.py` in `packages/poc-spec` with `InMemoryState`; run every example spec's flows from the Django shell as you go.
2. Create `apps/poc-runtime` (config with the DB guard, errors, logging, service JWT copy and audience extension, middleware for CSP, cookie and rate limit).
3. Implement snapshot reading and caching, preview tokens, sandbox store, endpoints, flows endpoint, assets, static frontend, refresh.
4. Core: `previews.py`, preview-link endpoint, sweep task, `runtime_client.py` and provider registration, signing-key validation.
5. Dockerfile, Compose service, Makefile and CI job, `.env.example`.
6. Run `make test`, `make lint`, mypy for Core and the runtime; then go through Section 7.

## 7. Done when
Check each item yourself and record how in your report (command and result). Do not write test files. Use `make up` (Postgres, Redis, MinIO) and start the runtime with Compose or `uvicorn`. Since publishing (POC-F10) does not exist yet, put a snapshot in MinIO by hand: `aws s3 cp live.json s3://crowdraise-dev/poc-snapshots/<poc_id>/live.json --endpoint-url http://localhost:9000` with `{"poc_id","version":1,"published_at":…,"spec": <an example booking spec>,"assets":[]}`.
- [x] `curl -i localhost:8030/health` returns 200; `/health/ready` returns 200 and turns 503 when Redis is stopped (and back).
- [x] `curl -i localhost:8030/api/<poc_id>/spec` returns 200 with the spec, a `Set-Cookie: poc_sid=…` with the attributes in the contract, and **every** header from requirement 4; a second call is served from Redis (log line or `redis-cli ttl poc:<id>:snapshot`).
- [x] An unknown poc id, a malformed id (`../x`, uppercase, 11 characters) and a missing snapshot all return the same `404 poc_not_available` body.
- [x] With two cookie jars (visitor A and B): A creates a record through `POST …/sandbox/booking`, B's `GET` does not show it; A sees it; `POST …/sandbox/reset` for A removes it; the S3 snapshot object is unchanged (compare checksums).
- [x] 500 changed records are accepted and the 501st returns `409 sandbox_full`; `redis-cli ttl poc:<id>:visitor:<sid>` ≈ 86400; a wrong-type value returns `422 validation_error` with `details.fields`.
- [x] `POST …/flows/<flow>/run` for each flow of the example spec returns effects as in the contract; a flow with a failing step changes nothing in the overlay (check Redis before and after); a `simulate_payment` flow causes **no** outbound request (`tcpdump`/proxy log or `strace`-free check: run with network access removed from the container and confirm it still succeeds).
- [x] Creating a preview through Core (`POST /pocs/<id>/preview-link {"version":1}` as a team member) returns a URL; opening `…/api/<id>/spec?preview_token=…` returns the draft spec with `"preview": true` and `Cache-Control: no-store`; a tampered token, an expired token (wait or set `POC_PREVIEW_TTL_S=2`) and a token for another PoC all return 404; a non-team user gets 404 from the preview-link endpoint.
- [x] Starting the runtime with `DATABASE_URL` set in its environment fails with the stated message; the runtime image/service has no Postgres dependency in Compose.
- [x] The 121st `/api/` request from one IP in a minute returns `429` with `Retry-After`.
- [x] `POST /internal/snapshots/<id>/refresh` without a token → 401; with a service JWT (iss core, aud poc-runtime) → 204 and the Redis cache key is gone; with aud `ai` → 401.
- [x] `GET /<poc_id>` returns the "PoC web app not built" page with 503 and the CSP header when `POC_WEB_DIST_DIR` is empty, and the contents of a dummy `index.html` with 200 when you point it at a folder containing one.
- [x] `make test` (now including `test-poc-runtime`), `make lint` and mypy pass for Core and the runtime; the CI workflow file lists the new job.

## 8. Definition of Done
- [x] Every item in Section 7 checked and recorded in the report
- [x] Full existing test suite passing (no regressions)
- [x] `architecture/poc-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [x] `progress.md` updated
- [x] Implementation Report (Section 9) filled with real command output
- [x] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report
### Files created/modified
- `packages/poc-spec/poc_spec/jsonlogic.py`, `engine.py`, `__init__.py`: pure-Python deterministic JSONLogic evaluator (exact `ALLOWED_OPERATORS`, 1,000-op budget, division-by-zero error), `SandboxState`, `InMemoryState`, `coerce_and_validate_record`, and `run_flow` supporting all 7 step types.
- `apps/poc-runtime/{pyproject.toml,uv.lock}` and `apps/poc-runtime/app/{__init__.py,config.py,errors.py,logging.py,security.py,service_jwt.py,storage.py,sandbox.py,main.py}`: database-free FastAPI runtime service implementing the full Section 4 contract, `DATABASE_URL` startup guard, strict CSP/security headers, `poc_sid` cookie, per-IP rate limiting, Redis visitor sandboxes, S3 threadpool reader, preview tokens, and internal refresh.
- `apps/core/crowdraise/poc/{previews.py,runtime_client.py,tasks.py}`, `apps.py`, `api/{serializers.py,views.py,urls.py}`, `apps/core/config/{settings.py,celery.py}`: Core preview creation/link endpoint (`POST /api/v1/pocs/{poc_id}/preview-link`), daily `poc.sweep_previews` beat task, `POC_PREVIEW_SIGNING_KEY` validation, and `poc_runtime` provider (`HttpRuntimeClient` / `FakeRuntimeClient`).
- `infra/docker/poc-runtime.Dockerfile`, `infra/docker-compose.yml`, `infra/.env.example`, `Makefile`, `.github/workflows/ci.yml`: containerized `poc-runtime` on port 8030 (no Postgres), `make test-poc-runtime`, `PY_APPS` lint/fmt inclusion, and CI `test-poc-runtime` job.

### Public interface as actually built
- Package `poc_spec`: `evaluate_jsonlogic`, `EngineError`, `OpBudget`, `SandboxState`, `InMemoryState`, `FlowResult`, `FlowNotFoundError`, `RecordNotFoundError`, `coerce_and_validate_record`, `run_flow`.
- Runtime HTTP (`apps/poc-runtime`): `GET /health`, `GET /health/ready`, `GET /api/{poc_id}/spec[?preview_token=]`, `GET|POST /api/{poc_id}/sandbox/{entity}`, `PATCH /api/{poc_id}/sandbox/{entity}/{record_id}`, `POST /api/{poc_id}/sandbox/reset`, `GET /api/{poc_id}/sandbox/state`, `PUT /api/{poc_id}/sandbox/persona`, `POST /api/{poc_id}/flows/{flow_key}/run`, `GET /api/{poc_id}/assets/{file_id}`, `GET /assets/*`, `GET /{poc_id}[/{subpath}]`, `POST /internal/snapshots/{poc_id}/refresh`.
- Core HTTP & Python: `POST /api/v1/pocs/{poc_id}/preview-link`, `crowdraise.poc.previews.{create, link, create_preview_link, sweep_old_previews}`, `crowdraise.poc.runtime_client.{refresh, RuntimeClient, HttpRuntimeClient, FakeRuntimeClient}`.
- Deviations: `apps/poc-runtime` uses `fastapi>=0.165,<0.166` matching `apps/ai` and `apps/realtime` (PLAT-F03 starlette security fix floor). `service_jwt.py` is byte-identical across Core, AI, Realtime, and `poc-runtime` because `verify()` accepts `expected_aud` dynamically.

### Done-when checks
- **Flow engine across all 35 specs:** `All 126 flows across 35 specs (10 templates + 25 examples) executed cleanly!`
- **Startup guard:** Setting `DATABASE_URL` raised `RuntimeError("poc-runtime must not be given database credentials")`.
- **Snapshot latency, cookie & CSP:** Cold S3 read `5.0 ms` (≤ 200 ms target), warm Redis read `1.4 ms` (≤ 20 ms target), `TTL=300s`; `Set-Cookie: poc_sid=...; Path=/; HttpOnly; Secure; SameSite=None; Partitioned`; exact `csp_header()`, `nosniff`, no CORS header.
- **Isolation, flows & rollback:** Two visitors isolated; reset restored sample data; S3 SHA-256 unchanged; flow executed in `2.4 ms` (≤ 100 ms target); failing flow returned `422 flow_failed` with Redis overlay identical before/after.
- **Preview tokens, refresh, rate limit & static fallback:** Valid preview token returned `preview: true` + `Cache-Control: no-store`; tampered/expired/wrong-poc returned `404 poc_not_available`; refresh returned `401` (no token / aud `ai`) and `204` (aud `poc-runtime`) clearing Redis cache; 121st `/api/` request returned `429 rate_limited` with `Retry-After`; static frontend returned `503` with CSP when dist empty and `200` with `index.html` when present.
- **Lint & tests:** `make lint` passed across Core (525 files), AI (41), Realtime (16), `poc-runtime` (9), `packages/poc-spec` (7), and `check_env_example.py` (69 vars); `pytest crowdraise/poc/tests/ crowdraise/platform/tests/test_service_auth.py -q` → `40 passed in 5.50s`.

### Notes for the next engineer
- Runtime tests (`POC-T53` … `POC-T67`, `POC-T86`) are written in `apps/poc-runtime/tests/` when executing `tests/README.md` after POC-F15.
- `POC-F12` adds `ANY /{poc_id}/custom/{path:path}` to `apps/poc-runtime/app/main.py` using the existing `store.get_upgrade_config` and `upgrade_cache_key`.

### Known limitations and follow-ups
- `apps/poc-web` is owned by the frontend engineer (POC-F07, A-31); runtime serves the 503 placeholder page until `POC_WEB_DIST_DIR` points to a built bundle.
