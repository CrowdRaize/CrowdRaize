# PLAT: Platform foundation

The shared base that every other CrowdRaise module builds on: the Django Core API skeleton, the AI service, the real-time gateway, and the cross-cutting services (audit log, event outbox, background jobs, files, notifications, provider registry, rate limits, encryption, platform settings, AI budget).

> **Where the code lives.** PLAT is not one folder. It is spread across `apps/core/crowdraise/{platform,audit,events,jobs,files,notifications}/`, `apps/ai/app/`, `apps/realtime/app/`, `packages/schemas/`, `infra/` and the root `Makefile`. This README sits in `docs/01-plat/` next to the prompts, `progress.md` and `architecture/plat-module.md` (the living architecture notes it was written from).

> **How this README was written.** From the code on disk plus `progress.md` and `architecture/plat-module.md`. Statements about test counts come from `progress.md` and were **not re-run** for this document. Anything I could not confirm in code is marked *(unverified)*.

## Table of contents

1. [Overview](#1-overview)
2. [Project status: what works today](#2-project-status-what-works-today)
3. [System architecture](#3-system-architecture)
4. [Request lifecycles](#4-request-lifecycles)
5. [Concept guide](#5-concept-guide)
6. [Running and testing](#6-running-and-testing)
7. [Known gaps and things to check](#7-known-gaps-and-things-to-check)

---

## 1. Overview

CrowdRaise is an AI-assisted startup investment and contract platform (US market, USD only). PLAT contains **no product features**. It provides the machinery so product modules (AUTH, ONBD, PITCH, NEGO, ...) can stay small and consistent:

| Need | PLAT answer | Where |
|---|---|---|
| One error shape, request ids, structured logs | `DomainError`, error envelope, `RequestIdMiddleware`, `redact` | `platform/` |
| Safe retries of POSTs | `@idempotent` + `Idempotency-Key` | `platform/idempotency.py` |
| Tamper-evident history of who did what | Hash-chained audit log | `audit/` |
| "Do this after the transaction commits" | Transactional outbox + Celery | `events/` |
| Long work with progress | Job framework | `jobs/` |
| Uploads with a virus scan | Presigned S3 upload, ClamAV scan | `files/` |
| Email, in-app and push messages | `notify()` + catalogue | `notifications/` |
| Anything that talks to a third party | Provider registry with fake/real switch and circuit breakers | `platform/providers/` |
| LLM calls with schema-checked output | AI client in Core, LLM gateway in the AI service | `platform/ai*.py`, `apps/ai/` |
| Live updates to browsers | `rt.publish` plus the WebSocket gateway | `platform/rt.py`, `apps/realtime/` |
| Operating switches and the AI cost ceiling | Platform settings, AI budget | `platform/settings_*.py`, `platform/ai_budget.py` |

The web app (`apps/web`) is built separately by the frontend engineer. PLAT-F17 and PLAT-F18 (web shell, notifications UI) are theirs and are not documented here.

## 2. Project status: what works today

Source: `docs/01-plat/progress.md` (all rows marked done by the implementer) and the code present on disk.

| ID | Feature | Status | Notes |
|---|---|---|---|
| F01 | Monorepo scaffold and dev stack | Built | `uv` projects for core/ai/realtime, root `Makefile`, `infra/docker-compose.yml` |
| F02 | Core API skeleton, config, health, errors, logging | Built | `/health/live`, `/health/ready`, `GET /api/v1/config`, `GET /api/v1/schema` |
| F03 | CI pipeline and Docker images | Built | `.github/workflows/ci.yml`; Dockerfiles for each app. CI run results not checked here *(unverified)* |
| F04 | Base models, User fields, pagination, money | Built | `BaseModel`, `VersionedModel`, cursor pagination, integer minor units |
| F05 | Idempotency-Key handling | Built | Postgres-backed, 24 h records |
| F06 | Hash-chained audit log | Built | HMAC-SHA256 chain, append-only DB triggers, verify and export endpoints |
| F07 | Outbox, domain events and Celery | Built | At-least-once handlers with backoff |
| F08 | Background job framework | Built | `jobs.register/start/progress`, stuck-job sweeper |
| F09 | Provider registry and circuit breakers | Built | `PROVIDER_<NAME>` env switch |
| F10 | Rate limiting and AI quotas | Built | Redis db 3, fails open |
| F11 | Encryption helper and encrypted fields | Built | AES-GCM keyring, `rotate_encryption` command |
| F12 | File storage and malware scanning | Built | S3/MinIO, ClamAV, per-kind policy and access rules |
| F13 | AI service skeleton, service-to-service auth | Built | Service JWTs between Core, AI and the gateway |
| F14 | LLM gateway and structured outputs | Built | `/v1/llm/{complete,structured,stream}`. Live-model tests exist but were **not run** (no API key) per `progress.md` |
| F15 | Real-time gateway skeleton | Built | `WS /ws/{channel}`, fan-out from Redis |
| F16 | Notification framework | Built | 82 event types, email and push providers (fake by default) |
| F17, F18 | Web shell, notifications UI | Frontend engineer | Not tracked here |
| F19 | Seed data framework | Built | `manage.py seed`, `manage.py createadmin` |
| F20 | Platform settings and operating switches | Built | 19 keys, audited writes |
| F21 | AI budget metering and degradation | Built | Levels at 70, 85, 95, 100 percent |
| DELTA-01 | Frontend contract additions | Built (D1 to D5) | `progress.md` says D6 waits for AUTH-F07, which has since been built; whether D6 was closed out is *(unverified)* |
| Module | Pipeline tests P01 to P20 | Passing per `progress.md` | Reported suite then: Core 491, AI 64, RT 29 |

## 3. System architecture

### 3.1 High-level architecture

```mermaid
flowchart TB
  subgraph Clients["Callers"]
    WEB["Web app<br/>(frontend engineer)"]
    OPS["Operators<br/>make / manage.py"]
    PROVIDERS["Third parties<br/>LLM, email, identity,<br/>accreditation, e-sign"]
  end

  subgraph Core["Core API: Django 5.2 + DRF + Celery"]
    direction TB
    MW["Middleware<br/>RequestId, ApiException"]
    AUTHN["JWTAuthentication + IsActiveUser<br/>(from AUTH)"]
    THR["Throttles<br/>AuthIP, AIUser, Upload, Payment, Global"]
    IDEM["@idempotent"]
    subgraph Svc["Cross-cutting services"]
      AUD["audit.record<br/>hash chain"]
      EVT["events.emit / subscribe<br/>outbox"]
      JOBS["jobs.start / progress"]
      FILES["files<br/>presign, scan, access rules"]
      NOTIF["notify()<br/>catalogue + channels"]
      PROV["providers registry<br/>fake | real + breaker"]
      CRY["crypto + Encrypted fields"]
      SET["platform_settings<br/>+ ai_budget"]
      AICL["ai.complete / structured / stream / graph"]
      RT["rt.publish + authorizers"]
    end
    WORKER["Celery worker + beat"]
  end

  subgraph AI["AI service: FastAPI"]
    SJWT["require_service_jwt"]
    GW["LLM gateway<br/>prompting, registry, runner"]
    GRAPHS["LangGraph agents<br/>(deal agent)"]
  end

  subgraph RTG["Real-time gateway: FastAPI WebSocket"]
    WS["WS /ws/channel<br/>auth, heartbeat, fan-out"]
  end

  PG[("Postgres 17")]
  RD[("Redis 8<br/>db1 broker, db2 results, db3 cache")]
  S3[("S3 / MinIO")]
  AV["ClamAV"]
  MAIL["Mailpit (dev)"]
  CH[("Chroma<br/>(reserved for ADVS)")]

  WEB -->|REST| MW --> AUTHN --> THR --> IDEM
  WEB <-->|WebSocket + bearer token| WS
  OPS --> Core
  IDEM --> Svc
  Svc --> PG
  EVT -->|after commit| WORKER
  WORKER --> Svc
  AICL -->|HTTPS + service JWT| SJWT --> GW
  SJWT --> GRAPHS
  GW --> PROVIDERS
  PROV --> PROVIDERS
  RT -->|PUBLISH rt:channel| RD
  RD -->|SUBSCRIBE| WS
  WS -->|POST /internal/rt/authorize| Core
  FILES --> S3
  FILES --> AV
  NOTIF --> MAIL
  WORKER --> RD
  Core --> RD
```

Three deployable processes plus a worker pair, matching `infra/docker-compose.yml` (profile `app`): `core` (:8000), `worker`, `beat`, `ai` (internal only), `realtime` (:8002). Infrastructure services (always on): `postgres`, `redis`, `chroma`, `clamav`, `minio` (+ `minio-init`), `mailpit`.

### 3.2 Cross-cutting services, and how they depend on each other

```mermaid
flowchart LR
  F02["F02 errors, request id, logging"] --> F04["F04 BaseModel, User, money"]
  F04 --> F05["F05 idempotency"]
  F04 --> F06["F06 audit chain"]
  F06 --> F07["F07 outbox + Celery"]
  F07 --> F08["F08 jobs"]
  F02 --> F09["F09 providers + breakers"]
  F02 --> F10["F10 throttles + AI quota"]
  F04 --> F11["F11 encryption"]
  F09 --> F12["F12 files + malware scan"]
  F09 --> F13["F13 AI client + service JWT"] --> F14["F14 LLM gateway"]
  F07 --> F15["F15 rt.publish + WS gateway"]
  F07 --> F16["F16 notifications"]
  F06 --> F20["F20 platform settings"] --> F21["F21 AI budget"]
  F14 --> F21
  F20 --> F19["F19 seed + createadmin"]
```

### 3.3 Data model (tables PLAT owns)

```mermaid
erDiagram
  USER ||--o{ DOCUMENT : owns
  USER ||--o{ NOTIFICATION : receives
  USER ||--o{ NOTIFICATION_DELIVERY : "is sent"
  USER ||--o{ NOTIFICATION_PREFERENCE : sets
  USER ||--o{ JOB : starts
  OUTBOX_EVENT ||--o{ HANDLER_RUN : "processed by"
  AI_BUDGET_PERIOD ||--o{ AI_COST_ENTRY : accrues
  AUDIT_LOG {
    bigint seq PK "gapless from 1"
    timestamptz ts
    uuid actor_id "null = system or service"
    string actor_role
    string action
    string target_type
    string target_id
    jsonb data "redacted, PII-free"
    string prev_hash
    string hash "HMAC-SHA256"
  }
  OUTBOX_EVENT {
    uuid id PK
    string type "noun.past_verb"
    jsonb payload "ids only"
    string dedupe_key UK
    string status "pending, dispatched, failed"
    int attempts
    timestamptz available_at
  }
  HANDLER_RUN {
    uuid id PK
    uuid event_id FK
    string handler "unique with event"
    string status
    int attempts
  }
  IDEMPOTENCY_RECORD {
    string scope "user:uuid or ip:addr"
    string key
    string request_hash
    string state "in_progress, completed"
    int response_status
    jsonb response_body
    timestamptz expires_at
  }
  DOCUMENT {
    uuid id PK
    string kind
    string upload_status
    string scan_status "pending, clean, infected, error"
    string s3_key
    string sha256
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

`User` itself is defined in `accounts` (fields only, PLAT-F04) and its behaviour belongs to [AUTH](../02-auth/README.md).

### 3.4 Where things are

| Concern | Path |
|---|---|
| Errors, middleware, logging, pagination, money, idempotency, crypto, throttles, providers, settings, AI budget, `rt` | `apps/core/crowdraise/platform/` |
| Audit log | `apps/core/crowdraise/audit/` |
| Outbox and domain events | `apps/core/crowdraise/events/` |
| Job framework | `apps/core/crowdraise/jobs/` |
| Files | `apps/core/crowdraise/files/` |
| Notifications and email templates | `apps/core/crowdraise/notifications/` |
| Celery app and beat schedule | `apps/core/config/celery.py` |
| Settings from env | `apps/core/config/settings.py` |
| AI service | `apps/ai/app/` (`gateway/`, `graphs/`, `providers/`, `service_jwt.py`) |
| WebSocket gateway | `apps/realtime/app/` (`ws.py`, `user_token.py`, `core_client.py`, `close_codes.py`) |
| Shared JSON Schemas (AI outputs, pitch steps, document templates) | `packages/schemas/` |
| Compose stack, env example | `infra/` |

## 4. Request lifecycles

### 4.1 Any authenticated REST request

```mermaid
sequenceDiagram
  autonumber
  participant C as Client
  participant MW as Middleware
  participant A as JWTAuthentication
  participant P as Permissions (IsActiveUser gate)
  participant T as Throttle
  participant V as View
  participant DB as Postgres

  C->>MW: HTTP request (Bearer token)
  MW->>MW: assign request id, bind log context
  MW->>A: authenticate
  A->>DB: load user, compare token version
  A-->>MW: user or 401 token_expired / unauthenticated
  MW->>P: IsActiveUser
  P-->>MW: allowed, or 403 account_not_active with next_step
  MW->>T: GlobalUserThrottle (600/min default)
  T-->>MW: ok or 429
  MW->>V: handler
  V->>DB: work + audit.record + events.emit (same transaction)
  V-->>C: JSON, or error envelope {error: {code, message, details}}
```

Every failure leaves through `api_exception_handler` as one envelope shape, with the request id included.

### 4.2 Idempotent POST

```mermaid
sequenceDiagram
  autonumber
  participant C as Client
  participant D as @idempotent
  participant DB as IdempotencyRecord
  participant V as View body

  C->>D: POST + Idempotency-Key K
  D->>DB: claim (scope, K) with request hash
  alt first time
    D->>V: run view
    V-->>D: response
    D->>DB: store status, body, headers (expires in 24 h)
    D-->>C: response
  else same key, same body, finished
    D-->>C: stored response + Idempotent-Replayed: true
  else same key, different body
    D-->>C: 422 idempotency_key_mismatch
  else same key still running
    D-->>C: 409 idempotency_in_progress (Retry-After: 1)
  end
```

### 4.3 Outbox event: write, dispatch, retry

```mermaid
sequenceDiagram
  autonumber
  participant S as Service code
  participant DB as Postgres
  participant CW as Celery worker
  participant H as @subscribe handlers

  S->>DB: BEGIN
  S->>DB: business change
  S->>DB: audit.record (advisory lock, next seq, HMAC chain)
  S->>DB: events.emit -> INSERT outbox row (dedupe_key unique)
  S->>DB: COMMIT
  DB-->>S: on_commit
  S->>CW: dispatch_event(event_id)
  CW->>DB: SELECT ... FOR UPDATE SKIP LOCKED
  loop each handler not yet succeeded
    CW->>H: handler(event)
    H-->>CW: ok -> HandlerRun succeeded
    H--xCW: error -> HandlerRun failed, attempts++
  end
  alt any handler needs retry
    CW->>CW: re-queue with backoff 10s, 30s, 90s ... up to 1h
  else all done
    CW->>DB: event status dispatched (or failed after max attempts)
  end
  Note over CW,DB: beat runs events.dispatch_pending every 30 s as a safety net for lost kicks
```

`emit` refuses to run outside a transaction, and rejects payloads that look like personal data (`assert_no_pii`). Handlers must be idempotent because delivery is at-least-once.

### 4.4 File upload and malware scan

```mermaid
sequenceDiagram
  autonumber
  participant C as Client
  participant API as files API
  participant S3 as S3 / MinIO
  participant CW as Celery
  participant AV as ClamAV
  participant EV as Outbox

  C->>API: POST /files (kind, filename, size)
  API->>API: kind policy: max size, allowed types
  API-->>C: Document (pending) + presigned POST
  C->>S3: upload bytes directly
  C->>API: POST /files/{id}/complete
  API->>S3: HEAD size, read head bytes (sniff real type), SHA-256
  alt too big or wrong type
    API->>S3: delete object
    API-->>C: DomainError (file too large / type not allowed)
  else ok
    API->>API: upload_status=uploaded, scan_status=pending
    API->>CW: scan_document after commit
  end
  CW->>AV: stream object
  alt infected
    CW->>S3: delete
    CW->>EV: document.infected
  else clean
    CW->>EV: document.clean
  else scanner down
    CW->>CW: retry with countdowns, then scan_status=error + document.scan_failed
  end
  C->>API: GET download URL
  API->>API: scan_status must be clean (else 409 file_not_ready) + kind access rule
  API-->>C: short-lived presigned GET
```

Other modules attach rules with `storage.register_access_rule(kind, fn)` (ONBD does this for KYC images, PITCH for generated documents) and read bytes through `storage.read_bytes`, which refuses anything not clean.

### 4.5 AI call through Core and the AI service

```mermaid
sequenceDiagram
  autonumber
  participant M as Module code
  participant Q as ai_quota + budget hooks
  participant AC as AIClient (provider "llm")
  participant SVC as AI service
  participant LLM as Model provider

  M->>Q: check daily token quota, pre-call hook (budget level)
  Q-->>M: ok, or 429 ai_quota_exceeded / 503 ai_paused
  M->>AC: POST /v1/llm/structured (service JWT, task, schema_id, data_blocks)
  AC->>SVC: HTTPS + Authorization: service JWT (issuer core)
  SVC->>SVC: verify JWT, resolve task, build prompt (untrusted text in separate data blocks)
  SVC->>LLM: call model (model may be overridden by budget level)
  LLM-->>SVC: text
  SVC->>SVC: validate against JSON Schema, one retry on invalid
  SVC-->>AC: output + usage + model + prompt version
  AC-->>M: AIResult
  M->>Q: charge tokens, run post-call hooks (cost into AI budget)
```

`ai.graph(path, task, ...)` is the same bookkeeping for non-`/v1/llm/*` endpoints (NEGO uses it for `/v1/deals/agent`). When the AI service fails, Core raises `ai_unavailable` and callers decide how to degrade.

### 4.6 Real-time delivery and revocation

```mermaid
sequenceDiagram
  autonumber
  participant B as Browser
  participant G as Realtime gateway
  participant CO as Core
  participant R as Redis

  B->>G: WS /ws/{channel}, subprotocols ["bearer", accessToken]
  G->>G: verify HS256 access token, check Origin
  G->>CO: POST /internal/rt/authorize {user_id, channel, tv} (service JWT)
  CO->>CO: channel prefix authorizer, user active, tv matches token_version
  CO-->>G: allowed true/false (+ reason token_revoked)
  alt allowed
    G->>R: SUBSCRIBE rt:channel
    Note over G,B: tasks per socket: subscriber, sender, receiver,<br/>heartbeat (4408), expiry at token exp, revocation watcher
  else denied
    G-->>B: close 4401 or 4403
  end
  CO->>R: PUBLISH rt:channel {type, data} (rt.publish)
  R-->>G: message
  G-->>B: {type, data}
  CO->>R: PUBLISH rt:user:ID session.revoked
  G-->>B: deliver, then close 4401 on all of that user's sockets
```

Channel prefixes with built-in authorizers: `user:` and `dashboard:` (same user only). Other modules register theirs with `rt.register_authorizer(prefix, fn)`, for example NEGO registers `room:`.

### 4.7 AI budget levels

```mermaid
stateDiagram-v2
  [*] --> normal
  normal --> alert: spend reaches 70 percent
  alert --> degrade_1: 85 percent
  degrade_1 --> degrade_2: 95 percent
  degrade_2 --> essential_only: 100 percent
  essential_only --> normal: next month starts
  note right of degrade_2
    standard chat-tier tasks switch to the small model,
    document regeneration pauses
  end note
```

*(Exact per-level task-class rules are in `platform/ai_budget.py`; the diagram shows only the thresholds, which are confirmed in code.)*

## 5. Concept guide

**Error envelope.** Every API error is `{"error": {"code", "message", "details"}}`. Raise `DomainError(code, message, status, details)`; never build ad hoc responses. Codes are stable strings the frontend switches on.

**Money.** Always integer minor units plus a currency (`platform/money.py`). The market is US/USD; other currencies are rejected by modules that care.

**Audit versus events versus logs.**
- `audit.record(...)` is the legal-grade record: append-only, hash-chained, PII-free, written *inside* the transaction of the change it describes.
- `events.emit(...)` is "something happened, react to it": also written in the transaction, delivered after commit.
- Logs are for operators and are redacted.
Most state-changing code in AUTH, ONBD, PITCH and NEGO does both audit and emit.

**Audit chain.** Each row's `hash = HMAC-SHA256(AUDIT_HMAC_KEY, prev_hash + canonical_json(entry))`. A Postgres advisory lock serialises appends so `seq` has no gaps. DB triggers block update and delete. `verify()` walks the chain; a daily Celery task checks it.

**Providers.** Third-party integrations are registered by name with an interface, a real implementation (may be `None`) and a fake. The env var `PROVIDER_<NAME>` picks the mode. Calls go through `GuardedProvider` (timeout, breaker, `provider.call` log). Today several real implementations are still `None` and only fakes exist; see section 7.

**Data blocks.** Untrusted text (a CV, a chat transcript) is sent to the model as named `data_blocks`, separate from instructions.

**Labelling AI output.** Anything stored from the AI carries `ai_generated`, `ai_model`, `ai_prompt_version` (`ai.label_fields(result)`).

**Platform settings.** Runtime switches with typed validation, readable through `platform_settings.get`, public ones exposed at `GET /api/v1/config`. Keys confirmed in `settings_registry.py` include `HELD_PAYMENTS_ENABLED`, `LEGAL_DRAFTING_MODE`, `CHARGING_ENABLED`, `AI_MONTHLY_BUDGET`, `UPGRADE_TIER_ENABLED`, `platform_fee_investor_pct`, `platform_fee_founder_pct`, `kyc_confidence_threshold`, `KYC_AI_ZERO_RETENTION_AGREEMENT`, `KYC_IMAGE_RETENTION_DAYS_AFTER_CLOSURE`, `accreditation_valid_days`, `payout_change_hold_hours`, `dual_approval_amount_minor`, dispute windows. Writes are audited.

**Beat schedule** (all in `config/celery.py`, run exactly one `beat`):

| Task | When |
|---|---|
| `events.dispatch_pending` | every 30 s |
| `jobs.sweep_stuck` | every 5 min |
| `platform.purge_idempotency` | 02:30 UTC |
| `audit.verify_chain_daily` | 03:00 UTC |
| `crowdauth.purge_refresh_tokens` | 04:00 UTC (AUTH) |
| ONBD, PITCH, NEGO tasks | see their READMEs |

## 6. Running and testing

```sh
cp infra/.env.example infra/.env
make up        # Postgres, Redis, Chroma, ClamAV, MinIO, Mailpit
make up-app    # also core, worker, beat, ai, realtime
make test      # test-core, test-ai, test-rt
make lint      # ruff, mypy, env-example check
make seed      # seed data; manage.py createadmin makes an admin
make s3-cors   # apply bucket CORS from CORS_ALLOWED_ORIGINS
```

Targets in the `Makefile` today: `up up-app down logs ps worker beat seed test test-core test-ai test-rt test-ai-live qa-docs qa-live lint fmt security check-env env-file`. (`make s3-cors` is documented in the root README; I did not find it in the Makefile target list *(unverified, check)*.) The README's `docs/prompts/` path is stale: prompts live in `docs/NN-code/`.

Test locations: `apps/core/crowdraise/*/tests/`, `apps/core/crowdraise/platform/tests/` (incl. `pipeline/`), `apps/ai/tests/`, `apps/realtime/tests/`. Reported results (from `progress.md`, not re-run): PLAT pipeline tests P01 to P20 passing; later modules report larger totals (for example "core 870, ai 70, realtime 44" in the PITCH progress file).

## 7. Known gaps and things to check

- **Real providers are not wired.** `identity_check` and `accreditation` (ONBD) register with `real=None`; only fake implementations exist. The e-sign, payment and other providers belong to modules that are not built yet.
- **Live LLM path untested.** F14's live tests need an API key and were not run.
- **Chroma** is in the stack but nothing uses it until ADVS is built.
- **DELTA-01 D6:** `progress.md` says it waits on AUTH-F07; AUTH-F07 now exists, but I did not confirm D6 was finished.
- **Stray / stale items noticed, not changed:** root `README.md` refers to `docs/prompts/`; an empty file `apps/core/crowdraise/onboarding/izard.py` exists (ONBD).
- Mounted-folder access failed for shell commands in the session that wrote this; files were read through the file staging tool. No code was executed, so nothing here is "verified by running".
