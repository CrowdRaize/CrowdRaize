# PLAT-F07: Outbox, domain events and Celery

Module: PLAT (Platform Foundation)   Order: 7 of 19   Size: M
Depends on: PLAT-F04, PLAT-F06   Unlocks: PLAT-F08, PLAT-F12, PLAT-F15, PLAT-F16, PLAT-F20, MATCH-F02, ADVS-F02

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/plat-module.md` and the Implementation Reports of PLAT-F02, PLAT-F04, PLAT-F05 and PLAT-F06. Reuse `BaseModel`, the canonical JSON helper and settings. Do not duplicate them. Do not implement anything outside this file's scope.

## 1. Goal
Let any module announce that something happened ("a contract changed state") without knowing who reacts, and guarantee the announcement is never lost and never sent for a change that rolled back. This is the transactional outbox: events are written in the same DB transaction as the business change, then a Celery worker dispatches them to registered handlers after commit. It also sets up Celery and the single beat scheduler.

## 2. Context From Earlier Work
- PLAT-F04: `BaseModel`. PLAT-F02: settings (`REDIS_URL`), structlog logging with request id contextvar.
- PLAT-F05: `purge_idempotency` command. PLAT-F06: `audit.tasks.verify_chain_daily()` plain function.
- Verify Redis is reachable from tests (Compose). If not, stop and report.

## 3. Requirements

### Functional (spec §5.1 Workers, §6.6)
1. Celery app `config/celery.py`: broker and result backend `REDIS_URL` (db 1 for broker, db 2 for results), `task_acks_late=True`, `task_reject_on_worker_lost=True`, `worker_prefetch_multiplier=1`, JSON serializer only, timezone UTC. `make worker` and `make beat` targets; Compose `app` profile gets `worker` and `beat` services (exactly one `beat` replica).
2. Django app `crowdraise.events`:
   - `OutboxEvent(BaseModel)`: `type` CharField(100) indexed, `payload` JSONField, `dedupe_key` CharField(200) unique, `status` choices `pending, dispatched, failed` default `pending`, `attempts` int default 0, `available_at` DateTimeField default now indexed, `dispatched_at` null, `last_error` TextField blank, `request_id` CharField(128) blank.
   - `HandlerRun(BaseModel)`: `event` FK OutboxEvent, `handler` CharField(200) (dotted path), `status` choices `succeeded, failed`, `attempts` int, `last_error` text. Unique `(event, handler)` — this is the processed marker.
3. API in `crowdraise/events/__init__.py`:
   - `emit(type: str, payload: dict, dedupe_key: str | None = None) -> OutboxEvent`: must be called inside `transaction.atomic()` (raises `RuntimeError("events.emit must run inside a transaction")` otherwise). `dedupe_key` default = `f"{type}:{uuid4()}"`. A second emit with the same `dedupe_key` returns the existing event (no duplicate, `ON CONFLICT DO NOTHING`). Payload must be JSON-serializable with only ids, codes and amounts (call `crowdraise.audit.pii.assert_no_pii(payload)` from PLAT-F06). Registers `transaction.on_commit(lambda: dispatch_event.delay(event_id))`.
   - `subscribe(type: str)` decorator registering a handler function `fn(event: OutboxEvent) -> None`. `type="*"` subscribes to all. Handlers are discovered from each app's `events.py` at Django startup (`AppConfig.ready` autodiscovery).
4. Celery task `events.dispatch_event(event_id)`: loads the event; for each subscribed handler without a `succeeded` `HandlerRun`, runs it inside its own `transaction.atomic()`; on success writes `HandlerRun(succeeded)` in the same transaction as the handler's DB effects (so a crash cannot double-run it). On exception records the failure, increments attempts and re-schedules the event with exponential backoff: delays 10 s, 30 s, 90 s, 270 s, 810 s, 1,800 s, 3,600 s (max 8 attempts total); after the 8th failure marks the `HandlerRun` `failed`, logs ERROR `event.handler_failed` with event id, type, handler, error, and the event `status=failed` if any handler failed permanently. When all handlers succeeded → `status=dispatched`, `dispatched_at=now`.
5. Safety-net beat task `events.dispatch_pending` every 30 s: picks `pending` events with `available_at <= now` older than 60 s (lost on_commit hooks, worker crash) using `SELECT ... FOR UPDATE SKIP LOCKED LIMIT 100` and dispatches them.
6. Request id propagation: `emit` stores the current request id; the dispatcher binds it into structlog context while running handlers.
7. Test helper `events.testing.drain()` runs all pending events and their handlers synchronously in the test process (loops until no pending events remain, max 50 rounds to prevent infinite loops; raises if exceeded). Tests do **not** set `CELERY_TASK_ALWAYS_EAGER=True` globally; ordering tests use `drain()`.
8. Beat schedule in `config/celery.py`: `events.dispatch_pending` (30 s), `platform.purge_idempotency` (daily 02:30 UTC, wraps the PLAT-F05 command), `audit.verify_chain_daily` (daily 03:00 UTC, wraps the PLAT-F06 function).

### Business and validation rules
- Emit is a no-op if the transaction rolls back (module rule).
- Each handler runs at most once successfully per event (module rule 4).
- Handlers must be idempotent anyway (they can be retried after a failure that happened before commit).
- Event type format `<noun>.<past_verb>` (validated: `^[a-z_]+(\.[a-z_]+)+$`, else `ValueError`).

### Non-functional
- Dispatch latency p95 < 2 s after commit under normal load.
- A crashed worker loses no event (acks late + safety-net task).

### Out of scope
- Notifications fan-out (PLAT-F16 subscribes to events). Real-time publishing (PLAT-F15). Job model (PLAT-F08).

## 4. Design
- **Transactional outbox + on_commit kick + safety net**: durable and fast. Rejected: Django signals (lost on rollback, synchronous); publishing to Redis directly inside the transaction (published even if rollback).
- **Per-handler markers** allow partial success: one failing handler does not re-run the others.
- Example:
```python
with transaction.atomic():
    contract.save()
    events.emit("contract.state_changed", {"contract_id": str(contract.id), "from": "DRAFT", "to": "PENDING_SIGNATURES"}, dedupe_key=f"contract:{contract.id}:v{contract.version}")

@events.subscribe("contract.state_changed")
def on_contract_changed(event): ...
```

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant S as Service
  participant DB as Postgres
  participant W as Celery worker
  participant H as Handler(s)
  S->>DB: BEGIN; business change; INSERT outbox_event
  S->>DB: COMMIT
  DB-->>W: on_commit → dispatch_event.delay(id)
  W->>H: run handler in own transaction
  H->>DB: effects + HandlerRun(succeeded)
  W->>DB: event dispatched
  Note over W: failure → backoff retry, max 8
```

```mermaid
stateDiagram-v2
  [*] --> pending: emit (committed)
  pending --> dispatched: all handlers succeeded
  pending --> pending: handler failed, retry scheduled
  pending --> failed: a handler failed 8 times
```

```mermaid
erDiagram
  OUTBOX_EVENT ||--o{ HANDLER_RUN : "processed by"
  OUTBOX_EVENT {
    uuid id PK
    string type
    jsonb payload
    string dedupe_key UK
    string status
    int attempts
    datetime available_at
  }
  HANDLER_RUN {
    uuid id PK
    uuid event_id FK
    string handler
    string status
  }
```

## 6. Implementation Steps
1. Add `celery[redis]` 5.5; create `config/celery.py` and load it in `config/__init__.py`.
2. Create app `crowdraise.events` with models and migration.
3. Implement registry (`subscribe`, autodiscovery), `emit`, PII guard reuse, type validation.
4. Implement `dispatch_event`, backoff, `HandlerRun` markers, final status logic.
5. Implement `dispatch_pending` with `SKIP LOCKED`.
6. Implement `testing.drain()`.
7. Add beat schedule entries and Celery wrappers for the PLAT-F05/F06 jobs.
8. Add `worker`/`beat` to Compose `app` profile and Makefile targets.
9. Write tests; run `make test-core`, `make lint`.

## 7. Test Plan (the Implementer must write and run these)

| ID | Scenario | Input | Expected result | Type |
|---|---|---|---|---|
| T01 | Emit and dispatch | Emit in atomic block; `drain()` | Handler called once with the event; event `dispatched` | integration |
| T02 | Rollback | Emit then raise inside atomic | No `OutboxEvent` row; handler never called | integration |
| T03 | Emit outside transaction | Call `emit` in autocommit | `RuntimeError` | negative |
| T04 | Dedupe key | Emit twice with same key | One row; handler runs once | unit |
| T05 | Multiple handlers | 2 handlers on one type, 1 on `*` | All three run once each | unit |
| T06 | Partial failure | Handler A ok, handler B raises once then ok | A runs once total; B runs twice; event `dispatched` | integration |
| T07 | Permanent failure | Handler raises always | 8 attempts with the backoff schedule (assert computed `available_at` deltas); `HandlerRun failed`; event `failed`; ERROR log `event.handler_failed` | negative |
| T08 | Handler effects atomic with marker | Handler writes a row then raises | Row rolled back; no `succeeded` marker | edge |
| T09 | Safety net | Insert pending event older than 60 s without on_commit; run `dispatch_pending` | Event dispatched | integration |
| T10 | Concurrent safety nets | Two `dispatch_pending` calls in parallel threads | Each event dispatched exactly once | integration |
| T11 | Bad type | `emit("ContractChanged", {})` | `ValueError` | negative |
| T12 | PII in payload | `emit("x.y", {"email":"a@b.com"})` | `ValueError` | security |
| T13 | Request id carried | Emit during a request with `X-Request-ID: rid12345` | Handler log lines include `request_id=rid12345` | unit |
| T14 | drain loop guard | Handler that emits a new event every time | `drain()` raises after 50 rounds | edge |
| T15 | Beat schedule | Inspect `app.conf.beat_schedule` | Three entries with the specified schedules | unit |
| T16 | Real worker smoke | Start a Celery worker in a subprocess against Compose Redis; emit; wait ≤10 s | Handler side effect visible | integration |
| T17 | Regression | Earlier PLAT tests | All pass | integration |

## 8. Definition of Done
- [ ] All tests in Section 7 written and passing
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/plat-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report

### Files created/modified
- `apps/core/config/celery.py`, `config/__init__.py`: Celery app (`celery_app`), beat schedule with the three entries. `config/settings.py`: `crowdraise.events` installed; `CELERY_*` settings (broker Redis db 1, results db 2, acks late, reject on worker lost, prefetch 1, JSON only, UTC).
- `apps/core/crowdraise/events/`: `__init__.py` (`emit`, `subscribe`), `registry.py`, `models.py` + `migrations/0001_initial.py` (`OutboxEvent`, `HandlerRun`), `services.py` (emit, dispatch engine), `tasks.py`, `testing.py` (`drain`), `apps.py` (autodiscovers `events.py` in `ready()`), tests (`test_events.py`, `conftest.py`, `urls.py`).
- `crowdraise/platform/tasks.py` (`platform.purge_idempotency`), `crowdraise/audit/tasks.py` (`audit.verify_chain_daily` Celery wrapper), `crowdraise/platform/middleware.py` (`request_id_context`), `crowdraise/platform/tests/testapp/events.py` (handler for the real-worker test), `crowdraise/conftest.py` (tests use an in-memory broker).
- `Makefile` (`worker`, `beat`; `up-app` also starts them), `infra/docker-compose.yml` (shared `x-core-env`, `worker` with a ping health check, `beat` x1 with no health check), `infra/.env.example` (optional `CELERY_DEFAULT_QUEUE`), `pyproject.toml`/`uv.lock` (`celery[redis]`, dev `celery-types`).

### Public interface as built
- `events.emit(type, payload, dedupe_key=None) -> OutboxEvent`; `RuntimeError` outside a transaction; `ValueError` for a bad type (`^[a-z_]+(\.[a-z_]+)+$`, so no digits), non-JSON payload or PII.
- `@events.subscribe("noun.verb" | "*")`; handler `fn(event)`; one `HandlerRun` marker per (event, handler).
- Retries: delays 10, 30, 90, 270, 810, 1800, 3600 s; 8 attempts; then `HandlerRun.failed`, ERROR `event.handler_failed`, event `failed`.

### Deviations
1. **Whole dispatch runs under one row lock** (`SELECT ... FOR UPDATE SKIP LOCKED` on the event), with each handler in a nested `atomic()`. A handler's effects and its marker still commit together; the lock makes both the on_commit task and the safety net exactly-once. A hard crash mid-event rolls back all handlers of that round together with their markers.
2. **`HandlerRun.failed` doubles as "will retry".** There are only two statuses, so a failed handler with `attempts < 8` is retried and one with `attempts = 8` is permanent.
3. Celery resolved to **5.7.0** (`>=5.5`), not 5.5.
4. **`CELERY_DEFAULT_QUEUE`** (optional env var) exists so the real-worker test can use a private queue; a Compose worker on the shared queue would otherwise take its message.
5. Dedupe uses `bulk_create(ignore_conflicts=True)` (Postgres `ON CONFLICT DO NOTHING`).

### Tests
- `cd apps/core && uv run --env-file ../../infra/.env pytest -q` -> **150 passed** (26 new). `make test` -> Core 150, AI 2, realtime 2. `make lint` and `make security` exit 0; bandit clean.
- T16 starts a real `celery worker` subprocess against Compose Redis and the test database; the event was dispatched within the 30 s limit.
- Live check with `make up-app` (real containers): `worker` healthy, `beat` logged `Sending due task events-dispatch-pending` every 30 s, and an emitted event went from `pending` to `dispatched` in **0.11 s**.

### Notes for the next engineer
- Put handlers in `<app>/events.py`; they must be idempotent and must not call external services inside the outbox transaction without care (they run under the event lock).
- Event payloads carry ids, codes and amounts only. Use a `dedupe_key` derived from the business change (`contract:<id>:v<version>`).
- In tests use `events.testing.drain()`; `on_commit` hooks do not fire inside pytest-django's test transaction, and the broker is in-memory.
- `make up-app` needs `manage.py migrate` against the dev database before the worker can dispatch.
- Run exactly one beat.

### Known limitations and follow-ups
- Event rows are never purged (no retention rule in the spec).
- The worker container's health check is a Celery ping (about 1 s of CPU per run, every 15 s).
