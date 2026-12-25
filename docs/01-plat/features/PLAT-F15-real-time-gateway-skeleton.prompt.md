# PLAT-F15: Real-time gateway skeleton

Module: PLAT (Platform Foundation)   Order: 15 of 19   Size: M
Depends on: PLAT-F13, PLAT-F07, PLAT-F08   Unlocks: PLAT-F16, AUTH-F08, CNTR-F02

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/plat-module.md` and the Implementation Reports of PLAT-F07, PLAT-F08 and PLAT-F13. Reuse the copied `service_jwt.py` pattern, Core `ServiceJWTAuthentication` + `IsService`, `events`, and the `jobs.on_progress` hook. Do not duplicate them. Do not implement anything outside this file's scope.

## 1. Goal
Deal-room chat, private agent streams, dashboard updates, contract state pushes and job progress all need server-to-client push. This feature builds the FastAPI WebSocket gateway that authenticates each connection, asks Core whether the user may subscribe to the requested channel, and relays messages that Core publishes on Redis Pub/Sub (spec §5.1, §5.3, CI-1, PER-1). It also gives Core the `rt.publish` helper and the authorizer registry later modules plug into.

## 2. Context From Earlier Work
- PLAT-F13: service JWT key ring and `service_jwt.mint/verify` (copy into `apps/realtime/app/service_jwt.py` with the same test vectors); Core `ServiceJWTAuthentication` (allowed iss `realtime`, `ai`; aud `core`) and `IsService`.
- PLAT-F07: Core `transaction.on_commit` patterns, Celery, events.
- PLAT-F08: `jobs.on_progress(job)` no-op hook; events `job.succeeded`, `job.failed`.
- PLAT-F03: `apps/realtime/app/main.py` with `/health/live`, gateway Dockerfile, CI job `test-rt` with Redis.
- User access tokens do not exist yet (AUTH-F08). Until then the gateway accepts user tokens signed HS256 with `JWT_SIGNING_KEY` and claims `sub` (user UUID), `typ="access"`, `exp`. AUTH-F08 replaces only the verification function.

## 3. Requirements

### Functional (spec §5.1, §5.3, CI-1, PER-1)
1. **Channels** (names fixed in `02-implementer-instructions.md` §5.10): `user:{id}`, `dashboard:{user_id}`, `room:{deal_id}`, `room:{deal_id}:party:{founder|investor}`, `contract:{id}`, `progress:{startup_id}`. Channel name regex `^[a-z]+:[0-9a-f-]{36}(:party:(founder|investor))?$`; anything else → close 4400.
2. **Core publish helper** `crowdraise/platform/rt.py`: `rt.publish(channel: str, type: str, data: dict) -> None`. Validates the channel name; builds message `{"channel", "type", "data", "ts"}` (`ts` ISO-8601 UTC); publishes JSON to Redis channel `rt:<channel>` **after commit** (`transaction.on_commit`; immediately when not in a transaction). `type` follows `<noun>.<past_verb>` or `<noun>.<noun>` (regex `^[a-z_]+(\.[a-z_]+)+$`). Payload size limit 64 KB (larger → `ValueError`). Redis failure is logged at ERROR (`rt.publish_failed`) and swallowed — real-time is best effort; durable state lives in the DB.
3. **Core authorizer registry**: `rt.register_authorizer(prefix: str, fn: Callable[[UUID, str], bool])`, prefixes `user`, `dashboard`, `room`, `contract`, `progress`. Built-in authorizers registered here: `user` (allowed only when the channel id equals the user id) and `dashboard` (same rule). Others are registered by later modules (NEGO, CNTR, DASH); an unregistered prefix → denied.
4. **Core internal endpoint** `POST /internal/rt/authorize` (service JWT, iss `realtime`) body `{"user_id": "<uuid>", "channel": "<name>"}` → `200 {"allowed": true|false}`. Also denied when the user does not exist or `status` is `suspended` or `deactivated`. Never 404 for unknown resources (always `allowed:false`).
5. **Gateway** (`apps/realtime/app/`): FastAPI app factory, structlog (`service="realtime"`), config via pydantic-settings, `/health/live`, `/health/ready` (Redis `PING`, 503 on failure).
   - `WS /ws/{channel}`:
     1. Check `Origin` against `RT_ALLOWED_ORIGINS` (comma list, exact match). Missing or not allowed → accept then close **4403**.
     2. Read `Sec-WebSocket-Protocol: bearer, <token>`; verify the user token (HS256 `JWT_SIGNING_KEY`, `typ="access"`, not expired). Bad or missing → close **4401**. The server accepts with subprotocol `bearer` selected.
     3. Validate the channel name → close **4400** if invalid.
     4. Call Core `POST /internal/rt/authorize` with a service JWT (`iss=realtime`, `aud=core`, ttl 60 s), timeout 3 s. `allowed:false` → close **4403**. Core unreachable/timeout → close **1013** (try again later).
     5. Subscribe to Redis `rt:<channel>` and forward each message text unchanged to the socket.
   - Heartbeat: server sends `{"type":"ping","ts":...}` every 25 s; client must answer `{"type":"pong"}`; no pong for 60 s → close **4408**. Other client messages are ignored in this feature (later modules may add handlers via `register_client_handler(type, fn)`; provide the registry, empty).
   - Token expiry: schedule a close **4401** at the token's `exp`.
   - Per-user connection cap `RT_MAX_CONNECTIONS_PER_USER` (default 20, in-process count) → close **4429**.
   - Slow consumers: per-connection send queue of 100 messages; overflow → close **1013**.
   - Graceful shutdown closes sockets with **1001**.
6. **Job progress push** (wires PLAT-F08's hook): `jobs.on_progress(job)` publishes `rt.publish(f"user:{job.owner_id}", "job.progress", {"job_id","kind","status","progress_pct"})`; a handler subscribed to `job.succeeded` / `job.failed` publishes `job.updated` with the final status. The frontend then refetches `GET /jobs/{id}`.
7. Env vars: `RT_ALLOWED_ORIGINS`, `JWT_SIGNING_KEY` (shared with Core; AUTH uses it later), `CORE_INTERNAL_URL` (gateway → Core), `RT_MAX_CONNECTIONS_PER_USER`, `REDIS_URL`. Add to `.env.example`; gateway added to the Compose `app` profile on port 8002.

### Business and validation rules
- Reject connections with a disallowed Origin (4403) or bad token (4401) (module plan).
- `user:{id}` is allowed only for that user.
- Unknown prefix → denied.
- Heartbeat ping every 25 s; idle close after 60 s without pong.
- Message shape `{"channel","type","data","ts"}` everywhere.

### Non-functional
- PER-1: message delivery Core publish → client ≤ 1 s p95 locally (measure with 100 messages; report numbers).
- The gateway is stateless apart from in-memory connections; any instance can serve any channel (Redis fan-out).

### Out of scope
- Chat history replay (NEGO), real authorizers for rooms/contracts/dashboards (later modules), AUTH token verification (AUTH-F08), notification pushes (PLAT-F16 uses `rt.publish`).

## 4. Design
- **One socket per channel** keeps authorization simple and matches spec §5.3 ("authorizes subscription per channel via Core"). Rejected: a multiplexed socket with subscribe messages (more protocol, more edge cases; may be revisited if clients need many channels).
- **Token in subprotocol**, not the URL, so it is not logged by proxies (spec §5.3 [A]).
- **Publish after commit** so clients never see state that rolled back.
- Example message:
```json
{"channel":"user:9c1e...","type":"job.progress","data":{"job_id":"7b0e...","kind":"pitch.generate_artifacts","status":"running","progress_pct":40},"ts":"2026-12-02T10:00:01Z"}
```

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant C as Client
  participant G as RT gateway
  participant CORE as Core /internal/rt/authorize
  participant R as Redis Pub/Sub
  participant S as Core service
  C->>G: WS /ws/user:{id} (Origin, bearer token)
  G->>G: origin check, verify token, channel regex
  G->>CORE: authorize(user_id, channel) [service JWT]
  CORE-->>G: {allowed}
  G->>R: SUBSCRIBE rt:user:{id}
  S->>R: rt.publish after commit
  R-->>G: message
  G-->>C: {channel,type,data,ts}
  loop every 25 s
    G-->>C: ping
    C-->>G: pong
  end
```

```mermaid
stateDiagram-v2
  [*] --> handshake
  handshake --> closed_4403: bad origin / not authorized
  handshake --> closed_4401: bad token
  handshake --> closed_4400: bad channel
  handshake --> subscribed: authorized
  subscribed --> closed_4408: no pong 60 s
  subscribed --> closed_4401: token expired
  subscribed --> closed_1013: slow consumer / Core down at handshake
  subscribed --> [*]: client closes
```

```mermaid
flowchart LR
  F13[PLAT-F13 service JWT ✅] --> GW[RT gateway]
  GW --> AZ["/internal/rt/authorize"]
  AZ --> REGA[rt authorizer registry: user, dashboard built in]
  PUB[rt.publish after commit] --> RD[(Redis rt:*)]
  RD --> GW
  F08[PLAT-F08 jobs hook ✅] --> PUB
  NEGO[NEGO/CNTR/DASH authorizers] -.later.-> REGA
```

## 6. Implementation Steps
1. Core: implement `rt.py` (`publish`, channel/type validation, authorizer registry with `user` and `dashboard`), `/internal/rt/authorize` view, job hook wiring (`jobs.on_progress`, handlers for `job.succeeded`/`job.failed` in `jobs/events.py`).
2. Gateway: add `redis` (asyncio), `PyJWT`, `httpx`, `websockets` deps; copy `service_jwt.py`; implement config, logging, health, user-token verifier (replaceable function `verify_user_token`), Core authorize client.
3. Implement the WS endpoint with origin check, auth, authorization, Redis subscription, heartbeat, expiry close, connection cap, send queue, shutdown.
4. Update `.env.example` and Compose.
5. Write tests: gateway with `httpx`/Starlette `TestClient` websockets and a fake Core (respx or a stub ASGI app); Core tests for publish/authorize; an end-to-end test with real Redis.
6. Run `make test-rt`, `make test-core`, `make lint`.

## 7. Test Plan (the Implementer must write and run these)

| ID | Scenario | Input | Expected result | Type |
|---|---|---|---|---|
| T01 | Happy path | Valid origin + token, `user:<own id>`, Core allows | Connected; a Redis publish on `rt:user:<id>` arrives at the client unchanged | integration |
| T02 | Bad origin | Origin `https://evil.example` | Close 4403 | security |
| T03 | Missing token | No subprotocol | Close 4401 | security |
| T04 | Expired token | exp in the past | Close 4401 | security |
| T05 | Bad channel | `/ws/user:not-a-uuid` | Close 4400 | negative |
| T06 | Not authorized | Core returns `allowed:false` | Close 4403 | security |
| T07 | Core down | Core stub times out | Close 1013 | negative |
| T08 | Core authorize rules | `user:<own>` allowed; `user:<other>` denied; `room:<id>` (no authorizer) denied; suspended user denied | As stated | security |
| T09 | Internal endpoint auth | Call `/internal/rt/authorize` with a user token or iss `core` | 401 | security |
| T10 | Heartbeat | No pong for 60 s (fast clock/config override for tests) | Close 4408; with pongs stays open | edge |
| T11 | Token expiry while open | Token exp in 2 s | Close 4401 after expiry | edge |
| T12 | Connection cap | 21st connection for one user (cap 20) | Close 4429 | edge |
| T13 | Publish after commit | `rt.publish` inside a transaction that rolls back | Nothing published; on commit → published once | integration |
| T14 | Publish validation | Bad channel, bad type, 70 KB payload | `ValueError` each | negative |
| T15 | Redis down on publish | Closed Redis port | No exception; ERROR log `rt.publish_failed` | edge |
| T16 | Job progress push | `jobs.progress(job, 40)` | Message `job.progress` on `user:<owner>` | integration |
| T17 | Job finished push | Job succeeds | `job.updated` with status `succeeded` | integration |
| T18 | Latency | 100 messages published | p95 ≤ 1 s, numbers reported | integration |
| T19 | Gateway readiness | Redis stopped | `/health/ready` 503 | negative |
| T20 | Regression | Earlier PLAT tests | All pass | integration |

## 8. Definition of Done
- [ ] All tests in Section 7 written and passing
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/plat-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report
**Files created/modified**
- Core: `crowdraise/platform/rt.py` (`publish`, `register_authorizer`, `authorize`, built-in `user`/`dashboard` rules), `platform/internal.py` + `urls.py` (`POST /internal/rt/authorize`), `jobs/services.py` (`on_progress` now publishes `job.progress`), `jobs/events.py` (new: `job.succeeded|failed` -> `job.updated`), `platform/tests/test_rt.py` (17 tests).
- Gateway `apps/realtime/app/`: `main.py` (`create_app`, health), `ws.py` (WebSocket endpoint, `Session`, `Hub`, `register_client_handler`), `config.py`, `user_token.py` (`verify_user_token`, the function AUTH-F08 replaces), `core_client.py`, `service_jwt.py` (byte-identical copy), `logging.py`; tests `tests/{conftest,test_gateway,test_health}.py` (29 tests, real Redis, stubbed Core).
- Infra: gateway `Dockerfile` now runs `create_app` as a factory; compose realtime env; `.env.example` (`RT_ALLOWED_ORIGINS`, `RT_MAX_CONNECTIONS_PER_USER`, `JWT_SIGNING_KEY`); realtime deps (httpx, pyjwt, redis, pydantic-settings, structlog).

**Public interface as built**
- `rt.publish(channel, type, data)`: validates, publishes JSON `{"channel","type","data","ts"}` to Redis `rt:<channel>` after commit; Redis errors are logged as `rt.publish_failed` and swallowed. `rt.register_authorizer(prefix, fn(user_id, channel) -> bool)`.
- `POST /internal/rt/authorize` (service JWT, iss `realtime` only; iss `ai` gets 403, iss `core` 401) -> `{"allowed": bool}`.
- `WS /ws/{channel}` as specified; close codes 4400/4401/4403/4408/4429/1013/1001. Every refusal accepts the handshake first, then closes.

**Tests (real results)**
- `make test`: Core 296 passed, AI 64 passed (18 live deselected), realtime 29 passed. `make lint` clean (ruff, mypy strict). `make security`: no findings.
- T18 latency (100 messages, real Redis, in-process gateway and test client on one machine): p50 0.5 ms, p95 0.7 ms (limit 1 s). This measures the Redis -> gateway -> socket leg, not Core's own publish cost or a network hop.

**Deviations and notes**
- T01 is tested at the gateway with a Redis publisher and a stubbed Core, and at Core with a Redis listener; there is no single test that runs real Core and the real gateway together.
- Graceful shutdown (1001) is covered by a unit test of the lifespan hook with fake sockets, not by a live uvicorn shutdown. Uvicorn itself closes sockets with 1012 on SIGTERM before the lifespan hook runs, so the 1001 code may not reach clients in practice.
- Each connection opens its own Redis subscription. A shared subscriber would scale better; fine for a skeleton.
- A message in the 100-message send queue overflow closes with 1013 (tested with a stuck sender).

**Known limitations**
- Connection counts are per process (spec: in-process count).
- Only `user` and `dashboard` authorizers exist; room, contract and progress channels are denied until NEGO, CNTR and DASH register theirs.
