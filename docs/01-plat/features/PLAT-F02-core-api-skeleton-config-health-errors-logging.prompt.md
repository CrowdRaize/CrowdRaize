# PLAT-F02: Core API skeleton, config, health, errors, logging

Module: PLAT (Platform Foundation)   Order: 2 of 19   Size: M
Depends on: PLAT-F01   Unlocks: PLAT-F03, PLAT-F04, PLAT-F09, PLAT-F10, PLAT-F13

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/plat-module.md` and the Implementation Report of PLAT-F01. Reuse its layout, Makefile and Compose stack. Do not duplicate them. Do not implement anything outside this file's scope.

## 1. Goal
Create the Django 5.2 + DRF Core API that every business module plugs into: environment-driven settings, `/api/v1` routing, liveness and readiness endpoints, one error envelope for every failure, request-id propagation, redacted JSON logs, a public config endpoint and the OpenAPI schema the frontend engineer builds against (A-31).

## 2. Context From Earlier Work
- PLAT-F01: `apps/core/` uv project, `infra/docker-compose.yml` with Postgres and Redis, `infra/.env.example`, `Makefile` targets `up`, `test-core`, `lint`.
- Verify `make up` brings Postgres and Redis to healthy. If not, stop and report.

## 3. Requirements

### Functional (spec §6.4, §10 Observability, §5.1)
1. Django project at `apps/core/config/` (`settings.py`, `urls.py`, `wsgi.py`, `asgi.py`) and package `apps/core/crowdraise/` for apps. Create Django app `crowdraise.platform` (cross-cutting helpers live here).
2. Settings read only from environment variables (`django-environ`): `DJANGO_SECRET_KEY` (required, no default; startup fails with a clear error if missing), `DJANGO_DEBUG` (default false), `DJANGO_ALLOWED_HOSTS` (comma list), `DATABASE_URL`, `REDIS_URL`, `CORS_ALLOWED_ORIGINS` (comma list), `LOG_LEVEL` (default INFO), `PRODUCT_NAME` (default `CrowdRaise`), `PROVIDER_MODE` (`fake`|`real`, default `fake`). Add all to `infra/.env.example`.
3. Dependencies: `django==5.2.*`, `djangorestframework`, `django-environ`, `psycopg[binary]` 3, `redis`, `structlog`, `drf-spectacular`, `django-cors-headers`; dev: `pytest-django`, `factory_boy`, `time-machine`, `respx`.
4. Endpoints:
   - `GET /health/live` → `200 {"status":"ok"}` always (no DB access).
   - `GET /health/ready` → `200 {"status":"ok","checks":{"postgres":"ok","redis":"ok"}}` or `503 {"status":"unavailable","checks":{"postgres":"ok","redis":"error"}}`. Each check has a 2 s timeout. Not wrapped in the error envelope (load balancers read `status`).
   - `GET /api/v1/config` (public, no auth) →
     ```json
     {"product_name":"CrowdRaise","api_version":"v1",
      "provider_modes":{"payments":"fake","esign":"fake","email":"fake","push":"fake","embeddings":"fake","llm":"fake","malware_scan":"fake","identity_check":"fake","accreditation":"fake"},
      "features":{},
      "texts":{"ai_generated_label":"AI-generated — assistance only, not financial/legal advice",
               "ai_info_disclaimer":"AI output is informational only and is not investment advice.",
               "legal_disclaimer":"This is an informational draft, not legal advice. Review it with a qualified lawyer before signing."}}
     ```
     `provider_modes` here reads `PROVIDER_MODE` for every name; PLAT-F09 later replaces this with the registry's resolved modes. `features` stays `{}` until PLAT-F20 fills it. Never include secrets, keys or internal hostnames.
   - `GET /api/v1/schema` → OpenAPI 3 YAML/JSON (drf-spectacular), public in all environments. `GET /api/v1/schema/docs` → Swagger UI only when `DJANGO_DEBUG=true`.
5. Global DRF exception handler producing `{"error":{"code","message","details"}}` for every 4xx/5xx from DRF views, plus Django `handler404`/`handler500` returning the same JSON for `/api/` paths.
6. `DomainError(code: str, message: str, status: int = 400, details: dict | None = None)` in `crowdraise/platform/errors.py`; the handler maps it to the envelope.
7. Request-ID middleware: accept incoming `X-Request-ID` if it matches `^[A-Za-z0-9\-_.]{8,128}$`, else generate a UUID4; store in a contextvar; echo in the response header; bind into every log line.
8. structlog JSON logging to stdout with keys `ts`, `level`, `event`, `service="core"`, `request_id`, `user_id` (null until AUTH), `path`, `method`, `status`, `duration_ms` for the access log line. A redaction processor masks values whose key (case-insensitive, matched anywhere in nested dicts) contains: `password`, `token`, `secret`, `authorization`, `cookie`, `ssn`, `ein`, `tin`, `id_number`, `card`. Mask value: `"[REDACTED]"`. Expose it as `crowdraise.platform.logging.redact(obj) -> obj` (PLAT-F06 reuses it).

### Error mapping (exact)

| Source | Status | code | details |
|---|---|---|---|
| DRF `ValidationError` | 400 | `validation_error` | `{"fields": {<field>: [<msg>, ...]}}`; non-field errors under `"non_field_errors"` |
| DRF `NotAuthenticated` / `AuthenticationFailed` | 401 | `unauthenticated` | `{}` |
| DRF `PermissionDenied` | 403 | `forbidden_role` | `{}` |
| DRF `NotFound`, Django `Http404` | 404 | `not_found` | `{}` |
| DRF `MethodNotAllowed` | 405 | `method_not_allowed` | `{}` |
| DRF `UnsupportedMediaType` / `ParseError` | 415 / 400 | `unsupported_media_type` / `malformed_json` | `{}` |
| DRF `Throttled` | 429 | `rate_limited` | `{"retry_after": <int s>}` and `Retry-After` header |
| `DomainError` | its status | its code | its details |
| any other exception | 500 | `internal_error` | `{}`; message `"An unexpected error occurred."`; full traceback only in logs with the request id |

Every error response body also includes `"request_id"` inside `error`.

### Non-functional
- No stack trace ever appears in an HTTP body, even with `DJANGO_DEBUG=true` for `/api/` paths.
- `/health/live` responds under 50 ms; `/health/ready` under 2.5 s worst case.

### Out of scope
- Authentication (AUTH). Pagination, base models (PLAT-F04). Throttle classes (PLAT-F10; only the `Throttled` mapping is here).

## 4. Design
- **Django + DRF** fixed by the stack. Settings are a single module reading env; no per-environment settings files (rejected: they drift).
- **Readiness checks** run `SELECT 1` through Django's connection and `PING` on a `redis.Redis.from_url(REDIS_URL, socket_timeout=2)` client.
- **Error handler** lives in `crowdraise/platform/exceptions.py` and is set as `REST_FRAMEWORK["EXCEPTION_HANDLER"]`.
- **drf-spectacular** settings: title `CrowdRaise API`, version `v1`, `COMPONENT_SPLIT_REQUEST=True`, and a reusable `ErrorEnvelope` component referenced by an extension so every operation documents `4XX`/`5XX` with that schema.
- Files: `config/settings.py`, `config/urls.py`, `crowdraise/platform/{apps.py,errors.py,exceptions.py,middleware.py,logging.py,views.py,urls.py}`, `crowdraise/platform/tests/`.

Example error:
```http
GET /api/v1/nope
404
{"error":{"code":"not_found","message":"Not found.","details":{},"request_id":"6f1c..."}}
```

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant C as Client
  participant MW as RequestIdMiddleware
  participant V as DRF view
  participant EH as Exception handler
  participant L as structlog
  C->>MW: GET /api/v1/... (X-Request-ID?)
  MW->>V: request (request_id in contextvar)
  V-->>EH: raises DomainError / ValidationError
  EH-->>MW: {"error":{code,message,details,request_id}}
  MW->>L: access log (redacted)
  MW-->>C: response + X-Request-ID
```

```mermaid
flowchart LR
  F01[PLAT-F01 scaffold ✅] --> CORE[Core API config]
  CORE --> H["/health/live, /health/ready"]
  CORE --> CFG["/api/v1/config"]
  CORE --> SCH["/api/v1/schema"]
  CORE --> EH[Error envelope]
  CORE --> LOG[Request id + redacted logs]
  H --> PG[(Postgres)]
  H --> RD[(Redis)]
```

## 6. Implementation Steps
1. Add dependencies to `apps/core/pyproject.toml`; `uv lock`.
2. Create `config/` with env-driven settings, installed apps (`rest_framework`, `drf_spectacular`, `corsheaders`, `crowdraise.platform`), middleware order: `RequestIdMiddleware` first, then CORS, security, common.
3. Implement `errors.py` (`DomainError`) and `exceptions.py` (handler per the mapping table), plus `handler404`/`handler500`.
4. Implement `middleware.py` (request id + access log) and `logging.py` (structlog config + `redact`).
5. Implement health views and the config view; wire `urls.py` (`/health/...`, `/api/v1/config`, `/api/v1/schema`, docs when debug).
6. Configure pytest-django (`DJANGO_SETTINGS_MODULE=config.settings`, test DB on the Compose Postgres).
7. Write the Section 7 tests; run `make test-core` and `make lint`.

## 7. Test Plan (the Implementer must write and run these)

| ID | Scenario | Input | Expected result | Type |
|---|---|---|---|---|
| T01 | Liveness | `GET /health/live` | 200 `{"status":"ok"}` | unit |
| T02 | Readiness all ok | Postgres and Redis up | 200, both checks `ok` | integration |
| T03 | Readiness Redis down | Patch Redis URL to a closed port | 503, `redis:"error"`, `postgres:"ok"` | negative |
| T04 | Readiness DB down | Patch DB check to raise `OperationalError` | 503, `postgres:"error"` | negative |
| T05 | Config shape | `GET /api/v1/config` | 200; keys `product_name`, `api_version`, `provider_modes`, `features`, `texts` with the exact three texts | unit |
| T06 | Config has no secrets | Set `DJANGO_SECRET_KEY=s3cr3t-value` | Response body does not contain `s3cr3t-value`, `DATABASE_URL` or `REDIS_URL` values | security |
| T07 | Validation error | Test-only view with serializer `{email: EmailField}` posting `{"email":"x"}` | 400 `validation_error`, `details.fields.email` is a non-empty list | unit |
| T08 | DomainError | Test view raising `DomainError("thing_locked","Locked.",409,{"a":1})` | 409 with that code, message and details | unit |
| T09 | Unhandled exception | Test view raising `RuntimeError("boom")` | 500 `internal_error`, body has no `boom` and no `Traceback`; log line contains `boom` and the request id | security |
| T10 | Unknown API path | `GET /api/v1/does-not-exist` | 404 JSON envelope `not_found` | unit |
| T11 | Request id echo | Send `X-Request-ID: abcdef12` | Response header equals it; log line `request_id=abcdef12` | unit |
| T12 | Invalid request id replaced | Send `X-Request-ID: <script>` | Response header is a generated UUID | edge |
| T13 | Redaction | `redact({"password":"p","nested":{"Authorization":"Bearer x","ok":1},"ssn":"123"})` | password, Authorization, ssn masked; `ok` kept | unit |
| T14 | Missing secret key | Start settings without `DJANGO_SECRET_KEY` | `ImproperlyConfigured` raised with a message naming the variable | negative |
| T15 | Schema served | `GET /api/v1/schema?format=json` | 200, `openapi` starts with `3.`, `components.schemas.ErrorEnvelope` exists | unit |
| T16 | Throttled mapping | Test view raising `Throttled(wait=7)` | 429 `rate_limited`, `details.retry_after=7`, `Retry-After: 7` | unit |

## 8. Definition of Done
- [ ] All tests in Section 7 written and passing
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/plat-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report

Status: ✅ green (2026-12-02). Django 5.2.19, DRF 3.18.3, drf-spectacular 0.30.0, structlog 26.1.0, psycopg 3.3.9, redis-py 8.2.0, pytest-django 4.14.0.

### Files created/modified
- `apps/core/pyproject.toml`: runtime deps (django 5.2.*, djangorestframework, django-environ, psycopg[binary], redis, structlog, drf-spectacular, django-cors-headers); dev deps pytest-django, factory-boy, time-machine, respx, django-stubs[compatible-mypy], djangorestframework-stubs; pytest-django config; Core's own `[tool.mypy]` + `[tool.django-stubs]`.
- `apps/core/manage.py`: Django management entry point.
- `apps/core/config/settings.py`: single env-driven settings module.
- `apps/core/config/urls.py`: `/health/*`, `/api/v1/config`, `/api/v1/schema`, `/api/v1/schema/docs` (DEBUG only), `/api/` catch-all, handler404/500.
- `apps/core/config/wsgi.py`, `config/asgi.py`: WSGI/ASGI apps.
- `apps/core/crowdraise/platform/apps.py`: `PlatformConfig` (label `platform`).
- `.../platform/errors.py`: `DomainError`.
- `.../platform/exceptions.py`: mapping table, `api_exception_handler`, `envelope()`, JSON 404/500 helpers.
- `.../platform/middleware.py`: `RequestIdMiddleware` (request id, contextvars, access log), `ApiExceptionMiddleware`, `current_request_id()`.
- `.../platform/logging.py`: structlog + stdlib JSON config, `redact()`.
- `.../platform/views.py`: health views, `ConfigView` + serializers, `api_not_found`, `handler404`, `handler500`.
- `.../platform/urls.py`: `health_urlpatterns`, `api_urlpatterns`.
- `.../platform/openapi.py`: `add_error_envelope` postprocessing hook.
- `.../platform/tests/{conftest.py,urls.py,test_core_api.py}`: `json_logs` fixture, test-only views, 29 tests.
- `infra/.env.example`: DJANGO_SECRET_KEY, DJANGO_DEBUG, DJANGO_ALLOWED_HOSTS, CORS_ALLOWED_ORIGINS, LOG_LEVEL, PRODUCT_NAME, PROVIDER_MODE (DATABASE_URL and REDIS_URL already there from F01).
- `Makefile`: `test-core` and Core's mypy read `infra/.env` (`uv run --env-file`); an app with its own `[tool.mypy]` uses it.
- `pyproject.toml` (root): ruff `src` lists the app roots (first-party import sorting); tests may use S105/S106 (fake secrets).

### Public interface as built
- `GET /health/live` → 200 `{"status":"ok"}`, no DB access.
- `GET /health/ready` → 200/503 with `checks.postgres`, `checks.redis`; plain JSON, not the envelope.
- `GET /api/v1/config` → exactly the documented shape; `provider_modes` = `PROVIDER_MODE` for all nine names, `features` `{}`.
- `GET /api/v1/schema` (`?format=json` for JSON) → OpenAPI 3.0.3; `components.schemas.ErrorEnvelope`; every operation has `4XX` and `5XX` responses referencing it, with examples (validation_error, not_found, rate_limited, internal_error).
- Errors: `{"error":{"code","message","details","request_id"}}` per the mapping table. Messages: validation `"Invalid input."`, throttled `"Too many requests."`, 404 `"Not found."`, 500 `"An unexpected error occurred."`, others DRF's detail text.
- Settings attributes added: `PRODUCT_NAME`, `PROVIDER_MODE` (validated `fake`|`real`), `REDIS_URL`, `LOG_LEVEL`.

### Deviations from Sections 3–4 (with reasons)
1. **Redaction of short markers:** `password`, `token`, `secret`, `authorization`, `cookie`, `id_number`, `card` match as substrings. `ssn`, `ein`, `tin` match only as whole key segments (split on non-alphanumerics and camelCase: `ein`, `user_ein`, `taxTin`, `ssn_hash`). Pure substring matching would mask `setting`, `waiting`, `being`, `destination`, which breaks PLAT-F06/F20 audit before/after states of platform settings.
2. **Readiness checks run in parallel** (thread pool, `future.result(timeout=2)` each). Run one after the other, two 2 s timeouts would break the 2.5 s worst case. A hanging dependency gives 503 in about 2 s (tested).
3. **DEBUG-proof `/api/` errors:** besides the DRF handler and handler404/500 there is a last `re_path(r"^api/")` catch-all (Django's technical 404 page bypasses handler404 when DEBUG is on) and `ApiExceptionMiddleware.process_exception` (non-DRF views under `/api/`).
4. **No `django.contrib.auth`/`contenttypes` yet**; `DEFAULT_AUTHENTICATION_CLASSES = []`, `UNAUTHENTICATED_USER = None`, permissions `AllowAny`. AUTH-F04/PLAT-F04 add the custom User and the default `JWTAuthentication` + `IsActiveUser`. Because no `auth` migrations have run, `AUTH_USER_MODEL` can still be set cleanly in F04.
5. DRF exceptions not in the table keep their own status and default code (fallback, not used yet).
6. Django's `django.request`/`django.server` loggers are silenced (level CRITICAL); the access line comes from `RequestIdMiddleware` and unhandled errors are logged as `unhandled_exception` with the traceback in `exception`.
7. **Extra dev libraries:** `django-stubs[compatible-mypy]` and `djangorestframework-stubs`, so strict mypy can check Django/DRF code (without them every DRF subclass fails `disallow_subclassing_any`). Their plugin imports the settings, so Core's mypy run reads `infra/.env`.

### Tests and real results
- `make test-core` → `29 passed in 2.72s` (28 F02 tests + the F01 smoke test; T01–T16 all present by name; 12 extra: hung-dependency timing, unauthenticated, 405, malformed JSON, 415, no stack trace with DEBUG, request id inside the envelope, generated id when absent, redaction markers and non-matches, log redaction, empty secret key, Swagger hidden without DEBUG).
- Full suite `make test` → exit 0: Core `29 passed`, AI `1 passed`, realtime `1 passed`.
- `make lint` → exit 0 (ruff clean on all apps, mypy strict `Success: no issues found in 22 source files` for Core, 3 for each other app).
- Manual: `manage.py check` → `System check identified no issues`; `runserver` + curl: `/health/ready` 200 with echoed `X-Request-ID: manual-check-1`, `/api/v1/nope` JSON 404 envelope, schema `3.0.3`; stdout shows JSON access lines with `service`, `request_id`, `duration_ms`.

### Notes for the next engineer
- Raise `DomainError(code, message, status, details)` from services; never build error responses by hand.
- Log with `structlog.get_logger(__name__)`; `request_id`, `user_id`, `path`, `method` are bound automatically. AUTH should `structlog.contextvars.bind_contextvars(user_id=...)` after authentication.
- `redact()` copies; it never mutates the input.
- New `/api/v1/` routes must be added to `api_v1` in `config/urls.py` (before the catch-all, which stays last in `urlpatterns`).
- Tests that need log output use the `json_logs` fixture (`crowdraise/platform/tests/conftest.py`); `capfd`/`capsys` do not see the handler's stream. Move it to a top-level conftest when another app needs it.
- Core needs the env: run tests via `make test-core` or `uv run --env-file ../../infra/.env pytest`.

### Known limitations and follow-ups
- PLAT-F03 (CI) must provide the env (for example `cp infra/.env.example infra/.env`) for Core tests and Core mypy.
- `caplog` shows unredacted structlog event dicts (redaction runs in the formatter); this is test-only and does not reach stdout.
- `provider_modes` is a placeholder until PLAT-F09; `features` until PLAT-F20.
