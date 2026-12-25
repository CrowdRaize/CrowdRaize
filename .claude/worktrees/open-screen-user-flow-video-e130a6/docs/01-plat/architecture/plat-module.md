# PLAT module architecture (living document)

The Implementer updates this file after every feature: change the feature's node from `⬜ planned` to `✅ built`, add components, edges and data that really exist, and correct anything that differs from the plan. PLAT-F17 and PLAT-F18 are built by the frontend engineer (A-31) and are shown for context only.

## Component diagram

```mermaid
flowchart TB
  subgraph Infra["Infrastructure (PLAT-F01, F03)"]
    F01[F01 monorepo, uv projects, Makefile, compose ✅ built]
    PG[(Postgres 17.6 :5432)]
    RD[(Redis 8.2 :6379)]
    CH[(Chroma 0.6.3 :8001)]
    S3[(S3 / MinIO fork pgsty :9000<br/>bucket crowdraise-dev via minio-init)]
    AV[ClamAV 1.4 debian :3310]
    MP[Mailpit :1025 / :8025]
    CI[F03 GitHub Actions ci.yml ✅ built<br/>lint · test-core · test-ai · test-rt · security · docker]
    IMG[F03 images core / ai / realtime ✅ built<br/>python:3.12-slim, uid 10001, HEALTHCHECK]
    APPP[F03 Compose profile app ✅ built<br/>core :8000 · ai internal · realtime :8002]
  end
  F01 --> PG & RD & CH & S3 & AV & MP
  CI --> IMG
  APPP --> IMG
  APPP --> PG & RD
  subgraph Core["Core API (Django 5.2 + DRF)"]
    F02[F02 config, health, errors, logging, OpenAPI ✅ built<br/>crowdraise.platform: RequestIdMiddleware, ApiExceptionMiddleware,<br/>api_exception_handler, DomainError, redact, /health/*, /api/v1/config, /api/v1/schema]
    F04[F04 BaseModel, User, pagination, money, version ✅ built<br/>platform.models BaseModel/VersionedModel/VersionConflict,<br/>accounts.User + UserManager, platform.pagination.CursorPagination,<br/>platform.money]
    F05[F05 Idempotency-Key ✅ built<br/>platform.idempotency @idempotent, IdempotencyRecord (Postgres),<br/>purge_idempotency command]
    F06[F06 hash-chained audit log ✅ built<br/>crowdraise.audit: record, verify, assert_no_pii, AuditLog + append-only triggers,<br/>/api/v1/admin/audit verify, export, list]
    F07[F07 outbox, events, Celery, beat ✅ built<br/>crowdraise.events: emit, subscribe, dispatch, testing.drain,<br/>OutboxEvent + HandlerRun, config/celery.py beat schedule<br/>Compose worker + beat]
    F08[F08 background jobs ✅ built<br/>crowdraise.jobs: register, start, progress, Retryable<br/>Job model, GET and retry endpoints, stuck-job sweeper]
    F09[F09 provider registry + breakers ✅ built<br/>platform.providers: register, get, modes, GuardedProvider<br/>pybreaker per provider, provider.call log, config provider_modes]
    F10[F10 throttles + AI quota ✅ built<br/>platform.throttling, platform.ai_quota<br/>Redis db 3, fail open]
    F11[F11 AES-GCM encryption ✅ built<br/>platform.crypto, EncryptedTextField/JSONField<br/>rotate_encryption command]
    F12[F12 ✅ files + malware scan]
    F16[F16 ✅ notifications]
    F19[F19 ✅ seed + createadmin]
    F20[F20 ✅ platform settings + launch gate]
    F21[F21 ✅ AI budget + degradation]
    AIC[F13 ✅ AIClient + provider llm<br/>F14 ✅ ai.* API]
    RTP[F15 ✅ rt.publish + authorizers]
  end
  subgraph AI["AI service (FastAPI)"]
    F13[F13 ✅ skeleton + service JWT<br/>app factory, require_service_jwt, /v1/whoami]
    F14[F14 ✅ LLM gateway, structured output, SSE]
  end
  subgraph RT["Real-time gateway (FastAPI WS)"]
    F15[F15 ✅ WS auth, channel authorize, fan-out]
  end
  WEB[F17/F18 web shell + notifications UI<br/>frontend engineer]
  F02 --> F04 --> F05
  F05 -->|claim / complete rows| PG
  F02 -->|/health/ready SELECT 1| PG
  F02 -->|/health/ready PING| RD
  F04 --> F06 --> F07 --> F08
  F06 -->|advisory lock, append-only triggers| PG
  F07 -->|outbox rows, SKIP LOCKED| PG
  F07 -->|broker db 1, results db 2| RD
  F02 --> F09
  F02 --> F10
  F04 --> F11
  F07 --> F12
  F09 --> F12
  F10 --> F12
  F12 --> S3
  F12 --> AV
  F09 --> AIC --> F13 --> F14
  F10 --> AIC
  F07 --> RTP --> RD
  F15 --> RD
  F15 -->|/internal/rt/authorize| RTP
  F07 --> F16
  F16 --> RTP
  F16 --> MP
  F06 --> F20
  F20 --> F21
  AIC --> F21
  F06 --> F19
  Core --> PG
  F07 --> RD
  WEB -.REST + WS.-> F02
  WEB -.-> F15
```

## Data model (as built)

```mermaid
erDiagram
  USER ||--o{ DOCUMENT : owns
  USER ||--o{ NOTIFICATION : receives
  USER ||--o{ NOTIFICATION_DELIVERY : "is sent"
  USER ||--o{ NOTIFICATION_PREFERENCE : sets
  USER ||--o{ JOB : starts
  USER ||--o{ IDEMPOTENCY_RECORD : sends
  USER ||--o{ AUDIT_LOG : "acts in (by id)"
  USER ||--o{ PLATFORM_SETTING : "last updated"
  OUTBOX_EVENT ||--o{ HANDLER_RUN : "processed by"
  AI_BUDGET_PERIOD ||--o{ AI_COST_ENTRY : accrues
  USER {
    uuid id PK
    citext email UK "lower-cased on save"
    string full_name
    string role "CHECK founder|investor|engineer|admin"
    string status "CHECK 7 states, default pending_email"
    timestamptz email_verified_at
    int token_version "default 0"
    char2 country "CHECK ^[A-Z]{2}$"
    timestamptz deleted_at
    bool is_staff
    bool is_superuser
    string password
    timestamptz last_login
    timestamptz created_at
    timestamptz updated_at
  }
  IDEMPOTENCY_RECORD {
    uuid id PK
    uuid user_id FK "null (anonymous: scope ip:addr)"
    string scope "user:uuid or ip:addr; UNIQUE with key"
    string key
    string request_hash "sha256 hex"
    string state "in_progress|completed"
    smallint response_status
    jsonb response_body
    jsonb response_headers "Content-Type, Location"
    timestamptz expires_at "now + 24h, indexed"
  }
  AUDIT_LOG {
    bigint seq PK "gapless, from 1"
    timestamptz ts
    uuid actor_id "null = system or service"
    string actor_role
    string action
    string target_type
    string target_id
    jsonb data "redacted, PII-free"
    string prev_hash "64 zeros for seq 1"
    string hash "unique, HMAC-SHA256"
  }
  OUTBOX_EVENT {
    uuid id PK
    string type "noun.past_verb"
    jsonb payload "ids only, PII-guarded"
    string dedupe_key UK
    string status "pending|dispatched|failed"
    int attempts
    timestamptz available_at "indexed"
    string request_id
  }
  HANDLER_RUN {
    uuid id PK
    uuid event_id FK
    string handler "UNIQUE with event"
    string status "succeeded|failed"
    int attempts
  }
  DOCUMENT {
    uuid id PK
    string kind
    string scan_status
  }
  PLATFORM_SETTING {
    string key UK
    jsonb value
  }
  AI_BUDGET_PERIOD {
    string month UK
    bigint spent_minor
    string level
  }
```

## Public interface summary (update as built)

| Feature | Exposes |
|---|---|
| F01 ✅ | Make targets `up down logs ps test test-core test-ai test-rt lint fmt check-env`; `infra/docker-compose.yml` (6 services + `minio-init`); `infra/.env.example`; uv projects `apps/core` (pkg `crowdraise`), `apps/ai` (pkg `app`), `apps/realtime` (pkg `app`); shared ruff/mypy config in root `pyproject.toml` |
| F03 ✅ | `.github/workflows/ci.yml` (6 jobs); `apps/{core,ai,realtime}/Dockerfile`; `make up-app`, `make security`; `infra/scripts/audit_fixable.py`; placeholder `app.main:app` with `GET /health/live` in AI and gateway |
| F02 ✅ | `/health/live`, `/health/ready`, `GET /api/v1/config`, `GET /api/v1/schema` (+ `/schema/docs` when DEBUG); `crowdraise.platform.errors.DomainError(code, message, status=400, details=None)`; `crowdraise.platform.exceptions.api_exception_handler`, `envelope(code, message, details)`; `crowdraise.platform.middleware.current_request_id()`; `crowdraise.platform.logging.redact(obj)`; `crowdraise.platform.openapi.add_error_envelope` (ErrorEnvelope component, 4XX/5XX on every operation) |
| F04 ✅ | `crowdraise.platform.models.BaseModel`, `VersionedModel.save_with_version(expected_version, update_fields=None)`, `VersionConflict(current_version)`; `crowdraise.accounts.models.User`, `UserManager.create_user/create_superuser`, `Role`, `UserStatus`, `accounts.fields.CIEmailField`; `crowdraise.platform.pagination.CursorPagination` (DRF default); `crowdraise.platform.money.validate_currency/minor_units/to_minor/from_minor/format/percent_of/check_constraints`, `CURRENCY_MINOR_UNITS`; test-only app `crowdraise.platform.tests.testapp` (`settings.TEST_MODELS`) |
| F05 ✅ | `crowdraise.platform.idempotency.idempotent(required=True)` (header `Idempotency-Key`, adds the OpenAPI header parameter), `canonical_json`, `request_hash`; `crowdraise.platform.models.IdempotencyRecord`; `manage.py purge_idempotency`; error codes `idempotency_key_required` 400, `idempotency_key_mismatch` 422, `idempotency_in_progress` 409 (+`Retry-After: 1`); replay header `Idempotent-Replayed: true` |
| F06 ✅ | `crowdraise.audit.services.record(*, actor, action, target_type, target_id, data=None, before=None, after=None, reason=None)`, `verify(from_seq=1, to_seq=None) -> VerifyResult`, `register_role_resolver`, `crowdraise.audit.pii.assert_no_pii`, `crowdraise.audit.tasks.verify_chain_daily` / `on_chain_invalid`, `crowdraise.platform.canonical.canonical_json`; `GET /api/v1/admin/audit`, `/audit/verify`, `/audit/export` (temporary `IsStaffForNow`); env `AUDIT_HMAC_KEY` (base64, ≥32 bytes, required) |
| F07 ✅ | `crowdraise.events.emit(type, payload, dedupe_key=None)`, `@events.subscribe(type)` (handlers in `<app>/events.py`, auto-discovered), `events.testing.drain()`, `crowdraise.events.services.dispatch/dispatch_pending`, `config.celery.app` (`celery_app`), tasks `events.dispatch_event`, `events.dispatch_pending` (30 s), `platform.purge_idempotency` (02:30 UTC), `audit.verify_chain_daily` (03:00 UTC); `request_id_context(id)` in platform.middleware; `make worker`, `make beat`; Compose `worker` and `beat` (profile app); optional env `CELERY_DEFAULT_QUEUE` |
| F08 ✅ | `jobs.register(kind)`, `jobs.start(kind, owner=, target=, params=)`, `jobs.progress(job, pct)`, `jobs.Retryable`, `jobs.register_reader`, `GET /api/v1/jobs/{id}`, `POST /api/v1/jobs/{id}/retry`, tasks `jobs.run_job`, `jobs.sweep_stuck` (5 min), events `job.succeeded`/`job.failed`, env `JOB_TIMEOUT_SECONDS` |
| F09 ✅ | `crowdraise.platform.providers`: `register(name, interface=, real=, fake=, timeout_s=)`, `get`, `modes`, `context`, `http_client`, `ProviderError`, `ProviderUnavailable` (503 `provider_unavailable`), `ProviderNotConfigured` (503 `provider_not_configured`); `providers.testing.override/registered/reset`; env `PROVIDER_<NAME>`; `GET /config` `provider_modes` from the registry |
| F10 ✅ | `crowdraise.platform.throttling`: `AuthIPThrottle`, `AIUserThrottle`, `UploadUserThrottle`, `PaymentUserThrottle`, `GlobalUserThrottle` (default), `client_ip`; `crowdraise.platform.ai_quota`: `check`, `charge`, `usage`, `register_limit_resolver`, `AIQuotaExceeded` (429 `ai_quota_exceeded`); env `THROTTLE_*`, `TRUSTED_PROXY_COUNT`, `AI_DAILY_TOKEN_QUOTA`; Django cache `default` = Redis db 3 |
| F11 ✅ | `crowdraise.platform.crypto`: `encrypt`, `decrypt`, `encrypt_str`, `decrypt_str`, `rotate`, `is_encrypted`, `load_keyring`, `DecryptionError`; `crowdraise.platform.fields`: `EncryptedTextField`, `EncryptedJSONField`; `manage.py rotate_encryption`; required env `ENCRYPTION_KEYS`, `ENCRYPTION_ACTIVE_KID` |
| F12 ✅ | `/api/v1/files/*`, `storage.*`, `storage.register_access_rule`, provider `malware_scan` |
| F13 ✅ | Service JWT (`service_jwt.mint/verify`, copied into Core and AI), env `SERVICE_JWT_KEYS`, `SERVICE_JWT_ACTIVE_KID`, `AI_SERVICE_URL`, `AI_DEFAULT_TOKEN_BUDGET`, `PROVIDER_LLM`; `ServiceJWTAuthentication`, `IsService`, provider `llm` (`AIClient`), AI `/v1/whoami` |
| F14 ✅ | AI `/v1/llm/complete|structured|stream`, task registry, Core `ai.complete/structured/stream`, `ai.label_fields`, hooks |
| F15 ✅ | `WS /ws/{channel}`, `rt.publish`, `rt.register_authorizer`, `/internal/rt/authorize` |
| F16 ✅ | `notify(...)`, catalogue, `/api/v1/notifications/*`, providers `email`, `push`, `notifications.register_push_targets` |
| F19 ✅ | `seed.register`, `manage.py seed`, `manage.py createadmin` |
| F20 ✅ | `platform_settings.get/get_many/public/set/set_many`, `setsetting` command |
| F21 ✅ | `ai_budget.policy/status/add_cost`, `AiPaused` |
| DELTA-01 ✅ | `GET /config` adds `payment_provider`, `support_email`, lower-case `features` plus `ai_budget_level`, `ai_paused_until`, `social_providers`; `platform.public_config.register_public_feature(name, fn)`; CORS credentials, request and expose headers, preflight max-age; `make s3-cors` / `manage.py s3cors` (`files.s3_cors`); `Notification.payload` in list and WS; `category`, `category_title` on preference rows and `EventSpec.category`; `notification.read` and `notification.read_all` pushes |
