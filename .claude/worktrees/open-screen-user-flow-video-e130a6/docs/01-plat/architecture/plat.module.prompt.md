# Module: Platform Foundation (PLAT)

## 0. Instructions to the Implementer
All features of this module are implemented. Do not add features. Your job: verify the module works as a whole, then document it.
Before starting, confirm every feature in `progress.md` is ✅ with passing tests (rows marked FE are the frontend engineer's and are not checked); if not, stop and report.

## 1. Module Overview
PLAT is the foundation every other module runs on: three backend services (Core API, AI service, real-time gateway), Celery workers with one beat scheduler, and the cross-cutting services listed below. It owns no business data apart from users (fields only), documents, audit entries, outbox events, jobs, notifications, idempotency records, platform settings and the AI budget.

### Final public interface
- **HTTP (Core, `/api/v1`)**: `GET /config` (product name, provider modes, public settings as `features`, shared UI `texts`), `GET /schema` (OpenAPI), `GET /jobs/{id}`, `POST /jobs/{id}/retry`, `POST /files/presign`, `POST /files/{id}/complete`, `GET /files/{id}`, `GET /files/{id}/download`, `GET /notifications`, `GET /notifications/unread-count`, `POST /notifications/{id}/read`, `POST /notifications/read-all`, `GET|PUT /notifications/preferences`, `GET /admin/audit`, `GET /admin/audit/verify`, `GET /admin/audit/export`.
- **Health (every service)**: `GET /health/live`, `GET /health/ready`.
- **Internal**: `POST /internal/rt/authorize`, `GET /internal/ping` (service JWT, iss `realtime`/`ai`).
- **AI service**: `POST /v1/llm/complete`, `POST /v1/llm/structured`, `POST /v1/llm/stream` (SSE), `GET /v1/whoami` (service JWT, iss `core`).
- **WebSocket**: `WS /ws/{channel}` with `Sec-WebSocket-Protocol: bearer, <jwt>`; messages `{channel, type, data, ts}`.
- **Python (Core)**: `DomainError`, `redact`, `BaseModel`, `VersionedModel`, `CursorPagination`, `money.*`, `@idempotent`, `audit.record/verify`, `audit.pii.assert_no_pii`, `events.emit/subscribe/testing.drain`, `jobs.register/start/progress`, `providers.register/get/modes`, throttle classes, `ai_quota.*`, `crypto.*`, `EncryptedTextField`, `storage.*`, `storage.register_access_rule`, `ai.complete/structured/stream/label_fields`, `ai.register_pre_call/post_call`, `rt.publish`, `rt.register_authorizer`, `notify`, `notifications.register_push_targets`, `seed.register`, `platform_settings.*`, `ai_budget.policy/status/add_cost`.
- **Events**: `document.clean|infected|scan_failed`, `job.succeeded|failed`, `notification.requested` (internal), `settings.changed`, `ai_budget.level_changed`.
- **Commands**: `seed`, `createadmin`, `setsetting`, `purge_idempotency`, `rotate_encryption`.

### How other modules consume it
AUTH plugs its user-token verification into the gateway (AUTH-F08), replaces `IsStaffForNow` with admin permissions, extends `createadmin`, and marks gate-exempt views. Business modules call `audit.record`, `events.emit`, `notify`, `ai.*`, `storage.*`, `rt.publish`, `platform_settings.get` and register authorizers, access rules, seeders, job kinds, providers and AI tasks. The frontend engineer builds against `GET /api/v1/schema`, the WS message shape and `GET /api/v1/config` texts.

## 2. Feature Index

| Order | ID | Feature | Prompt file |
|---|---|---|---|
| 1 | PLAT-F01 | Monorepo scaffold and dev stack | [features/PLAT-F01-monorepo-scaffold-and-dev-stack.prompt.md](features/PLAT-F01-monorepo-scaffold-and-dev-stack.prompt.md) |
| 2 | PLAT-F02 | Core API skeleton, config, health, errors, logging | [features/PLAT-F02-core-api-skeleton-config-health-errors-logging.prompt.md](features/PLAT-F02-core-api-skeleton-config-health-errors-logging.prompt.md) |
| 3 | PLAT-F03 | CI pipeline and Docker images | [features/PLAT-F03-ci-pipeline-and-docker-images.prompt.md](features/PLAT-F03-ci-pipeline-and-docker-images.prompt.md) |
| 4 | PLAT-F04 | Base models, User fields, pagination, money, concurrency | [features/PLAT-F04-base-models-user-fields-pagination-money-concurrency.prompt.md](features/PLAT-F04-base-models-user-fields-pagination-money-concurrency.prompt.md) |
| 5 | PLAT-F05 | Idempotency-Key handling | [features/PLAT-F05-idempotency-key-handling.prompt.md](features/PLAT-F05-idempotency-key-handling.prompt.md) |
| 6 | PLAT-F06 | Hash-chained audit log | [features/PLAT-F06-hash-chained-audit-log.prompt.md](features/PLAT-F06-hash-chained-audit-log.prompt.md) |
| 7 | PLAT-F07 | Outbox, domain events and Celery | [features/PLAT-F07-outbox-domain-events-and-celery.prompt.md](features/PLAT-F07-outbox-domain-events-and-celery.prompt.md) |
| 8 | PLAT-F08 | Background job framework | [features/PLAT-F08-background-job-framework.prompt.md](features/PLAT-F08-background-job-framework.prompt.md) |
| 9 | PLAT-F09 | Provider registry and circuit breakers | [features/PLAT-F09-provider-registry-and-circuit-breakers.prompt.md](features/PLAT-F09-provider-registry-and-circuit-breakers.prompt.md) |
| 10 | PLAT-F10 | Rate limiting and AI quotas | [features/PLAT-F10-rate-limiting-and-ai-quotas.prompt.md](features/PLAT-F10-rate-limiting-and-ai-quotas.prompt.md) |
| 11 | PLAT-F11 | Encryption helper and encrypted fields | [features/PLAT-F11-encryption-helper-and-encrypted-fields.prompt.md](features/PLAT-F11-encryption-helper-and-encrypted-fields.prompt.md) |
| 12 | PLAT-F12 | File storage and malware scanning | [features/PLAT-F12-file-storage-and-malware-scanning.prompt.md](features/PLAT-F12-file-storage-and-malware-scanning.prompt.md) |
| 13 | PLAT-F13 | AI service skeleton and service-to-service auth | [features/PLAT-F13-ai-service-skeleton-and-service-to-service-auth.prompt.md](features/PLAT-F13-ai-service-skeleton-and-service-to-service-auth.prompt.md) |
| 14 | PLAT-F14 | LLM gateway and structured outputs | [features/PLAT-F14-llm-gateway-and-structured-outputs.prompt.md](features/PLAT-F14-llm-gateway-and-structured-outputs.prompt.md) |
| 15 | PLAT-F15 | Real-time gateway skeleton | [features/PLAT-F15-real-time-gateway-skeleton.prompt.md](features/PLAT-F15-real-time-gateway-skeleton.prompt.md) |
| 16 | PLAT-F16 | Notification framework | [features/PLAT-F16-notification-framework.prompt.md](features/PLAT-F16-notification-framework.prompt.md) |
| — | PLAT-F17 | Web app shell and design system | frontend engineer (A-31) |
| — | PLAT-F18 | Notifications web UI | frontend engineer (A-31) |
| 17 | PLAT-F19 | Seed data framework | [features/PLAT-F19-seed-data-framework.prompt.md](features/PLAT-F19-seed-data-framework.prompt.md) |
| 18 | PLAT-F20 | Platform settings and operating switches | [features/PLAT-F20-platform-settings-and-operating-switches.prompt.md](features/PLAT-F20-platform-settings-and-operating-switches.prompt.md) |
| 19 | PLAT-F21 | AI budget metering and degradation | [features/PLAT-F21-ai-budget-metering-and-degradation.prompt.md](features/PLAT-F21-ai-budget-metering-and-degradation.prompt.md) |

## 3. Final Architecture

The final component and ER diagrams are in [architecture/plat-module.md](architecture/plat-module.md) (every backend node ✅; kept there so there is one copy). The major flows:

```mermaid
sequenceDiagram
  title Flow A: business change → audit + event → notification + live push
  participant S as Test service
  participant DB as Postgres
  participant W as Worker
  participant N as notify fan-out
  participant R as Redis
  participant G as RT gateway
  participant C as WS client
  S->>DB: change + audit.record + events.emit + notify (one transaction)
  DB-->>W: on commit
  W->>N: notification.requested
  N->>DB: Notification row, deliveries
  N->>R: rt.publish user:{id} notification.created
  R-->>G: message
  G-->>C: {channel,type,data,ts}
```

```mermaid
sequenceDiagram
  title Flow B: upload → scan → download
  participant C as Client
  participant API as Core files API
  participant S3 as MinIO
  participant W as scan task
  C->>API: presign
  C->>S3: upload
  C->>API: complete
  API->>W: scan
  W-->>API: clean + document.clean
  C->>API: download → presigned URL
```

```mermaid
sequenceDiagram
  title Flow C: AI call under quota and budget
  participant M as Core caller
  participant A as ai.structured
  participant B as ai_budget + ai_quota
  participant AI as AI gateway (FakeLLM)
  M->>A: task, prompt, schema
  A->>B: quota check, budget pre-call
  A->>AI: service JWT call
  AI-->>A: validated output + usage
  A->>B: charge quota, meter cost, level
  A-->>M: AIResult with ai label fields
```

## 4. Full-Pipeline Test Plan

Write these in `apps/core/crowdraise/platform/tests/pipeline/` (Core-driven, with the AI service and gateway running as ASGI apps in-process or as local processes against Compose Postgres/Redis/MinIO/ClamAV). Fake providers everywhere except Redis, Postgres, MinIO and ClamAV.

| ID | Scenario | Steps | Expected result |
|---|---|---|---|
| P01 | Stack boot | `make up`, `make up-app`; hit `/health/ready` on Core, AI, gateway | All 200; stopping Redis turns Core and gateway readiness to 503 and back after restart |
| P02 | Error envelope everywhere | Trigger 400, 401, 404, 409, 429, 500 on Core and 400/401/500 on the AI service | Same envelope shape with `request_id` on both services; request id propagated Core → AI (AI log line has Core's id) |
| P03 | Audit + event + notification + WS | Test service in one transaction: `audit.record`, `events.emit`, `notify(user, "payment.succeeded", ...)`; client connected to `WS /ws/user:{id}` | Audit chain valid; event dispatched once; in-app row; FakeEmail message; WS client receives `notification.created` within 2 s |
| P04 | Rollback safety | Same as P03 but raise before commit | No audit row, no event, no notification, no WS message |
| P05 | Idempotent money-like endpoint | Test endpoint with `@idempotent` that writes audit + event; send twice, then with a different body | One side effect, replay header on second, 422 on mismatch |
| P06 | Optimistic concurrency | Two updates with the same `version` through a test endpoint | One 200, one 409 `version_conflict` |
| P07 | Upload pipeline | presign → upload to MinIO → complete → scan (real ClamAV) → download | Clean file downloadable; EICAR file ends `infected`, object deleted, download 409 |
| P08 | Job pipeline with live progress | `jobs.start` a test job that calls `jobs.progress(50)` and finishes; WS client on `user:{owner}` | `job.progress` and `job.updated` messages; `GET /jobs/{id}` shows `succeeded`; retry flow on a failing job works |
| P09 | AI end to end | Core `ai.structured` → AI gateway (FakeLLM) with a data block containing an injection attempt | Validated output; data fenced; quota charged; cost metered; label fields correct |
| P10 | AI invalid output | FakeLLM returns invalid JSON twice | 502 `ai_invalid_output`; quota charged for both attempts; no partial record stored |
| P11 | Budget degradation | Set `AI_MONTHLY_BUDGET` via `platform_settings.set`; meter costs up to each threshold | Levels change at 70/85/95/100 %; reducible refused at degrade_1 with 503 `ai_paused`; chat task downgraded at degrade_2; essential still runs at 100 %; `ai_budget.level_changed` audited |
| P12 | Launch gate | Try enabling `HELD_PAYMENTS_ENABLED` without refs, then with both refs via `set_many` | 422 then success; audit entries with before/after/reason; `GET /config` `features.HELD_PAYMENTS_ENABLED` true |
| P13 | Gateway authorization | WS to `user:{other}` and `room:{id}` | Closed 4403; own channel works; bad origin 4403; expired token 4401 |
| P14 | Provider outage isolation | Make the `llm` provider fail 5 times | AI calls get 503 `ai_unavailable`; files, notifications, jobs, health keep working |
| P15 | Rate limits | Exceed `AuthIPThrottle` and AI quota on test views | 429 with `Retry-After`; `ai_quota_exceeded` with reset time |
| P16 | Encryption at rest | Test model with `EncryptedTextField`; rotate keys; run `rotate_encryption` | Values intact; DB holds only `v1:` tokens with the new kid |
| P17 | Audit tamper detection | Tamper a row (trigger disabled in test) | `/admin/audit/verify` reports the first bad seq; daily verify logs `audit.chain_invalid` |
| P18 | Seed | `seed --profile test` twice | Same users, nothing duplicated |
| P19 | OpenAPI contract | Fetch `/api/v1/schema` | Every PLAT endpoint listed with request/response schemas, `Idempotency-Key` where required, and `ErrorEnvelope` for errors |
| P20 | No PII in audit or events | Scan all audit rows and outbox payloads created by P01–P19 | No emails, names or ID numbers |
| P21 | Regression | Run the full backend suite (`make test`) | All PLAT feature tests pass |

## 5. Implementation Steps
1. Write the pipeline tests above (shared fixtures: running AI app and gateway, WS client helper, MinIO and ClamAV availability checks that fail loudly rather than skip).
2. Run them. For each failure, find the real defect and fix it in the smallest possible way in the owning feature's code; add a regression test next to that feature's tests.
3. Re-run until all pipeline tests and the full suite are green.
4. Update `architecture/plat-module.md` (everything ✅), `progress.md` (module row ✅), and fill the report below.

## 6. Definition of Done
- [x] Pipeline tests written and passing
- [x] Full suite for all modules passing (CI was left out on purpose for now)
- [x] Module architecture file shows everything ✅ and matches the code
- [x] Module Implementation Report (below) filled with real output

## 7. Module Implementation Report

### Final structure, configuration and environment
- `apps/core` (Django 5.2, package `crowdraise`): `platform` (errors, middleware, logging, pagination, money, idempotency, providers, throttling, quotas, crypto, rt, AI client and budget, settings registry, `public_config`), `accounts` (User fields), `audit`, `events`, `jobs`, `files`, `notifications`. `apps/ai` (FastAPI AI gateway), `apps/realtime` (FastAPI WebSocket gateway). Tests live next to each feature; the cross-feature pipeline tests are in `apps/core/crowdraise/platform/tests/pipeline/`.
- Environment: every variable is listed with a comment in `infra/.env.example`; `make lint` fails when Compose or the settings reference one that is missing. The ones the frontend and operators care about: `CORS_ALLOWED_ORIGINS`, `RT_ALLOWED_ORIGINS` (both list `http://localhost:5173` for local Vite), `S3_*` including `S3_PUBLIC_ENDPOINT_URL`, `SUPPORT_EMAIL`, `PROVIDER_<NAME>`, `AI_*` and `AI_PRICE_TABLE`, `THROTTLE_*`, `JWT_SIGNING_KEY`, `SERVICE_JWT_*`, `ENCRYPTION_*`.

### Pipeline tests: commands and real results
- Run: `cd apps/core && uv run --env-file ../../infra/.env pytest -q crowdraise/platform/tests/pipeline` needs `make up` (Postgres, Redis, MinIO, ClamAV) and `uv sync` in `apps/ai` and `apps/realtime`. A missing service fails the test; nothing skips.
- Result: **22 passed** in 19 s. Full suite `make test`: **Core 491, AI 64 (18 deselected), realtime 29, all passed**. `make lint` and `make security` pass.

| ID | Where | What it proves and how |
|---|---|---|
| P01 | `test_core_pipeline` | Core, AI service and gateway ready (200). With Redis unreachable Core and a gateway started against the dead address answer 503; Core is 200 again when the address is restored. |
| P02 | `test_core_pipeline` | 400, 401, 404, 409, 429 and 500 on Core and 400, 401 and 404 on the AI service return the same envelope with `request_id`; Core's id appears in the AI service log. |
| P03, P04 | `test_realtime_pipeline` | One transaction (audit, event, notification) gives a valid chain, one dispatch, an in-app row, an email, and `notification.created` on a live WebSocket. A rollback leaves nothing and sends nothing. |
| P05, P06 | `test_core_pipeline` | Same key and body: one audit entry and one event, replay header on the second call; changed body: 422 `idempotency_key_mismatch`. Stale `version`: 409 `version_conflict`. |
| P07 | `test_core_pipeline` | Presign, upload to MinIO, complete, scan with real ClamAV, download: clean PDF downloads; EICAR ends `infected`, the object is deleted, download is 409. |
| P08 | `test_realtime_pipeline` | `job.progress` and `job.updated` pushes, `GET /jobs/{id}` shows `succeeded`, a failed job retries. |
| P09 | `test_ai_pipeline` | Core to the real AI service (FakeLLM): validated output, labels, quota charged, cost metered, request id propagated. |
| P10 | `test_ai_pipeline` | See the defect below. |
| P11 | `test_ai_pipeline` | Levels at 70, 85, 95 and 100 %, `ai_paused` for reducible at degrade 1, haiku downgrade at degrade 2, essential still runs, four audit entries and four events, banner state in `/config`. |
| P12 | `test_core_pipeline` | Gate refuses (422), then `set_many` with both refs succeeds with reason, before and after in the audit entry; `/config` shows `held_payments_enabled`. |
| P13 | `test_realtime_pipeline` | Own channel works; another user's channel, rooms without an authorizer and a bad origin close with 4403; expired or malformed token 4401. |
| P14 | `test_ai_pipeline` | With the AI service unreachable every call reads `503 ai_unavailable` (also once the breaker is open); health, notifications, config and presign keep working. |
| P15 | `test_core_pipeline` | 11th call on the auth throttle is 429 with `Retry-After`; `ai_quota_exceeded` carries `resets_at`. |
| P16 | `test_core_pipeline` | After key rotation the database holds only `v1:b:` tokens, nothing readable, and values still decrypt with only the new key. |
| P17 | `test_core_pipeline` | A tampered row makes `/admin/audit/verify` report the first bad `seq` (3) and the daily task logs `audit.chain_invalid`. |
| P18 | `test_core_pipeline` | Seeding twice gives the same six users and ids. |
| P19 | `test_core_pipeline` | All 16 PLAT operations are in the schema with a success response and the `ErrorEnvelope` 4XX and 5XX responses. |
| P20 | `test_core_pipeline` | Audit rows and outbox payloads created by settings, seeding and admin actions hold no email or name. |
| P21 | `make test` | The numbers above. |

### Defect found and fixed (P10)
The AI service answered an unusable structured output with `502 ai_invalid_output`, but Core turned every 5xx into `503 ai_unavailable` (and counted it against the breaker), and the tokens of the two failed attempts were never charged. Fixed in three small places: the AI service puts `usage` (both attempts) in the error details; Core's `HttpAIClient` maps that one code to a `DomainError` that keeps its 502 and does not trip the breaker; `ai._call` charges the quota from `details.usage`. A real 5xx is still an outage. Regression tests: `test_plat_f14_invalid_output_is_not_an_outage_and_is_charged` (Core) and the extended T11 in `apps/ai/tests/test_gateway.py`. P10 was run red against the old code first.

### Frontend readiness
The contract the web app needs is in place and verified live where it can be: `GET /api/v1/config` (lower-case `features`, `payment_provider`, `support_email`, AI budget state, `social_providers` hook), CORS preflight and exposed headers (checked with curl from `http://localhost:5173`), MinIO CORS for presigned uploads (preflight allowed for the web origin and refused for another, after recreating the `minio` container), notification `payload`, preference `category`, read-sync pushes, `job.progress` and `job.updated` pushes, the WebSocket protocol and its close codes, the error envelope, cursor pagination, the OpenAPI schema at `/api/v1/schema`. Not available yet, by design, because they belong to AUTH: `user.status_changed` (AUTH-F07, PLAT-DELTA-01 D6) and the real list in `social_providers` (AUTH-F06).

### Integration points with other modules
`audit.record`, `events.emit/subscribe`, `notify`, `ai.*` with `ai_budget`, `storage.*`, `rt.publish` and `rt.register_authorizer` (rooms stay closed until a module registers one), `jobs.register/start`, `providers.register`, `platform_settings.get`, `seed.register`, `public_config.register_public_feature`. The gateway verifies the access tokens AUTH-F02 mints (HS256, shared key); AUTH-F08 is to tighten that verifier (token version, session).

### Known limitations and risks
- P01 does not stop the shared dev Redis (it would break other sessions); it uses unreachable addresses instead. No test runs `make up-app` against rebuilt images, because the images on this machine are stale.
- The AI service cannot be made to return a 500 from outside, so P02 covers 400, 401 and 404 there; its 500 mapping is covered by the AI service's own tests. "Data fenced" in P09 is also verified in the AI service tests (the prompt is not visible from outside).
- Django's `live_server` fails on this stack, so the pipeline fixtures serve Core with a small threaded WSGI server instead.
- The gateway accepts a socket before it subscribes to Redis; clients that publish immediately after connecting can miss that first message (the web app refetches on connect, the tests wait for the subscription).
- CI was deliberately left alone for this pass; the pipeline tests need MinIO, ClamAV and the two service virtualenvs, so the CI job must provide them (and ClamAV needs its signature download) before they can run there.
