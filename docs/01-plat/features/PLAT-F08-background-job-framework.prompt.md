# PLAT-F08: Background job framework

Module: PLAT (Platform Foundation)   Order: 8 of 19   Size: S
Depends on: PLAT-F07   Unlocks: PLAT-F15, PITCH-F04, POC-F04, LEGAL-F03

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/plat-module.md` and the Implementation Reports of PLAT-F04 and PLAT-F07. Reuse `BaseModel`, Celery config, `events.emit` and `drain()`. Do not duplicate them. Do not implement anything outside this file's scope.

## 1. Goal
Slow AI work (document generation, PoC spec generation, contract drafting) must not block an HTTP request. This feature gives every module one way to start a background job, report progress, and let the client poll the status, even after a page refresh (spec §6.5).

## 2. Context From Earlier Work
- PLAT-F07: Celery app, `events.emit`, `events.testing.drain()`.
- PLAT-F04: `BaseModel`, `User`, error envelope via `DomainError`.
- Auth: until AUTH-F04 exists, tests use `force_authenticate`. The view uses DRF `IsAuthenticated`; AUTH-F04 later switches the default permission to `IsActiveUser` globally (no change needed here).

## 3. Requirements

### Functional (spec §6.5)
1. Django app `crowdraise.jobs`, model `Job(BaseModel)`:

   | Field | Type |
   |---|---|
   | kind | CharField(64) indexed (e.g. `pitch.generate_artifacts`) |
   | owner | FK User, PROTECT |
   | target_type | CharField(64) blank |
   | target_id | CharField(64) blank |
   | status | choices `queued, running, succeeded, failed` default `queued` |
   | progress_pct | PositiveSmallIntegerField 0–100 default 0 |
   | result | JSONField null |
   | error | JSONField null — `{"code","message"}` |
   | attempts | PositiveSmallIntegerField default 0 |
   | started_at, finished_at | DateTimeField null |
   | params | JSONField default dict (what is needed to re-run) |

2. Registry and API (`crowdraise/jobs/__init__.py`):
   - `@jobs.register(kind: str)` registers a function `fn(job: Job, **params) -> dict` (the returned dict becomes `result`).
   - `jobs.start(kind: str, *, owner: User, target=None, params: dict | None = None) -> Job`: creates the job (`queued`) and schedules Celery task `jobs.run_job(job_id)` on commit. Unknown kind → `ValueError`.
   - `jobs.progress(job, pct: int)`: clamps 0–100, saves only if the value increased; publishes nothing yet (PLAT-F15 later adds a `user:{id}` push; leave a no-op hook `on_progress(job)`).
   - `run_job`: sets `running`, `started_at`, `attempts += 1`; calls the function; on success `succeeded`, `progress_pct=100`, `result`, `finished_at`; on `DomainError` stores `error={"code","message"}` and `failed`; on any other exception stores `{"code":"internal_error","message":"The job failed."}` and logs the traceback with the job id. Emits `job.succeeded` or `job.failed` (`{job_id, kind, owner_id, target_type, target_id}`).
   - A job function raising `jobs.Retryable` is retried by Celery up to 2 more times (delays 30 s, 120 s) before failing.
3. Endpoints:
   - `GET /api/v1/jobs/{id}` → `200 {"id","kind","status","progress_pct","result","error","target_type","target_id","created_at","started_at","finished_at"}`. Only the owner may read; anyone else gets `404 not_found` (admin access added later via `jobs.register_reader(fn)` hook, default none).
   - `POST /api/v1/jobs/{id}/retry` → owner only; allowed only when `status=failed` (else `409 job_not_retryable`); resets to `queued`, clears `error`, `progress_pct=0`, keeps `params`, schedules again; returns the job (200).
4. Stuck job sweeper (beat every 5 min): `running` jobs with `started_at` older than `JOB_TIMEOUT_SECONDS` (env, default 900) become `failed` with `{"code":"job_timeout","message":"The job took too long."}`.

### Business and validation rules
- Statuses `queued → running → succeeded | failed`; `retry` re-queues a failed job (owner only).
- Only the job owner (or a registered admin reader) can read it, otherwise 404.

### Non-functional
- Polling endpoint responds < 100 ms (single primary-key query).

### Out of scope
- Real-time progress push (PLAT-F15 can be wired later via the hook). Specific job kinds (later modules).

## 4. Design
- **DB row as source of truth** so status survives worker restarts and page refreshes; Celery result backend is not used for status. Rejected: polling Celery `AsyncResult` (expires, no ownership).
- Example:
```json
GET /api/v1/jobs/7b0e...
{"id":"7b0e...","kind":"pitch.generate_artifacts","status":"running","progress_pct":40,"result":null,"error":null,"target_type":"startup","target_id":"a1..","created_at":"...","started_at":"...","finished_at":null}
```

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant M as Module service
  participant J as jobs.start
  participant W as Celery run_job
  participant C as Client
  M->>J: start(kind, owner, target, params)
  J-->>M: Job(queued)
  J->>W: on commit: run_job(id)
  W->>W: running → fn(job) → progress()
  W-->>W: succeeded | failed, emit job.*
  C->>J: GET /jobs/{id} (poll)
```

```mermaid
stateDiagram-v2
  [*] --> queued
  queued --> running
  running --> succeeded
  running --> failed
  failed --> queued: retry (owner)
  running --> failed: timeout sweeper
```

```mermaid
erDiagram
  USER ||--o{ JOB : starts
  JOB {
    uuid id PK
    string kind
    string status
    int progress_pct
    jsonb result
    jsonb error
    jsonb params
  }
```

## 6. Implementation Steps
1. Create app `crowdraise.jobs`, model, migration.
2. Implement registry, `start`, `progress`, `Retryable`, `run_job` and event emission.
3. Implement the two endpoints with owner checks and the reader hook.
4. Implement the sweeper and its beat entry; add `JOB_TIMEOUT_SECONDS` to settings and `.env.example`.
5. Register test job kinds in `jobs/tests/` (`test.ok`, `test.domain_error`, `test.crash`, `test.retryable`).
6. Write tests; run `make test-core`, `make lint`.

## 7. Test Plan (the Implementer must write and run these)

| ID | Scenario | Input | Expected result | Type |
|---|---|---|---|---|
| T01 | Happy path | `start("test.ok")`, run task | `succeeded`, progress 100, `result` stored, `job.succeeded` emitted | integration |
| T02 | Poll as owner | `GET /jobs/{id}` | 200 with all fields | unit |
| T03 | Poll as other user | Different user | 404 `not_found` | security |
| T04 | Anonymous | No auth | 401 `unauthenticated` | security |
| T05 | DomainError in job | `test.domain_error` raising `DomainError("bad_input","Bad.")` | `failed`, `error={"code":"bad_input","message":"Bad."}` | negative |
| T06 | Crash | `test.crash` raising `KeyError` | `failed`, `error.code=internal_error`, message has no `KeyError` text; log has traceback | negative |
| T07 | Retryable | `test.retryable` failing twice then ok | `succeeded`, `attempts=3` | integration |
| T08 | Retry endpoint | Failed job, owner `POST /retry` | 200 `queued`, re-runs | integration |
| T09 | Retry not allowed | Retry a `succeeded` job | 409 `job_not_retryable` | negative |
| T10 | Retry by other user | Different user | 404 | security |
| T11 | Progress monotonic | `progress(40)`, `progress(20)`, `progress(150)` | 40, 40, 100 | unit |
| T12 | Unknown kind | `start("nope")` | `ValueError` | negative |
| T13 | Timeout sweeper | `running` job started 16 min ago | `failed`, `job_timeout` | edge |
| T14 | Start inside rolled-back transaction | Start then raise | No job row; no task run | edge |
| T15 | Regression | PLAT-F07 tests | All pass | integration |

## 8. Definition of Done
- [ ] All tests in Section 7 written and passing
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/plat-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report

### Files created/modified
- `apps/core/crowdraise/jobs/`: `models.py` + `migrations/0001_initial.py` (`Job`), `registry.py` (`register`, `Retryable`, `register_reader`, `can_read`), `services.py` (`start`, `progress`, `run`, `retry`, `sweep_stuck`, `on_progress` hook), `tasks.py` (`jobs.run_job`, `jobs.sweep_stuck`), `serializers.py`, `views.py`, `urls.py`, `apps.py` (autodiscovers `<app>/jobs.py`), tests (`test_jobs.py`, `conftest.py`).
- `crowdraise/platform/permissions.py`: `IsAuthenticated` that answers 401 for anonymous callers (until AUTH-F04 adds authenticators).
- `config/settings.py` (`crowdraise.jobs` installed, `JOB_TIMEOUT_SECONDS`), `config/urls.py` (jobs routes), `config/celery.py` (`jobs-sweep-stuck`, every 300 s), `infra/.env.example` (`JOB_TIMEOUT_SECONDS=900`), F07 beat-schedule test (now four entries).

### Public interface as built
- `jobs.register("kind")` on `fn(job, **params) -> dict`; `jobs.start(kind, *, owner, target=(type, id), params=...) -> Job` (schedules `jobs.run_job` on commit; `ValueError` for an unknown kind); `jobs.progress(job, pct)`; `jobs.Retryable`; `jobs.register_reader(fn(user, job) -> bool)`.
- `GET /api/v1/jobs/{id}` (owner or registered reader; else 404). `POST /api/v1/jobs/{id}/retry` (owner only; 409 `job_not_retryable` unless failed).
- Events `job.succeeded` / `job.failed` with `{job_id, kind, owner_id, target_type, target_id}`.

### Deviations
1. **Claim by conditional UPDATE** (`queued` -> `running`): a duplicate delivery of the same task does nothing, so a job never runs twice.
2. **Retryable puts the job back to `queued`** between attempts and uses Celery `retry` (30 s, then 120 s); `attempts` counts every run (3 after two retries). After the retries are used up the job fails with `internal_error`.
3. A `kind` must be dotted lower-case words (`pitch.generate_artifacts`), max 64 characters.
4. `job.*` events carry a `dedupe_key` of `job:<id>:<attempts>:<status>`, so a re-run after a manual retry emits again.

### Tests
- `cd apps/core && uv run --env-file ../../infra/.env pytest -q` -> **168 passed** (18 new job tests: T01-T15 plus extras for exhausted retries, schedule-after-commit and the reader hook). `make test` -> Core 168, AI 2, realtime 2. `make lint` and `make security` exit 0.

### Notes for the next engineer
- Put job functions in `<app>/jobs.py`; return JSON-serialisable dicts; raise `DomainError` for a user-visible failure (its code and message are shown), `jobs.Retryable` for a transient one. Anything else shows the generic message and is logged with the job id.
- Call `jobs.start` inside the request's transaction; the task is sent after commit. In tests call `run_job.apply(args=(str(job.pk),))`.
- Job functions must be idempotent: a worker crash is only recovered by the sweeper (failed after `JOB_TIMEOUT_SECONDS`) plus the owner's retry.
- Jobs should not call `jobs.progress` after finishing; progress only increases.

### Known limitations and follow-ups
- `on_progress` is a no-op until PLAT-F15 (realtime push).
- Finished jobs are never purged.
- A timed-out job's function may still be running in a worker; it cannot be cancelled.
