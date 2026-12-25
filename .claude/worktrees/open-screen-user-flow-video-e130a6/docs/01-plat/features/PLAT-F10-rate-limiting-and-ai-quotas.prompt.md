# PLAT-F10: Rate limiting and AI quotas

Module: PLAT (Platform Foundation)   Order: 10 of 19   Size: S
Depends on: PLAT-F02   Unlocks: PLAT-F12, PLAT-F14, AUTH-F01

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/plat-module.md` and the Implementation Report of PLAT-F02. Reuse the `Throttled` → `429 rate_limited` mapping, settings and `DomainError`. Do not duplicate them. Do not implement anything outside this file's scope.

## 1. Goal
Protect the platform from abuse and runaway AI cost: per-IP and per-user request limits on auth, AI, upload and payment endpoints, and a per-user daily AI token quota that every AI call checks before running and charges after (spec §6.2).

## 2. Context From Earlier Work
- PLAT-F02: exception mapping `Throttled` → `429 rate_limited` with `details.retry_after` and `Retry-After`; settings (`REDIS_URL`).
- PLAT-F04: `User`.
- Verify the `Throttled` mapping test from PLAT-F02 passes. If not, stop and report.

## 3. Requirements

### Functional (spec §6.2)
1. Django cache `default` backed by Redis (`django.core.cache.backends.redis.RedisCache`, `REDIS_URL` db 3) used by DRF throttles.
2. Throttle classes in `crowdraise/platform/throttling.py`, each a `SimpleRateThrottle` with a fixed `scope`:

   | Class | Key | Default rate | Setting |
   |---|---|---|---|
   | `AuthIPThrottle` | client IP | 10/min | `THROTTLE_AUTH_IP` |
   | `AIUserThrottle` | user id (IP if anonymous) | 30/min | `THROTTLE_AI_USER` |
   | `UploadUserThrottle` | user id | 20/hour | `THROTTLE_UPLOAD_USER` |
   | `PaymentUserThrottle` | user id | 20/hour | `THROTTLE_PAYMENT_USER` |
   | `GlobalUserThrottle` | user id or IP | 600/min | `THROTTLE_GLOBAL` (default for all views) |

   Rates read from env with those defaults. Client IP from `REMOTE_ADDR`, or the first entry of `X-Forwarded-For` only when `TRUSTED_PROXY_COUNT >= 1` (env, default 0) — take the entry at index `-TRUSTED_PROXY_COUNT` (see the rule under Section 7).
   Views opt in with `throttle_classes = [AuthIPThrottle, GlobalUserThrottle]` etc. Later modules' feature files name which class to use.
3. AI token quota (`crowdraise/platform/ai_quota.py`):
   - `check(user_id) -> None`: raises `AIQuotaExceeded` (`DomainError` code `ai_quota_exceeded`, status 429, message `"You have reached today's AI usage limit. It resets at midnight UTC."`, `details={"limit": <int>, "used": <int>, "resets_at": "<ISO UTC>"}`) when `used >= limit`.
   - `charge(user_id, tokens: int) -> int`: atomically `INCRBY` Redis key `ai_quota:{user_id}:{YYYYMMDD}` (UTC) with expiry 48 h; returns the new total. Negative tokens → `ValueError`.
   - `usage(user_id) -> {"limit","used","resets_at"}`.
   - Limit from `AI_DAILY_TOKEN_QUOTA` (env, default 200000). A per-user override hook `ai_quota.register_limit_resolver(fn)` (default returns the env limit) for later admin tuning.
   - System actions (no user, e.g. background summarisation) pass `user_id=None` and skip the quota.
   - If Redis is down: `check` allows the call and logs WARNING `ai_quota.unavailable` (fail open for availability; the AI budget in PLAT-F21 is the hard cost cap); `charge` logs and drops.
4. `GET /api/v1/me/ai-usage` is **not** in this feature (AUTH-F06 owns `/me`); expose `usage()` only.

### Business and validation rules
- Defaults: auth 10/min/IP, ai 30/min/user, upload 20/hour/user, payment 20/hour/user (module plan).
- AI quota default 200,000 tokens/user/day, resets at 00:00 UTC.
- 429 responses always carry `Retry-After`.

### Non-functional
- Throttle checks add < 3 ms (one Redis round-trip).

### Out of scope
- Applying throttles to real endpoints (each later feature does it). AI budget metering (PLAT-F21). Charging tokens from LLM responses (PLAT-F14 calls `charge`).

## 4. Design
- **DRF throttles on Redis cache** (standard, shared across workers). Rejected: Nginx-only limits (no per-user identity); django-ratelimit (second mechanism).
- **Quota in Redis with daily keys**: O(1), auto-expiring; DB persistence not needed because PLAT-F21 records spend durably.
- Example:
```json
429 {"error":{"code":"ai_quota_exceeded","message":"You have reached today's AI usage limit. It resets at midnight UTC.","details":{"limit":200000,"used":200350,"resets_at":"2026-12-03T00:00:00Z"},"request_id":"..."}}
```

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant C as Client
  participant T as Throttle
  participant R as Redis
  participant V as AI view
  participant Q as ai_quota
  C->>T: request
  T->>R: incr window counter
  alt over limit
    T-->>C: 429 rate_limited + Retry-After
  else ok
    T->>V: continue
    V->>Q: check(user)
    Q->>R: GET ai_quota:user:day
    Q-->>V: ok / 429 ai_quota_exceeded
    V->>Q: charge(user, tokens) after the LLM call
  end
```

```mermaid
flowchart LR
  F02[PLAT-F02 errors ✅] --> TH[Throttle classes]
  TH --> RC[(Redis cache db 3)]
  AQ[ai_quota check/charge/usage] --> RC
  AQ -.used by.-> F14[PLAT-F14 LLM client]
```

## 6. Implementation Steps
1. Configure the Redis cache and DRF `DEFAULT_THROTTLE_CLASSES = [GlobalUserThrottle]` with rates from env.
2. Implement the throttle classes and the trusted-proxy IP helper.
3. Implement `ai_quota` with `check`, `charge`, `usage`, resolver hook and fail-open behaviour.
4. Add env variables to settings and `.env.example`.
5. Write tests with test-only views per throttle class; run `make test-core`, `make lint`.

## 7. Test Plan (the Implementer must write and run these)

| ID | Scenario | Input | Expected result | Type |
|---|---|---|---|---|
| T01 | Auth IP limit | 11 requests/min from one IP to an `AuthIPThrottle` view | 10 × 200, 11th 429 `rate_limited`, `Retry-After` > 0 | integration |
| T02 | Separate IPs | 10 from IP A, 10 from IP B | All 200 | unit |
| T03 | AI user limit | 31 calls/min by one user | 31st → 429 | integration |
| T04 | Upload and payment hourly | 21 calls in an hour (time-machine within the hour) | 21st → 429; after 1 h window, allowed | edge |
| T05 | Env override | `THROTTLE_AUTH_IP=2/min` | 3rd request 429 | unit |
| T06 | XFF ignored by default | `X-Forwarded-For: 1.2.3.4`, `TRUSTED_PROXY_COUNT=0` | Keyed on `REMOTE_ADDR` | security |
| T07 | XFF trusted | `TRUSTED_PROXY_COUNT=1`, `X-Forwarded-For: 9.9.9.9, 10.0.0.1` | Keyed on `10.0.0.1` (entry at index -1; `9.9.9.9` was client-supplied and is ignored) | security |
| T08 | Quota under limit | `charge(u, 1000)`, `check(u)` | No error; `usage` used=1000 | unit |
| T09 | Quota exceeded | `charge(u, 200000)`; `check(u)` | `AIQuotaExceeded`, details limit/used/resets_at (next UTC midnight) | negative |
| T10 | Daily reset | Exceed today; travel to next UTC day | `check` passes | edge |
| T11 | Negative charge | `charge(u, -5)` | `ValueError` | negative |
| T12 | Redis down | Point quota client at a closed port | `check` passes and logs `ai_quota.unavailable` | edge |
| T13 | System calls | `check(None)` | No error, no Redis call | unit |
| T14 | Concurrent charges | 20 threads charge 10 tokens | Total 200 | integration |
| T15 | Regression | Earlier PLAT tests | All pass | integration |

Rule behind T07: each trusted proxy appends the address it received the request from, so with N trusted proxies the real client is the entry at index `-N`; anything to the left of it can be forged by the client.

## 8. Definition of Done
- [ ] All tests in Section 7 written and passing
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/plat-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report

### Files created/modified
- `apps/core/crowdraise/platform/throttling.py`: `client_ip`, `AuthIPThrottle`, `AIUserThrottle`, `UploadUserThrottle`, `PaymentUserThrottle`, `GlobalUserThrottle` (DRF `SimpleRateThrottle` on the Redis cache).
- `apps/core/crowdraise/platform/ai_quota.py`: `check`, `charge`, `usage`, `register_limit_resolver`, `AIQuotaExceeded`.
- `apps/core/config/settings.py`: `CACHES["default"]` (Redis db 3), `AI_QUOTA_REDIS_URL`, `THROTTLE_*`, `TRUSTED_PROXY_COUNT`, `AI_DAILY_TOKEN_QUOTA`, `DEFAULT_THROTTLE_CLASSES = [GlobalUserThrottle]`. `infra/.env.example`: the same variables.
- Tests: `crowdraise/platform/tests/test_throttling.py` (20), test views in `tests/urls.py`; `crowdraise/conftest.py` autouse fixture that empties Redis db 3 around every test.

### Public interface as built
- Throttles: `throttle_classes = [AuthIPThrottle, GlobalUserThrottle]` etc. Rates come from settings on every request (`THROTTLE_AUTH_IP=10/min`, `THROTTLE_AI_USER=30/min`, `THROTTLE_UPLOAD_USER=20/hour`, `THROTTLE_PAYMENT_USER=20/hour`, `THROTTLE_GLOBAL=600/min`). A view that sets its own `throttle_classes` replaces the default, so list `GlobalUserThrottle` too if you want it.
- `client_ip(request)`: `REMOTE_ADDR`, or with `TRUSTED_PROXY_COUNT=N>=1` the `X-Forwarded-For` entry at index `-N` (fewer entries than N: `REMOTE_ADDR`).
- `ai_quota.check(user_id|None)`, `charge(user_id|None, tokens) -> total`, `usage(user_id) -> {limit, used, resets_at}`, `register_limit_resolver(fn)`. Key `ai_quota:{user_id}:{YYYYMMDD}` (UTC) on Redis db 3, INCRBY + EXPIRE 48 h in one transaction.
- 429 `rate_limited` (F02 mapping, `Retry-After` always set) and 429 `ai_quota_exceeded` with `details {limit, used, resets_at}`.

### Deviations
1. **Throttles fail open** when Redis is unreachable (WARNING `throttle.unavailable`). The spec only says this for the quota; with a global default throttle a Redis outage would otherwise take every API view down.
2. Anonymous callers of the user-keyed throttles (AI, upload, payment, global) are keyed on their IP; the spec names this only for AI and global.
3. `charge` raises `TypeError` for a non-int (and for a bool) as well as `ValueError` for a negative value.
4. `throttling.py` imports `APIView` only for type checking: DRF reads `DEFAULT_THROTTLE_CLASSES` while defining `APIView`, so a runtime import would be circular.

### Tests
- `cd apps/core && uv run --env-file ../../infra/.env pytest -q` -> **209 passed** (20 new). `make test` -> Core 209, AI 2, realtime 2. `make lint` and `make security` exit 0.
- A throttle check measured 0.29 ms (Redis read and write, local Redis), under the 3 ms target.

### Notes for the next engineer
- Auth endpoints: `[AuthIPThrottle, GlobalUserThrottle]`; AI endpoints: `[AIUserThrottle, GlobalUserThrottle]` plus `ai_quota.check` before and `ai_quota.charge` after the LLM call.
- Behind a reverse proxy set `TRUSTED_PROXY_COUNT` to the number of proxies, otherwise every client shares the proxy's address and one global bucket.
- Tests: Redis db 3 is emptied around every test; use `time_machine.travel(..., tick=False)` for window and day-rollover tests.
- Run `manage.py` and the tests with Redis up, or the limits are silently off (see fail-open above).

### Known limitations and follow-ups
- DRF's fixed-history window is per cache key and not atomic: two simultaneous requests can both pass at the limit boundary by one.
- The quota is not durable (Redis only); PLAT-F21 is the durable cost record.
- `GET /api/v1/me/ai-usage` is left to AUTH-F06 as specified.
