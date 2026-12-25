# PLAT-F13: AI service skeleton and service-to-service auth

Module: PLAT (Platform Foundation)   Order: 13 of 19   Size: M
Depends on: PLAT-F02, PLAT-F09   Unlocks: PLAT-F14, PLAT-F15, POC-F06, ADVS-F01

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/plat-module.md` and the Implementation Reports of PLAT-F02, PLAT-F03 and PLAT-F09. Reuse the error envelope format, redaction rules, `providers.register/get` and the minimal `apps/ai/app/main.py` from PLAT-F03. Do not duplicate them. Do not implement anything outside this file's scope.

## 1. Goal
Stand up the FastAPI AI service that will host every LLM call, agent and RAG pipeline, and make it reachable only by Core (and later the gateway) through short-lived, audience-bound service JWTs with key rotation (spec §5.1, §5.3). The same token mechanism also protects Core's `/internal/...` endpoints, which the real-time gateway calls in PLAT-F15.

## 2. Context From Earlier Work
- PLAT-F03: `apps/ai/app/main.py` with `GET /health/live`, AI Dockerfile, CI job `test-ai`.
- PLAT-F02: Core error envelope `{"error":{"code","message","details","request_id"}}`, request-id rules (`^[A-Za-z0-9\-_.]{8,128}$`), `redact()`.
- PLAT-F09: Core `providers.register(name, interface, real, fake, timeout_s)`, `GuardedProvider`, `ProviderError`, `ProviderUnavailable`.

## 3. Requirements

### Functional (spec §5.1, §5.3, §6.5)
1. **Service JWT key ring** (shared by all services): env `SERVICE_JWT_KEYS` = JSON `{"<kid>": "<base64 32-byte secret>"}` and `SERVICE_JWT_ACTIVE_KID`. Algorithm HS256 (decided: 32-byte secrets). Validation rules as for `ENCRYPTION_KEYS` (PLAT-F11): bad config → startup error without printing secrets.
2. **Token format**: header `{"alg":"HS256","typ":"JWT","kid":"<active kid>"}`; claims `iss` (`core` | `realtime`), `aud` (`ai` | `core`), `sub` (user UUID string or `"system"`), `iat`, `exp` (≤ `iat + 300`), `jti` (UUID4), `rid` (request id), `task` (optional string). A small shared Python module is **copied** into each service (no cross-service imports): `service_jwt.py` with `mint(iss, aud, sub, rid, task=None, ttl=120) -> str` and `verify(token, expected_aud, allowed_iss: set[str]) -> Claims`. Verify rejects: unknown kid, bad signature, wrong `aud`, `iss` not allowed, expired (no leeway beyond 10 s), `exp - iat > 300`, missing claims. Use `PyJWT`.
3. **AI service (FastAPI 0.165)** structure: `app/main.py` (app factory `create_app()`), `app/config.py` (pydantic-settings), `app/auth.py` (dependency `require_service_jwt` → `Claims`, expected aud `ai`, allowed iss `{"core"}`), `app/errors.py` (exception handlers producing the same error envelope as Core; `HTTPException`, `RequestValidationError` → `400 validation_error` with `details.fields`, unhandled → `500 internal_error` without stack trace), `app/logging.py` (structlog JSON, `service="ai"`, redaction of the same keys as Core), `app/middleware.py` (request id: take `X-Request-ID` if valid else the `rid` claim else new UUID; echo header).
4. **AI endpoints in this feature**:
   - `GET /health/live` → 200 `{"status":"ok"}` (no auth).
   - `GET /health/ready` → 200 `{"status":"ok","checks":{"config":"ok"}}` (no external calls; later features may add checks).
   - `GET /v1/whoami` (service JWT required) → `{"iss","sub","rid","task"}`; used by tests and smoke checks.
   - Missing/invalid token → `401 {"error":{"code":"unauthenticated",...}}`; valid token with wrong audience → `401` too (no detail on which check failed).
5. **AI request context**: every authenticated request exposes `RequestContext(user_id, request_id, task, token_budget)` built from the JWT and the JSON body field `token_budget` (int, optional, default from `AI_DEFAULT_TOKEN_BUDGET` = 8000) (spec §6.5: request_id, user_id, token budget, task).
6. **Core side**:
   - `crowdraise/platform/service_auth.py`: DRF authentication class `ServiceJWTAuthentication` (expects `Authorization: Bearer <service jwt>`, aud `core`, allowed iss `{"realtime","ai"}`), sets `request.service = Claims` and `request.user = AnonymousUser`; permission class `IsService` (allows only requests authenticated this way). All `/internal/...` views use exactly these two classes.
   - `crowdraise/platform/ai_client.py`: `AIClient` interface with `post(path: str, json: dict, *, user_id: str | None, task: str | None) -> dict` and `stream(path, json, *, user_id, task) -> Iterator[dict]` (SSE events parsed as dicts; used by PLAT-F14). `HttpAIClient` (real): base URL `AI_SERVICE_URL`, mints a fresh token per call (`iss=core`, `aud=ai`, `sub=user_id or "system"`, `rid` = current request id, ttl 120 s), sends `X-Request-ID`, timeout from the provider context (120 s), maps AI service 4xx/5xx envelopes back to `DomainError(code, message, status, details)` and transport errors to `ProviderError`. `FakeAIClient`: scripted responses per path (`fake.script(path, response | exception)`), records calls.
   - Register provider `llm` in Core: `providers.register("llm", interface=AIClient, real=HttpAIClient, fake=FakeAIClient, timeout_s=120)`.
   - Internal test endpoint `GET /internal/ping` (service JWT) → `{"ok": true, "iss": "<caller>"}`.
7. Env vars added to `.env.example` for both services: `SERVICE_JWT_KEYS`, `SERVICE_JWT_ACTIVE_KID`, `AI_SERVICE_URL` (Core), `AI_DEFAULT_TOKEN_BUDGET` (AI), `PROVIDER_LLM` (Core).
8. Network: in Compose the AI service publishes no host port in the `app` profile except for local debugging behind a variable (`AI_PUBLISH_PORT`, default unset). Document that in production the AI service is on a private network only.

### Business and validation rules
- Service JWT: `iss=core`, `aud=ai`, `exp ≤ 300 s`, `jti`, `kid` header, HS256 with 32-byte keys (module plan).
- The AI service has no connection to Core's database (no DB settings, no psycopg dependency in `apps/ai`).
- Requests carry `request_id`, `user_id`, `task`, `token_budget` (§6.5).

### Non-functional
- Token mint + verify < 1 ms. Key rotation: add a new kid to every service, switch `SERVICE_JWT_ACTIVE_KID`, remove the old kid after 10 minutes; tokens from both kids verify during overlap.

### Out of scope
- LLM endpoints (PLAT-F14). Gateway (PLAT-F15). jti replay cache (tokens live ≤ 300 s and travel on a private network; recorded as a known limitation).

## 4. Design
- **Symmetric HS256 shared key ring** is simplest for three internal services with one trust domain. Rejected: EdDSA key pairs (more key management for no gain inside one private network); mTLS (operational overhead now).
- **Copy `service_jwt.py`** into each service with an identical test vector suite, rather than a shared package, so services build and deploy independently (`packages/` holds only data schemas).
- Example:
```http
GET /v1/whoami
Authorization: Bearer eyJhbGciOiJIUzI1NiIsImtpZCI6ImsxIn0...
200 {"iss":"core","sub":"9c1e...","rid":"6f1c...","task":null}
```

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant CS as Core service code
  participant P as providers.get("llm")
  participant H as HttpAIClient
  participant AI as AI service
  CS->>P: post("/v1/...", json, user_id, task)
  P->>H: (breaker, 120 s timeout)
  H->>H: mint JWT iss=core aud=ai ttl 120
  H->>AI: POST + Bearer + X-Request-ID
  AI->>AI: require_service_jwt (kid, sig, aud, iss, exp)
  AI-->>H: JSON or error envelope
  H-->>CS: dict or DomainError / ProviderError
```

```mermaid
flowchart LR
  F09[PLAT-F09 registry ✅] --> LLMP[provider llm: HttpAIClient / FakeAIClient]
  LLMP --> AISVC[AI service FastAPI]
  AISVC --> AUTH[require_service_jwt]
  CORE_INT["/Core /internal/*"] --> SJA[ServiceJWTAuthentication + IsService]
  RT[gateway, PLAT-F15] -.-> CORE_INT
  KEYS[SERVICE_JWT_KEYS] --> AUTH
  KEYS --> SJA
  KEYS --> LLMP
```

## 6. Implementation Steps
1. Add `PyJWT` to Core and AI; `fastapi` (already 0.165 from PLAT-F03), `uvicorn`, `pydantic-settings`, `structlog`, `httpx` to AI.
2. Write `service_jwt.py` in Core (`crowdraise/platform/service_jwt.py`) and AI (`app/service_jwt.py`) with the same test vectors (fixed keys, fixed time via time-machine).
3. Build the AI app factory, config, logging, middleware, error handlers, auth dependency and the three endpoints.
4. Build Core `ServiceJWTAuthentication`, `IsService`, `/internal/ping`.
5. Build `AIClient`, `HttpAIClient`, `FakeAIClient`; register provider `llm`.
6. Update `.env.example`, Compose `app` profile (AI env), README notes.
7. Write tests in both services; run `make test-core`, `make test-ai`, `make lint`.

## 7. Test Plan (the Implementer must write and run these)

| ID | Scenario | Input | Expected result | Type |
|---|---|---|---|---|
| T01 | Mint/verify round trip | Mint iss core aud ai; verify aud ai iss {core} | Claims match | unit |
| T02 | Wrong audience | Token aud `core` sent to AI `/v1/whoami` | 401 `unauthenticated` | security |
| T03 | Wrong issuer | iss `realtime` to AI | 401 | security |
| T04 | Expired | Token at iat−400 s | 401 | security |
| T05 | TTL too long | `exp - iat = 600` (hand-made token) | 401 | security |
| T06 | Unknown kid | Header kid `zz` | 401 | security |
| T07 | Tampered signature | Change one char | 401 | security |
| T08 | Key rotation overlap | Keys {k1,k2}, active k2; token signed with k1 | Verifies; after removing k1 → 401 | edge |
| T09 | Missing token | No Authorization | 401 envelope with `request_id` | negative |
| T10 | whoami | Valid token with sub, rid | 200 with iss, sub, rid | unit |
| T11 | AI validation error | POST to a test route with bad body | 400 `validation_error`, `details.fields` | unit |
| T12 | AI unhandled error | Test route raising | 500 `internal_error`, no traceback in body | security |
| T13 | Core internal auth | `GET /internal/ping` with iss realtime aud core | 200 `{"ok":true,"iss":"realtime"}`; user JWT or none → 401 | security |
| T14 | HttpAIClient end-to-end | Core client against AI app via `httpx.ASGITransport` or a live uvicorn on a random port | `post("/v1/whoami")` returns sub and rid equal to Core's request id | integration |
| T15 | Error mapping | AI returns 400 `validation_error` | Core raises `DomainError("validation_error", ..., 400)` | unit |
| T16 | Transport failure counted | AI unreachable | `ProviderError`; after 5 failures the `llm` breaker opens → `ProviderUnavailable` | integration |
| T17 | Fake client | `FakeAIClient.script("/v1/x", {"a":1})` | `providers.get("llm").post("/v1/x", {})` returns `{"a":1}`; call recorded | unit |
| T18 | No DB in AI | Inspect `apps/ai` deps and settings | No psycopg/Django; test asserts `import psycopg` fails in the AI env | edge |
| T19 | Redaction in AI logs | Log `{"token":"x"}` | `[REDACTED]` | unit |
| T20 | Regression | Earlier PLAT tests | All pass | integration |

## 8. Definition of Done
- [ ] All tests in Section 7 written and passing
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/plat-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report

### Files created/modified
- `apps/core/crowdraise/platform/service_jwt.py` and `apps/ai/app/service_jwt.py` (byte-identical copies, checked by tests in both services): `configure`, `load_keyring`, `mint`, `verify`, `Claims`, `InvalidServiceToken`, `ServiceJWTConfigError`.
- AI service: `app/{config,logging,errors,middleware,auth,main}.py` (`create_app()` factory, `require_service_jwt`, `request_context`, `/health/live`, `/health/ready`, `/v1/whoami`, `/v1/context`); `Dockerfile` CMD now `uvicorn --factory app.main:create_app`; `pyproject.toml`/`uv.lock` (PyJWT, pydantic-settings, structlog, httpx, dev: time-machine).
- Core: `platform/service_auth.py` (`ServiceJWTAuthentication`, `IsService`), `platform/internal.py` + `internal_urlpatterns` (`GET /internal/ping`), `platform/ai_client.py` (`AIClient`, `HttpAIClient`, `FakeAIClient`, provider `llm`), `platform/apps.py` (`ready()` registers the provider), `config/settings.py` (`SERVICE_JWT_*`, `AI_SERVICE_URL`), `config/urls.py` (`/internal/`), PyJWT dependency.
- Infra: `infra/.env.example`, `infra/docker-compose.yml` (core env and `ai` service env), new `infra/docker-compose.ai-debug.yml`, `.github/workflows/ci.yml` (per-run service JWT keys, Docker smoke env, `uv sync` of the AI env before Core tests).
- Tests: `apps/ai/tests/test_service_auth.py` (+`conftest.py`, `test_health.py` adapted to the factory), `apps/core/crowdraise/platform/tests/test_service_auth.py`; F02/F09 config tests now list the `llm` provider.

### Public interface as built
- `service_jwt.mint(iss, aud, sub, rid, task=None, ttl=120)`; `verify(token, expected_aud, allowed_iss) -> Claims`. Rejects unknown kid, non-HS256, bad signature, wrong or list-valued `aud`, issuer not allowed, expired (10 s leeway), lifetime over 300 s, missing claims.
- AI: `Authorization: Bearer` required except `/health/*`; every failure is `401 unauthenticated`. A request id from `X-Request-ID` wins; otherwise the token's `rid` is adopted. `RequestContext(user_id, request_id, task, token_budget)` (`token_budget` from the JSON body, default `AI_DEFAULT_TOKEN_BUDGET`).
- Core: `providers.get("llm").post(path, json, user_id=, task=)` / `.stream(...)`; fake: `.script(path, response | exception | list)`.

### Deviations
1. **5xx from the AI service raises `ProviderError`, not `DomainError`**, so outages feed the circuit breaker (the spec maps 4xx and 5xx envelopes to `DomainError`; a `DomainError` never opens the breaker, which would make T16-style protection useless for AI 500s). 4xx envelopes become `DomainError` as specified.
2. `GET /internal/ping` is excluded from the public OpenAPI schema.
3. The AI debug port is an override file (`infra/docker-compose.ai-debug.yml`, needs `AI_PUBLISH_PORT`) because Compose cannot make a `ports:` entry conditional; the base file publishes nothing.
4. Extra AI route `POST /v1/context` exposes the request context for tests and smoke checks.
5. `stream()` is a generator, so the circuit breaker sees only the call setup, not failures while iterating; PLAT-F14 should handle that if it needs mid-stream failures counted.
6. T14 starts the real AI app with uvicorn in a subprocess using `apps/ai/.venv` (CI runs `uv sync --project ../ai` first). The test fails, not skips, if that environment is missing.
7. Built before PLAT-F12 at the user's request; F12 work is parked in a git stash and F12 stays 🟡.

### Tests
- `make test` -> **Core 239 passed** (12 new), **AI 37 passed** (35 new), realtime 2 passed. `make lint` and `make security` exit 0.

### Notes for the next engineer
- Rotation: add the new kid to `SERVICE_JWT_KEYS` in every service, switch `SERVICE_JWT_ACTIVE_KID`, remove the old kid after 10 minutes. After editing `service_jwt.py`, copy it to the other service (T21 fails otherwise).
- Internal views: `authentication_classes = (ServiceJWTAuthentication,)`, `permission_classes = (IsService,)`; the caller is in `request.service` / `request.auth`.
- Logging in the AI service is configured in `create_app()`; test log output via `capsys`.

### Known limitations and follow-ups
- No `jti` replay cache (tokens live at most 300 s on a private network, per the spec).
- The AI service must be on a private network in production; the shared HS256 key ring means any service holding it can mint tokens for any issuer.
