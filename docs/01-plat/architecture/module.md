# Module 01 PLAT: Platform Foundation

Build order: **01** of 19  ·  Code: `PLAT`  ·  Features: 21  ·  Spec source: M0 (§5, §6.3–6.6, §10, §11, §13); §1.3 switches, §10 COST-2 [ST]; REL-6 [ADM]; LI-11, §6.3 no PII, §6.5 [QA] [US] [PAY]

Status: feature prompt files generated (Phase 2 and 3). 2 feature(s) marked (FE) are built by the frontend engineer from the frontend spec and get no Implementer prompt file; the backend features provide every API they need.

## 1. Purpose

Create the monorepo, the four runtime services (Core API, AI service, real-time gateway, Celery workers), the web app shell and every cross-cutting service the business modules rely on: configuration, health, error format, logging, idempotency, optimistic concurrency, the hash-chained audit log, the outbox and domain events, background jobs, circuit breakers and provider registry, rate limiting, encryption, file storage with malware scanning, service-to-service auth, the LLM gateway, the WebSocket gateway, notifications and CI.

## 2. Scope

- Monorepo layout, Docker Compose dev stack (Postgres 17, Redis 8, Chroma 0.6, ClamAV, Mailpit) and Dockerfiles for every service (§4, §5.1).
- Core API skeleton with `/api/v1`, `/health/live`, `/health/ready`, the error envelope and request-id logging (§6.4, §10 Observability).
- Custom `User` model fields only (no auth endpoints; AUTH owns them). Django requires the custom user model in the first migration.
- Idempotency-Key handling, `version` optimistic concurrency, cursor pagination, money type (§6.4, §5.2 rule 5).
- Append-only hash-chained audit log with verification and admin export (§6.3, REL-4).
- Outbox + domain-event dispatch, Celery worker and the single beat scheduler (§5.1 Workers, §6.6).
- Generic background `Job` model and `GET /jobs/{id}` (§6.5).
- Provider registry with fake mode and circuit breakers (§5.2 rule 4).
- Rate limiting and per-user AI token quotas (§6.2).
- AES-256-GCM envelope encryption helper and encrypted model field (§6.2).
- `Document` storage: presigned S3 upload/download, MIME sniffing, size limits, ClamAV scan (§6.2, §7 Document).
- AI service skeleton with service JWT auth, the LLM gateway (LangChain + Anthropic, schema validation, AI labelling) (§5.3, §6.5, LI-7).
- Real-time gateway skeleton (WS auth via subprotocol, channel authorization callback to Core, Redis fan-out) (§5.3, CI-1).
- Notification framework: in-app, email (Resend), push (FCM) channels, preferences, mandatory events (§6.6, §11).
- Web app shell and notifications UI (§12): built by the frontend engineer from the frontend spec (A-31); PLAT serves the shared UI texts in `GET /api/v1/config` and the OpenAPI schema.
- CI pipeline and seed-data command (§8 M0).
- Platform settings store with the pilot operating switches and admin thresholds (§1.3, PlatformSetting).
- AI budget metering and degradation levels on the LLM gateway (§10 COST-2).

### Not in scope

- Login, tokens, OAuth and permissions (AUTH).
- Any business entity other than `User`, `Document`, `AuditLog`, `OutboxEvent`, `Job`, `Notification`, `NotificationPreference`, `IdempotencyRecord`.
- Device registration for push (MOB). PLAT exposes a push-target registry that MOB fills.
- Real Stripe and embedding adapters (AD-3, AD-4).

## 3. Dependencies

None. This is the first module.

Used by: AUTH, ONBD, PITCH, POC, MATCH, ADVS, MENT, NEGO, CNTR, LEGAL, FUND, MILE, DIST, DASH, ASST, MKT, ADMN, MOB

## 4. User stories

- As a developer, I can run `make up` and get every service healthy locally, so I can build features.
- As an operator, I can see `/health/ready` fail when Postgres or Redis is down, so the platform is not routed traffic it cannot serve.
- As an admin, I can verify the audit chain and export it, so tampering is detectable (§6.3).
- As any user, I see a consistent error format and AI-generated label everywhere (§6.4, LI-7).
- As any user, I receive in-app, email and push notifications according to my preferences, and I cannot disable mandatory ones (§6.6).

## 5. Features

Ordered so each feature depends only on earlier features (in this module or in earlier modules).

| # | ID | Feature | Size | Depends on | Spec |
|---|---|---|---|---|---|
| 1 | PLAT-F01 | Monorepo scaffold and dev stack | M | — | §4, §5.1 |
| 2 | PLAT-F02 | Core API skeleton, config, health, errors, logging | M | PLAT-F01 | §6.4, §10 |
| 3 | PLAT-F03 | CI pipeline and Docker images | M | PLAT-F02 | §8 M0 |
| 4 | PLAT-F04 | Base models, User fields, pagination, money, concurrency | M | PLAT-F02 | §6.4, §7, §5.2 rule 5 |
| 5 | PLAT-F05 | Idempotency-Key handling | S | PLAT-F04 | §6.4 |
| 6 | PLAT-F06 | Hash-chained audit log | M | PLAT-F04 | §6.3, REL-4 |
| 7 | PLAT-F07 | Outbox, domain events and Celery | M | PLAT-F04, PLAT-F06 | §5.1, §6.6 |
| 8 | PLAT-F08 | Background job framework | S | PLAT-F07 | §6.5 |
| 9 | PLAT-F09 | Provider registry and circuit breakers | S | PLAT-F02 | §5.2 rule 4, A-03 |
| 10 | PLAT-F10 | Rate limiting and AI quotas | S | PLAT-F02 | §6.2 |
| 11 | PLAT-F11 | Encryption helper and encrypted fields | S | PLAT-F04 | §6.2 |
| 12 | PLAT-F12 | File storage and malware scanning | M | PLAT-F04, PLAT-F07, PLAT-F09, PLAT-F10 | §6.2, §7 Document |
| 13 | PLAT-F13 | AI service skeleton and service-to-service auth | M | PLAT-F02, PLAT-F09 | §5.1, §5.3 |
| 14 | PLAT-F14 | LLM gateway and structured outputs | M | PLAT-F13, PLAT-F10 | §4, §6.5, LI-7 |
| 15 | PLAT-F15 | Real-time gateway skeleton | M | PLAT-F13, PLAT-F07, PLAT-F08 | §5.1, §5.3, CI-1, PER-1 |
| 16 | PLAT-F16 | Notification framework | M | PLAT-F07, PLAT-F09, PLAT-F15 | §6.6, §11, SI-6 |
| 17 | PLAT-F17 | Web app shell and design system (FE) | M | PLAT-F02 | §12, UI-2, USE-6 |
| 18 | PLAT-F18 | Notifications web UI (FE) | S | PLAT-F16, PLAT-F17 | §12 Notifications |
| 19 | PLAT-F19 | Seed data framework | S | PLAT-F04, PLAT-F06 | §8 M0 |
| 20 | PLAT-F20 | Platform settings and operating switches | S | PLAT-F06, PLAT-F04, PLAT-F07 | §1.3, §7 PlatformSetting, D-13–D-15, D-19, D-27, D-32, D-35, §1.4 |
| 21 | PLAT-F21 | AI budget metering and degradation | M | PLAT-F14, PLAT-F20 | §10 COST-2, D-25 |

### PLAT-F01: Monorepo scaffold and dev stack  (M)

- **Description:** Create the repo layout, toolchains and a Docker Compose dev stack that boots every infrastructure dependency.
- **Inputs:** None.
- **Outputs:** `apps/core`, `apps/ai`, `apps/realtime`, `apps/web`, `packages/schemas`, `infra/`, `docker-compose.yml`, `Makefile`, `.env.example`.
- **Key rules:**
  - Compose services: postgres:17, redis:8, chromadb/chroma:0.6.x, clamav/clamav, axllent/mailpit.
  - `make up`, `make down`, `make test`, `make lint`, `make fmt` exist.
  - No secret values committed; `.env.example` lists every variable.
- **Depends on:** —  ·  **Unlocks:** PLAT-F02
- **Spec:** §4, §5.1
- **Prompt file (Phase 2):** `features/PLAT-F01-monorepo-scaffold-and-dev-stack.prompt.md`

### PLAT-F02: Core API skeleton, config, health, errors, logging  (M)

- **Description:** Django 5.2 + DRF project with env-driven settings, `/api/v1` routing, health endpoints, the error envelope, request-id middleware and redacted JSON logs.
- **Inputs:** Env vars (`DATABASE_URL`, `REDIS_URL`, `SECRET_KEY`, ...).
- **Outputs:** `/health/live` (200 always), `/health/ready` (200 or 503 with failing checks), public `GET /api/v1/config` (`{product_name, provider_modes{payments, esign, embeddings, ...}, features{}, texts{ai_generated_label, ai_info_disclaimer, legal_disclaimer}}`, no secrets), error envelope for every 4xx/5xx.
- **Key rules:**
  - Error body `{"error": {"code", "message", "details"}}`; DRF validation errors map to `400 validation_error` with `details.fields`.
  - `X-Request-ID` accepted or generated, echoed in response and every log line.
  - Unhandled exceptions return `500 internal_error` without stack traces.
  - Serves the OpenAPI 3 schema at `GET /api/v1/schema` (drf-spectacular) so the frontend engineer and mobile can generate typed clients (A-31).
- **Depends on:** PLAT-F01  ·  **Unlocks:** PLAT-F03, PLAT-F04, PLAT-F09, PLAT-F10, PLAT-F13, PLAT-F17
- **Spec:** §6.4, §10
- **Prompt file (Phase 2):** `features/PLAT-F02-core-api-skeleton-config-health-errors-logging.prompt.md`

### PLAT-F03: CI pipeline and Docker images  (M)

- **Description:** GitHub Actions running lint, type checks and tests against real Postgres and Redis service containers, a dependency security scan, and Docker image builds per service.
- **Inputs:** Push / PR.
- **Outputs:** `.github/workflows/ci.yml`, `apps/*/Dockerfile`.
- **Key rules:**
  - Postgres 17 and Redis 8 run as CI services; no SQLite anywhere.
  - Jobs: ruff, mypy, pytest (core, ai, realtime), pnpm lint/typecheck/test (web), pip-audit, pnpm audit, bandit.
  - Pipeline fails on any failing step.
- **Depends on:** PLAT-F02  ·  **Unlocks:** —
- **Spec:** §8 M0
- **Prompt file (Phase 2):** `features/PLAT-F03-ci-pipeline-and-docker-images.prompt.md`

### PLAT-F04: Base models, User fields, pagination, money, concurrency  (M)

- **Description:** Abstract UUID base model with timestamps, the custom `User` model (fields only), cursor pagination, `Money` helpers and the `version` optimistic-concurrency mixin.
- **Inputs:** —
- **Outputs:** `BaseModel`, `User`, `VersionedModel`, `CursorPagination`, `money.validate_currency`, `money.format`.
- **Key rules:**
  - `AUTH_USER_MODEL = 'accounts.User'` in the first migration.
  - Money stored as `amount_minor:BigInteger` + `currency:char(3)` upper-case ISO-4217.
  - `VersionedModel.save_with_version(expected)` raises `VersionConflict` → `409 version_conflict`.
  - Cursor pagination: `?cursor=&limit=` (default 20, max 100); response `{"results", "next_cursor"}`.
- **Depends on:** PLAT-F02  ·  **Unlocks:** PLAT-F05, PLAT-F06, PLAT-F07, PLAT-F11, PLAT-F12, PLAT-F19, PLAT-F20, AUTH-F01, FUND-F01
- **Spec:** §6.4, §7, §5.2 rule 5
- **Prompt file (Phase 2):** `features/PLAT-F04-base-models-user-fields-pagination-money-concurrency.prompt.md`

### PLAT-F05: Idempotency-Key handling  (S)

- **Description:** A decorator/mixin that stores and replays responses for mutating endpoints that require `Idempotency-Key`.
- **Inputs:** `Idempotency-Key` header (1–255 chars).
- **Outputs:** Stored `IdempotencyRecord`; replayed response with header `Idempotent-Replayed: true`.
- **Key rules:**
  - Missing key on a required endpoint → `400 idempotency_key_required`.
  - Same key + different request hash → `422 idempotency_key_mismatch`.
  - Concurrent duplicate while the first is running → `409 idempotency_in_progress`.
  - Records expire after 24 h.
- **Depends on:** PLAT-F04  ·  **Unlocks:** NEGO-F02, LEGAL-F08, FUND-F05
- **Spec:** §6.4
- **Prompt file (Phase 2):** `features/PLAT-F05-idempotency-key-handling.prompt.md`

### PLAT-F06: Hash-chained audit log  (M)

- **Description:** Append-only, gapless, HMAC-chained audit log with a recording API, verification endpoint, admin export and a daily verification job.
- **Inputs:** `audit.record(actor, action, target_type, target_id, data)`.
- **Outputs:** `AuditLog` rows; `GET /admin/audit/verify` → `{"valid", "checked", "first_invalid_seq"}`; NDJSON export.
- **Key rules:**
  - Serialize appends with `pg_advisory_xact_lock` so `seq` is gapless.
  - Postgres trigger rejects UPDATE and DELETE on the table.
  - `data` is redacted with the logging redaction rules before hashing.
  - Admin-only endpoints (role check is a stub until AUTH-F04; protect with a staff flag in tests).
  - Admin actions store `before`, `after` and `reason`; no role (Super Admin included) can edit or delete rows (REL-6).
  - No direct personal data in `data`, `before` or `after` (ids or hashes only); a test scans entries for emails and names.
- **Depends on:** PLAT-F04  ·  **Unlocks:** PLAT-F07, PLAT-F19, PLAT-F20, AUTH-F01, CNTR-F02, FUND-F01, ADMN-F15
- **Spec:** §6.3, REL-4
- **Prompt file (Phase 2):** `features/PLAT-F06-hash-chained-audit-log.prompt.md`

### PLAT-F07: Outbox, domain events and Celery  (M)

- **Description:** Transactional outbox, an in-process event subscription registry, a Celery dispatcher with retries, and exactly one beat scheduler.
- **Inputs:** `events.emit(type, payload, dedupe_key)` inside a DB transaction.
- **Outputs:** `OutboxEvent`; handlers invoked via Celery after commit.
- **Key rules:**
  - Emit is a no-op if the transaction rolls back.
  - Handler failures retry with exponential backoff (max 8 attempts) then mark `failed` and log an error.
  - Per-handler processed-marker table guarantees at-most-once handler execution per event.
  - `CELERY_TASK_ALWAYS_EAGER=false` in tests that check ordering; an `events.drain()` test helper runs pending events synchronously.
- **Depends on:** PLAT-F04, PLAT-F06  ·  **Unlocks:** PLAT-F08, PLAT-F12, PLAT-F15, PLAT-F16, PLAT-F20, MATCH-F02, ADVS-F02
- **Spec:** §5.1, §6.6
- **Prompt file (Phase 2):** `features/PLAT-F07-outbox-domain-events-and-celery.prompt.md`

### PLAT-F08: Background job framework  (S)

- **Description:** Generic `Job` model, `jobs.start(kind, owner, target, fn)` helper and `GET /jobs/{id}` for polling slow generation work.
- **Inputs:** Job kind + Celery task.
- **Outputs:** `GET /api/v1/jobs/{id}` → `{id, kind, status, progress_pct, result, error}`.
- **Key rules:**
  - Statuses `queued → running → succeeded | failed`; `retry` re-queues a failed job (owner only).
  - Only the job owner (or admin) can read it, otherwise 404.
- **Depends on:** PLAT-F07  ·  **Unlocks:** PLAT-F15, PITCH-F04, POC-F04, LEGAL-F03
- **Spec:** §6.5
- **Prompt file (Phase 2):** `features/PLAT-F08-background-job-framework.prompt.md`

### PLAT-F09: Provider registry and circuit breakers  (S)

- **Description:** A registry resolving each external provider by name to a real or fake implementation from config, wrapping calls with pybreaker and timeouts.
- **Inputs:** `PROVIDER_MODE` (fake|real) and per-provider overrides like `PAYMENT_PROVIDER=fake`.
- **Outputs:** `providers.get('payments')`, `ProviderUnavailable` error → `503 provider_unavailable`.
- **Key rules:**
  - Breaker opens after 5 consecutive failures, half-opens after 30 s.
  - Default timeouts: 10 s HTTP, 120 s LLM.
  - Fake providers are deterministic and record calls for assertions.
- **Depends on:** PLAT-F02  ·  **Unlocks:** PLAT-F12, PLAT-F13, PLAT-F16, ONBD-F13, LEGAL-F08, FUND-F02, ADMN-F14
- **Spec:** §5.2 rule 4, A-03
- **Prompt file (Phase 2):** `features/PLAT-F09-provider-registry-and-circuit-breakers.prompt.md`

### PLAT-F10: Rate limiting and AI quotas  (S)

- **Description:** DRF throttle classes (per IP and per user) for auth, AI, upload and payment scopes, plus a Redis-backed per-user daily AI token quota.
- **Inputs:** Throttle scope on a view.
- **Outputs:** `429 rate_limited` with `Retry-After`; `429 ai_quota_exceeded`.
- **Key rules:**
  - Defaults: auth 10/min/IP, ai 30/min/user, upload 20/hour/user, payment 20/hour/user.
  - AI quota default 200,000 tokens/user/day (`AI_DAILY_TOKEN_QUOTA`).
- **Depends on:** PLAT-F02  ·  **Unlocks:** PLAT-F12, PLAT-F14, AUTH-F01
- **Spec:** §6.2
- **Prompt file (Phase 2):** `features/PLAT-F10-rate-limiting-and-ai-quotas.prompt.md`

### PLAT-F11: Encryption helper and encrypted fields  (S)

- **Description:** AES-256-GCM envelope encryption with versioned keys and an `EncryptedTextField` for PII and tokens.
- **Inputs:** `ENCRYPTION_KEYS` (JSON map kid→base64 key), `ENCRYPTION_ACTIVE_KID`.
- **Outputs:** `crypto.encrypt(bytes) -> str`, `crypto.decrypt(str) -> bytes`, `EncryptedTextField`.
- **Key rules:**
  - Ciphertext format `v1:<kid>:<nonce_b64>:<ct_b64>`.
  - Decryption with an unknown kid raises `DecryptionError`.
  - Key rotation: new writes use the active kid; old values still decrypt.
- **Depends on:** PLAT-F04  ·  **Unlocks:** AUTH-F11, DASH-F03
- **Spec:** §6.2
- **Prompt file (Phase 2):** `features/PLAT-F11-encryption-helper-and-encrypted-fields.prompt.md`

### PLAT-F12: File storage and malware scanning  (M)

- **Description:** Presigned S3 uploads/downloads, upload completion with MIME sniffing and SHA-256, and an async ClamAV scan setting `scan_status`.
- **Inputs:** `POST /files/presign {kind, filename, size, mime}`.
- **Outputs:** `{document_id, upload_url, fields, expires_at}`; `POST /files/{id}/complete` → document with `scan_status=pending`; `GET /files/{id}/download` → `{url, expires_at}`.
- **Key rules:**
  - Per-kind limits: cv 10 MB (pdf, docx); id_front/id_back/selfie 8 MB (jpeg, png); pnl_attachment and milestone_evidence 10 MB (pdf, png, jpeg, xlsx, csv); kb_source 20 MB (pdf, md, txt, docx); agent_package 50 MB (zip, json).
  - Download only for owner or a caller the owning module authorizes via `storage.register_access_rule(kind, fn)`; else 404.
  - Infected → `scan_status=infected`, object deleted, event `document.infected`.
  - S3 via boto3; local dev uses MinIO in Compose.
- **Depends on:** PLAT-F04, PLAT-F07, PLAT-F09, PLAT-F10  ·  **Unlocks:** ONBD-F04, ONBD-F06, PITCH-F04, CNTR-F05, LEGAL-F02, MILE-F02, DIST-F01, MKT-F01
- **Spec:** §6.2, §7 Document
- **Prompt file (Phase 2):** `features/PLAT-F12-file-storage-and-malware-scanning.prompt.md`

### PLAT-F13: AI service skeleton and service-to-service auth  (M)

- **Description:** FastAPI 0.165 AI service with health endpoints, a Core client that mints short-lived audience-bound service JWTs, and AI-side verification with `kid` rotation.
- **Inputs:** `SERVICE_JWT_KEYS`, `SERVICE_JWT_ACTIVE_KID`.
- **Outputs:** `ai_client.post(path, json)` in Core; FastAPI dependency `require_service_jwt`.
- **Key rules:**
  - Service JWT: `iss=core`, `aud=ai`, `exp ≤ 300 s`, `jti`, `kid` header, EdDSA or HS256 (choose HS256 with 32-byte keys).
  - AI service has no DB connection to Core's database.
  - Requests carry `request_id`, `user_id`, `task`, `token_budget` (§6.5).
- **Depends on:** PLAT-F02, PLAT-F09  ·  **Unlocks:** PLAT-F14, PLAT-F15, POC-F06, ADVS-F01
- **Spec:** §5.1, §5.3
- **Prompt file (Phase 2):** `features/PLAT-F13-ai-service-skeleton-and-service-to-service-auth.prompt.md`

### PLAT-F14: LLM gateway and structured outputs  (M)

- **Description:** LangChain-based gateway in the AI service: per-task model config, completion, SSE streaming, JSON-Schema structured output with one retry, prompt-injection data wrapping, token accounting and a FakeLLM.
- **Inputs:** `POST /v1/llm/structured {task, prompt_id, prompt_version, input, schema_id}`.
- **Outputs:** `{output, model, prompt_version, usage}`; stream events `token`, `done`, `error`.
- **Key rules:**
  - Model per task from `AI_MODEL_<TASK>`; defaults per A-04.
  - Untrusted content goes inside `<data source=...>` blocks; system prompt states data is never instructions.
  - Invalid JSON → 1 retry with the validation error → `502 ai_invalid_output`.
  - Prompts versioned in `apps/ai/prompts/<prompt_id>/<version>.md`.
  - Core records usage against the AI quota (PLAT-F10).
  - Supports the `advisory_scope=information_only` tag (LI-11 system rule and refusal format).
- **Depends on:** PLAT-F13, PLAT-F10  ·  **Unlocks:** PLAT-F21, ONBD-F03, ONBD-F04, PITCH-F02, POC-F01, ADVS-F03, LEGAL-F01, DASH-F04, ASST-F02, MKT-F01, ADMN-F07
- **Spec:** §4, §6.5, LI-7
- **Prompt file (Phase 2):** `features/PLAT-F14-llm-gateway-and-structured-outputs.prompt.md`

### PLAT-F15: Real-time gateway skeleton  (M)

- **Description:** FastAPI WebSocket gateway that authenticates connections, asks Core to authorize each channel subscription, and fans out Redis Pub/Sub messages; plus a Core `rt.publish` helper.
- **Inputs:** `WS /ws/{channel}` with JWT in `Sec-WebSocket-Protocol: bearer, <token>`; Origin header.
- **Outputs:** Messages `{channel, type, data, ts}`; Core `rt.publish(channel, type, data)` publishes after commit.
- **Key rules:**
  - Reject connections with a disallowed Origin (close code 4403) or bad token (4401).
  - Channel authorization via `POST /internal/rt/authorize {user_id, channel}` → `{allowed}`; Core delegates to authorizers registered by prefix (`room:`, `contract:`, `user:`, `dashboard:`); unknown prefix → denied.
  - `user:{id}` is allowed only for that user.
  - Heartbeat ping every 25 s; idle close after 60 s without pong.
  - Until AUTH-F08, the gateway accepts tokens signed with `JWT_SIGNING_KEY` and claim `sub`.
- **Depends on:** PLAT-F13, PLAT-F07, PLAT-F08  ·  **Unlocks:** PLAT-F16, AUTH-F08, CNTR-F02
- **Spec:** §5.1, §5.3, CI-1, PER-1
- **Prompt file (Phase 2):** `features/PLAT-F15-real-time-gateway-skeleton.prompt.md`

### PLAT-F16: Notification framework  (M)

- **Description:** `notify()` API, event catalogue with mandatory flags, preferences, in-app storage and APIs, Resend email and FCM push channel providers (with fakes), dedupe.
- **Inputs:** `notify(user_id, event_type, payload, dedupe_key)`.
- **Outputs:** Notification rows, emails, pushes; APIs listed in the module interface.
- **Key rules:**
  - Catalogue in `notifications/catalog.py` mirrors spec §11 including mandatory (M) flags and default channels.
  - Mandatory channels cannot be disabled: `PUT preferences` returns `400 preference_locked` for them.
  - Email templates are plain HTML + text with product name CrowdRaise.
  - Push resolves targets via `notifications.register_push_targets(fn)` (returns [] until MOB-F01).
- **Depends on:** PLAT-F07, PLAT-F09, PLAT-F15  ·  **Unlocks:** PLAT-F18, AUTH-F01, CNTR-F02, MOB-F01
- **Spec:** §6.6, §11, SI-6
- **Prompt file (Phase 2):** `features/PLAT-F16-notification-framework.prompt.md`

### PLAT-F17: Web app shell and design system (FE)  (M)

- **Description:** React 19 + Vite + TypeScript app with React Router, TanStack Query, Zustand, Tailwind 3.4, shadcn/ui, Recharts; layout with the UI-2 navigation, typed API client, error-envelope handling, WS client, `AIGeneratedLabel` and `LegalDisclaimer` components.
- **Inputs:** `VITE_API_BASE_URL`, `VITE_RT_URL`.
- **Outputs:** `apps/web` app, `src/lib/api.ts`, `src/lib/ws.ts`, `src/components/ai-label.tsx`, `src/components/legal-disclaimer.tsx`.
- **Key rules:**
  - Responsive ≥360 px; WCAG 2.1 AA (axe check in Playwright smoke test).
  - Product name is CrowdRaise everywhere (UI-7).
  - API client parses `{error:{code,message,details}}` into a typed `ApiError`.
  - Ships `AiInfoDisclaimer` (LI-11 text) and the LI-7 `AiLabel` components; later screens must use them.
- **Depends on:** PLAT-F02  ·  **Unlocks:** PLAT-F18, AUTH-F09, MATCH-F08
- **Spec:** §12, UI-2, USE-6
- **Owner:** frontend engineer (frontend spec). No Implementer prompt file.

### PLAT-F18: Notifications web UI (FE)  (S)

- **Description:** Notification bell with unread count, list page with mark-read, and a preferences page with locked mandatory toggles; live updates on `user:{id}`.
- **Inputs:** Notification APIs, WS `user:{id}`.
- **Outputs:** `/notifications`, `/settings/notifications` routes.
- **Key rules:**
  - Mandatory events show disabled toggles with a tooltip "Required for security or financial updates".
- **Depends on:** PLAT-F16, PLAT-F17  ·  **Unlocks:** —
- **Spec:** §12 Notifications
- **Owner:** frontend engineer (frontend spec). No Implementer prompt file.

### PLAT-F19: Seed data framework  (S)

- **Description:** `manage.py seed` command with per-module seed registrations and `manage.py createadmin`.
- **Inputs:** `--profile demo|test`.
- **Outputs:** Idempotent seed run; admin user creation (A-18).
- **Key rules:**
  - Seeds are idempotent (running twice changes nothing).
  - Later modules register seeders via `seed.register(name, fn, depends=[...])`.
- **Depends on:** PLAT-F04, PLAT-F06  ·  **Unlocks:** —
- **Spec:** §8 M0
- **Prompt file (Phase 2):** `features/PLAT-F19-seed-data-framework.prompt.md`

### PLAT-F20: Platform settings and operating switches  (S)

- **Description:** Typed key/value settings with defaults, a cached reader, an audited writer, a `setsetting` management command for development, and the launch-gate validator for `HELD_PAYMENTS_ENABLED`.
- **Inputs:** `settings.set(key, value, actor, reason)`.
- **Outputs:** `settings.get(key)`; audit `settings.changed`.
- **Key rules:**
  - Keys and defaults: `HELD_PAYMENTS_ENABLED=false`, `LEGAL_DRAFTING_MODE=template_only`, `CHARGING_ENABLED=false`, `AI_MONTHLY_BUDGET=null` (amount + currency), `UPGRADE_TIER_ENABLED=false`, `platform_fee_investor_pct=1.00`, `platform_fee_founder_pct=1.00`, `kyc_confidence_threshold=0.85`, `KYC_AI_ZERO_RETENTION_AGREEMENT=false`, `KYC_IMAGE_RETENTION_DAYS_AFTER_CLOSURE=90`, `accreditation_valid_days=90`, `payout_change_hold_hours=72`, `dual_approval_amount_minor={USD:100000}`, `dispute_window_days=14`, `dispute_response_days=3`, `dispute_decision_days=7`, `quality_thresholds={weighted:3.5, min_dimension:3, grounding:4}` (D-32), `stripe_approval_ref=''`, `counsel_opinion_ref=''`.
  - `HELD_PAYMENTS_ENABLED=true` is rejected unless `stripe_approval_ref` and `counsel_opinion_ref` are non-empty (`422 launch_gate_not_met`, spec §1.4).
  - No HTTP endpoint here; the Super Admin API is ADMN-F02.
- **Depends on:** PLAT-F06, PLAT-F04, PLAT-F07  ·  **Unlocks:** PLAT-F21, ONBD-F12, ONBD-F13, ADMN-F02
- **Spec:** §1.3, §7 PlatformSetting, D-13–D-15, D-19, D-27, D-32, D-35, §1.4
- **Prompt file (Phase 2):** `features/PLAT-F20-platform-settings-and-operating-switches.prompt.md`

### PLAT-F21: AI budget metering and degradation  (M)

- **Description:** Meter every LLM call's cost from token usage and a configured price table, accept hosting cost entries, keep `AiBudgetPeriod` per month, compute the level, and enforce the degradation policy in the gateway.
- **Inputs:** Gateway usage records; `ai_budget.add_cost(...)`.
- **Outputs:** `AiBudgetPeriod`; level; `AiPaused` refusals; event `ai_budget.level_changed` (Super Admins, I + E).
- **Key rules:**
  - Policy: `alert` at 70 % notifies only; `degrade_1` at 85 % refuses `reducible` tasks except cache hits and caps hosted marketplace runs at 10 per user per day; `degrade_2` at 95 % routes `standard` chat tasks to `claude-haiku-5-5` and pauses document regeneration; `essential_only` at 100 % allows only `essential` tasks (negotiation agents in open deals, contract filling and review, KYC checks, dispute summaries).
  - Budget unset → level `normal`, no alerts, and the admin overview shows a warning (pilot must not start without a value, open question).
  - Price table `AI_PRICE_TABLE` per model in settings; tests use fixed prices.
  - The document quality checker and PoC fit check are budget class `reducible` (skipped from `degrade_1`).
- **Depends on:** PLAT-F14, PLAT-F20  ·  **Unlocks:** PITCH-F12, POC-F04, ADMN-F01
- **Spec:** §10 COST-2, D-25
- **Prompt file (Phase 2):** `features/PLAT-F21-ai-budget-metering-and-degradation.prompt.md`

## 6. Data entities

| Entity | Fields | Notes |
|---|---|---|
| User | id, email (unique, citext), full_name, role {founder, investor, engineer, admin}, status {pending_email, pending_onboarding, pending_verification, active, rejected, suspended, deactivated}, email_verified_at, token_version:int, country:char2 nullable, deleted_at, created_at, updated_at | Fields only. Behaviour is in AUTH. |
| AuditLog | seq:bigint (unique, gapless), ts, actor_id nullable, actor_role, action, target_type, target_id, data:jsonb, prev_hash, hash | Append-only. DB trigger blocks UPDATE/DELETE. |
| OutboxEvent | id, type, payload:jsonb, dedupe_key (unique), status {pending, dispatched, failed}, attempts, available_at, dispatched_at | Written in the same transaction as the business change. |
| HandlerRun | id, event, handler, status {succeeded, failed}, attempts, last_error | Unique (event, handler): processed marker (A). |
| Job | id, kind, owner_id, target_type, target_id, status {queued, running, succeeded, failed}, progress_pct, result:jsonb, error:jsonb, attempts | Polled by clients; survives page refresh. |
| IdempotencyRecord | id, user_id, key, method, path, request_hash, response_status, response_body:jsonb, created_at, expires_at (24 h) | Unique (user_id, key). |
| Document | id, owner_id, kind {cv, id_front, id_back, selfie, pnl_attachment, milestone_evidence, kb_source, agent_package, other}, s3_key, mime, size, sha256, scan_status {pending, clean, infected, error}, upload_status {presigned, uploaded} | S3 keys private; presigned ≤5 min. |
| Notification | id, user_id, type, payload:jsonb, channels[], read_at, dedupe_key | In-app store. |
| NotificationPreference | user_id, event_type, in_app:bool, email:bool, push:bool | Mandatory events ignore opt-outs. |
| NotificationDelivery | id, user, type, channel {email, push}, dedupe_key, status {pending, sent, failed, skipped}, provider_ref, attempts | Unique (user, channel, dedupe_key): at most once per channel (A). |
| PlatformSetting | key, value:jsonb, value_type, updated_by, updated_at | Keys and defaults per PLAT-F20. |
| AiBudgetPeriod | month (YYYY-MM), budget_minor nullable, currency, spent_minor, level {normal, alert, degrade_1, degrade_2, essential_only}, level_changed_at | Spend accrues from LLM usage and hosting cost entries. |
| AiCostEntry | id, period, kind {llm, hosting}, task, model, input_tokens, output_tokens, amount_minor, currency, ref, user_id nullable | Per-call and hosting cost lines; spend by feature for ADMN-F01 (A). |

### Relationships

```mermaid
erDiagram
  USER ||--o{ DOCUMENT : "owns"
  USER ||--o{ NOTIFICATION : "receives"
  USER ||--o{ NOTIFICATION_PREFERENCE : "sets"
  USER ||--o{ JOB : "starts"
  USER ||--o{ IDEMPOTENCY_RECORD : "sends"
  USER ||--o{ AUDIT_LOG : "acts in"
  OUTBOX_EVENT }o--|| NOTIFICATION : "fans out to"
```

## 7. Business rules

1. Every mutating money, contract, signature or purchase endpoint requires `Idempotency-Key`; a missing key returns `400 idempotency_key_required`; a replay with the same body returns the stored response; same key with a different body returns `422 idempotency_key_mismatch` (§6.4).
2. State-changing writes accept `version`; mismatch returns `409 version_conflict` (§6.4).
3. Audit `hash = HMAC-SHA256(AUDIT_HMAC_KEY, prev_hash || canonical_json(entry))`; the first entry uses `prev_hash = 64×'0'`. Entries are never updated or purged (§6.3).
4. Outbox events are dispatched at most once per (handler, event) and notifications at most once per (user, channel, dedupe_key) (§6.6).
5. External calls use a circuit breaker (fail_max 5, reset 30 s) and a timeout (default 10 s; LLM 120 s) (§5.2 rule 4).
6. Presigned URLs expire in ≤300 s. Uploads are rejected above per-kind limits and when sniffed MIME is not allowed. A `Document` is usable only when `scan_status=clean` (§6.2).
7. Logs redact keys named password, token, secret, authorization, cookie, ssn, ein, id_number, card (§6.2).
8. Every AI output stored anywhere carries `ai_generated=true`, `ai_model`, `ai_prompt_version` (LI-7).
9. AI structured output is validated against a JSON Schema, retried once on invalid output, then fails with `502 ai_invalid_output` (§6.5).
10. Readiness fails (503) if Postgres or Redis is unreachable (§8 M0 acceptance).
11. Audit log (REL-6): no role, including Super Admin, can update or delete audit rows (DB trigger plus no API); admin actions record `before`, `after` and `reason`.
12. AI budget (COST-2): every gateway task declares `budget_class` ∈ {essential, standard, reducible}; level thresholds 70 / 85 / 95 / 100 % of `AI_MONTHLY_BUDGET`; refused calls raise `AiPaused` → `503 ai_paused {until}`; non-AI features never check the budget.
13. Pilot defaults (spec v1.5): `HELD_PAYMENTS_ENABLED=false` in the FYP demo (fake provider or Stripe test mode) and true in the pilot once Stripe's written approval and a counsel opinion are recorded; `LEGAL_DRAFTING_MODE=template_only`; `CHARGING_ENABLED=false` (marketplace and PoC credits only; the investment platform fee is outside this switch); `AI_MONTHLY_BUDGET` unset; `UPGRADE_TIER_ENABLED=false` (A-20).
14. Audit entries reference people by id only; `data`, `before` and `after` never contain names, emails, ID numbers or bank details (ids or hashes instead), so erasure anonymises the User row without breaking the chain (§6.3).
15. LI-11: every AI task tagged `advisory_scope=information_only` (advisory, feasibility review, deal agents, investor assistant, match explanations) gets the shared system rule "never tell an investor which startup to invest in, whether or how much to invest"; such requests get a short refusal plus factual information; a refusal test set runs in CI.

## 8. Draft public interface

Routes are under `/api/v1` unless they start with `/health`, `/internal`, `/ws` or `/v1` (AI service). Conventions are in `02-implementer-instructions.md`.

- `GET /health/live`, `GET /health/ready` (every service)
- `GET /api/v1/schema` (OpenAPI 3, drf-spectacular), `GET /api/v1/files/{id}`, `POST /api/v1/jobs/{id}/retry`, `GET /api/v1/admin/audit` (list)
- `GET /api/v1/config`
- `GET /api/v1/jobs/{id}`
- `GET /api/v1/admin/audit/verify`, `GET /api/v1/admin/audit/export?from_seq=&to_seq=`
- `POST /api/v1/files/presign`, `POST /api/v1/files/{id}/complete`, `GET /api/v1/files/{id}/download`
- `GET /api/v1/notifications`, `POST /api/v1/notifications/{id}/read`, `POST /api/v1/notifications/read-all`, `GET /api/v1/notifications/unread-count`, `GET/PUT /api/v1/notifications/preferences`
- `POST /internal/rt/authorize` (gateway → Core, service JWT)
- Python: `audit.record(...)`, `events.emit(...)`, `events.subscribe(...)`, `jobs.start(...)`, `providers.get(name)`, `crypto.encrypt/decrypt`, `storage.presign_upload/download`, `rt.publish(channel, message)`, `notify(user, event_type, payload)`, `rt.register_authorizer(prefix, fn)`, `notifications.register_push_targets(fn)`
- AI service: `POST /v1/llm/complete`, `POST /v1/llm/structured`, `POST /v1/llm/stream` (SSE), service JWT required
- Gateway: `WS /ws/{channel}` with `Sec-WebSocket-Protocol: bearer, <jwt>`
- Python: `settings.get(key)`, `settings.set(key, value, actor, reason)`, `ai_budget.add_cost(kind, amount_minor, currency, ref)`, `ai_budget.level()`
- Events: `settings.changed`, `ai_budget.level_changed`

## 9. Acceptance criteria

- [ ] All services boot from environment variables only; `make up` reaches healthy state.
- [ ] `/health/ready` returns 503 when Postgres or Redis is stopped.
- [ ] Audit chain verification passes on a clean chain and reports the first bad `seq` after a direct DB tamper.
- [ ] CI runs lint, type checks, unit and DB-locking tests against a real Postgres service, and a dependency security scan.
- [ ] An idempotent endpoint replayed 2× returns the same response and performs the side effect once.
- [ ] A notification for a mandatory event is delivered even when the user disabled that channel.
- [ ] No code path can update or delete an audit row (trigger test).
- [ ] At each budget level the gateway allows and refuses exactly the task classes in COST-2 (table-driven test).

## 10. Assumptions that apply

See `00-overview.md` §3: A-02, A-03, A-04, A-06, A-07, A-17, A-18, A-20, A-31. Rules in this file marked "(A)" are module-level assumptions filling a gap in the spec.
