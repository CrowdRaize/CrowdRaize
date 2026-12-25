# PLAT-F05: Idempotency-Key handling

Module: PLAT (Platform Foundation)   Order: 5 of 19   Size: S
Depends on: PLAT-F04   Unlocks: NEGO-F02, LEGAL-F08, FUND-F05

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/plat-module.md` and the Implementation Reports of PLAT-F02 and PLAT-F04. Reuse `BaseModel`, `DomainError` and the envelope handler. Do not duplicate them. Do not implement anything outside this file's scope.

## 1. Goal
Money, contract, signature and purchase endpoints must be safe to retry: a client that times out and resends the same request must not pay twice or sign twice. This feature provides a decorator that later endpoints put on their views to require an `Idempotency-Key`, store the first response, and replay it for duplicates.

## 2. Context From Earlier Work
- PLAT-F04: `BaseModel` (UUID id, timestamps), `User` model (`accounts.User`), cursor pagination.
- PLAT-F02: `DomainError`, error envelope, request-id middleware.
- Authentication does not exist yet (AUTH-F04). Until then, tests authenticate with DRF's `force_authenticate` on a test user. Keys are scoped per user; an anonymous request on an idempotent endpoint is scoped to `user_id = NULL` plus the client IP (see rules).

## 3. Requirements

### Functional (spec §6.4)
1. Model `IdempotencyRecord(BaseModel)` in `crowdraise.platform`:

   | Field | Type |
   |---|---|
   | user | FK `accounts.User` null, on_delete PROTECT |
   | scope | CharField(64) — `"user:<uuid>"` or `"ip:<addr>"` |
   | key | CharField(255) |
   | method | CharField(8) |
   | path | CharField(512) |
   | request_hash | CharField(64) — SHA-256 hex |
   | state | CharField choices `in_progress, completed` |
   | response_status | PositiveSmallIntegerField null |
   | response_body | JSONField null |
   | response_headers | JSONField default dict (only `Content-Type`, `Location`) |
   | expires_at | DateTimeField indexed |

   Unique constraint on `(scope, key)`.
2. Decorator `@idempotent(required: bool = True)` in `crowdraise/platform/idempotency.py` for DRF view methods (also usable as a `ViewSet` action decorator):
   - Reads header `Idempotency-Key`. Valid: 1–255 chars matching `^[A-Za-z0-9_\-:.]+$`.
   - Missing and `required=True` → `400 idempotency_key_required`. Malformed → `400 validation_error` with `details.fields["Idempotency-Key"]`.
   - `request_hash = sha256(method + "\n" + path + "\n" + canonical_json(body))` where `canonical_json` sorts keys and uses compact separators; multipart bodies hash the sorted non-file fields plus each file's SHA-256.
   - Flow: in a short transaction insert the record with `state=in_progress` (`INSERT ... ON CONFLICT DO NOTHING`).
     - Inserted → run the view; store status, body and the two headers, `state=completed`. If the view raises, store the error response the same way **only for 4xx**; for 5xx and unhandled exceptions delete the record so the client can retry.
     - Conflict and existing `completed` with same `request_hash` → return the stored response with header `Idempotent-Replayed: true`. The view does not run.
     - Conflict with different `request_hash` → `422 idempotency_key_mismatch`.
     - Conflict and existing `in_progress` → `409 idempotency_in_progress` with `Retry-After: 1`.
   - `expires_at = now + 24 h`. An expired record is treated as absent (deleted and replaced in the same transaction).
3. Celery-free cleanup: management command `purge_idempotency` deleting expired rows (PLAT-F07 later schedules it daily via beat; note it in the report).
4. Public error codes added: `idempotency_key_required` 400, `idempotency_key_mismatch` 422, `idempotency_in_progress` 409.
5. drf-spectacular: the decorator adds the `Idempotency-Key` header parameter (required/optional) to the operation schema.

### Business and validation rules
- Every mutating money, contract, signature or purchase endpoint uses `@idempotent()` (later modules' feature files say which).
- Keys are scoped per user (`user:<id>`); anonymous calls use `ip:<REMOTE_ADDR>` (webhooks do not use this decorator; they dedupe by provider event id).
- Records expire after 24 h.
- Replayed responses are byte-for-byte the stored JSON and status.

### Non-functional
- Exactly-once side effect under concurrent duplicates (row-level uniqueness, not application locks).
- Overhead per request: one insert + one update.

### Out of scope
- Webhook deduplication (LEGAL-F07, FUND-F05). Admin views of records.

## 4. Design
- **DB-backed records** (Postgres), not Redis: the side effect and the stored response must be durable together; Redis eviction could cause a double charge. Rejected: storing only the key without the response (cannot replay).
- **Two short transactions** (claim, then complete) rather than one long transaction: the view may do its own transactions and call providers.
- Example replay:
```http
POST /api/v1/test/charge
Idempotency-Key: abc-123
{"amount_minor": 1000}

201 {"id":"c1","amount_minor":1000}
(same request again)
201 {"id":"c1","amount_minor":1000}
Idempotent-Replayed: true
```

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant C as Client
  participant D as @idempotent
  participant DB as idempotency table
  participant V as View
  C->>D: POST + Idempotency-Key
  D->>DB: INSERT in_progress ON CONFLICT DO NOTHING
  alt inserted
    D->>V: run
    V-->>D: response
    D->>DB: state=completed, store response
    D-->>C: response
  else completed, same hash
    D-->>C: stored response + Idempotent-Replayed
  else different hash
    D-->>C: 422 idempotency_key_mismatch
  else in_progress
    D-->>C: 409 idempotency_in_progress
  end
```

```mermaid
stateDiagram-v2
  [*] --> in_progress: first request
  in_progress --> completed: 2xx or 4xx stored
  in_progress --> [*]: 5xx / exception (row deleted)
  completed --> [*]: expires after 24 h
```

```mermaid
erDiagram
  USER ||--o{ IDEMPOTENCY_RECORD : sends
  IDEMPOTENCY_RECORD {
    uuid id PK
    string scope
    string key
    string request_hash
    string state
    int response_status
    jsonb response_body
    datetime expires_at
  }
```

## 6. Implementation Steps
1. Add `IdempotencyRecord` and its migration.
2. Implement `canonical_json` and `request_hash` helpers.
3. Implement the decorator with the claim/complete flow and the error codes.
4. Add the drf-spectacular header parameter hook.
5. Add the `purge_idempotency` command.
6. Create test-only views (`/api/v1/_test/charge`) registered only under test settings; each call increments a counter so side effects can be counted.
7. Write tests; run `make test-core`, `make lint`.

## 7. Test Plan (the Implementer must write and run these)

| ID | Scenario | Input | Expected result | Type |
|---|---|---|---|---|
| T01 | First call | POST with key `k1` | 201; counter = 1; record `completed` | integration |
| T02 | Replay | Same POST again | Same status and body; header `Idempotent-Replayed: true`; counter still 1 | integration |
| T03 | Missing key | POST without header on required endpoint | 400 `idempotency_key_required`; counter 0 | negative |
| T04 | Optional endpoint | `@idempotent(required=False)` without header | View runs normally, no record | unit |
| T05 | Malformed key | Key with a space, key of 256 chars | 400 `validation_error` | negative |
| T06 | Mismatch | Same key, different body | 422 `idempotency_key_mismatch`; counter unchanged | negative |
| T07 | In progress | Second request while first holds `in_progress` (simulate with a pre-inserted row) | 409 `idempotency_in_progress`, `Retry-After: 1` | negative |
| T08 | Concurrent duplicates | 5 threads, same key and body (`transaction=True`) | Counter = 1; the others get the replay or 409 | integration |
| T09 | 4xx stored | View raises `DomainError(400)` | Replay returns the same 400 | edge |
| T10 | 5xx not stored | View raises `RuntimeError` | 500; record deleted; retry runs the view again | edge |
| T11 | Per-user scope | User A and user B both send key `k1` | Both run; two records | security |
| T12 | Expiry | Record older than 24 h (time-machine) | New request runs the view again | edge |
| T13 | Key order irrelevant | Bodies `{"a":1,"b":2}` and `{"b":2,"a":1}` | Treated as same request (replay) | unit |
| T14 | Purge command | 2 expired, 1 fresh | Command deletes 2 | unit |
| T15 | Schema | OpenAPI for the test operation | Header parameter `Idempotency-Key` present and required | unit |

## 8. Definition of Done
- [ ] All tests in Section 7 written and passing
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/plat-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report

### Files created/modified
- `apps/core/crowdraise/platform/models.py`: added `IdempotencyRecord(BaseModel)` (fields per Section 3, unique `(scope, key)`, check on `state`).
- `apps/core/crowdraise/platform/migrations/0001_initial.py`: first migration of the `platform` app (depends on `accounts.0001`).
- `apps/core/crowdraise/platform/idempotency.py`: `@idempotent(required=True)`, `canonical_json`, `request_hash`, claim/complete/release helpers, OpenAPI header parameter.
- `apps/core/crowdraise/platform/management/commands/purge_idempotency.py`: deletes expired rows, prints the count.
- `apps/core/crowdraise/platform/tests/urls.py`: test-only `ChargeView` (required) and `OptionalChargeView` (`required=False`, JSON + multipart) with a `ChargeCounter` that counts executions.
- `apps/core/crowdraise/platform/tests/test_idempotency.py`: 24 tests (T01-T15 plus extras).
- Docs: `progress.md`, `architecture/plat-module.md`, this report.

### Public interface as built
- `@idempotent(required: bool = True)` wraps `post(self, request, ...)` or a ViewSet action (put it under `@action`). Header `Idempotency-Key`, 1-255 chars of `[A-Za-z0-9_\-:.]`.
- Outcomes: missing -> 400 `idempotency_key_required`; malformed -> 400 `validation_error` (`details.fields["Idempotency-Key"]`); same key and request, completed -> stored status/body/`Location` plus `Idempotent-Replayed: true`; same key, other request -> 422 `idempotency_key_mismatch`; same key still `in_progress` -> 409 `idempotency_in_progress` with `Retry-After: 1`.
- 2xx/3xx/4xx responses (returned or raised) are stored; 5xx and unhandled exceptions delete the row so the retry runs the view again.
- `manage.py purge_idempotency`. PLAT-F07 must schedule it daily through beat.

### Deviations
1. **Claim uses an ORM insert inside a savepoint and catches `IntegrityError`**, not raw `INSERT ... ON CONFLICT DO NOTHING`. Same guarantee (the unique constraint decides the winner, no application locks); the raw form cannot report whether the row was inserted through the ORM without hand-written SQL.
2. **Replayed body is the stored JSON, not stored bytes.** Postgres `jsonb` does not keep key order, so a replay is semantically identical but its keys may be ordered differently from the first response.
3. **Test URLs are `/api/v1/test/charge`** (the existing test URLconf convention), not `/api/v1/_test/charge`.
4. T07 builds the `in_progress` row by rewinding a row a real request created, so the hash is the real one.

### Tests
- `cd apps/core && uv run --env-file ../../infra/.env pytest -q` -> 87 passed (24 new). `make test` -> Core 87, AI 2, realtime 2 passed.
- `make lint` -> exit 0 (ruff, format, mypy strict on all three apps).
- bandit (`-ll`) on all three apps -> exit 0. **`pip-audit` could not run locally**: "Could not connect to PyPI's vulnerability feed" (network). No dependency was added in this feature, so the audit result is unchanged; CI runs it.
- T08: 5 threads, real connections, `transaction=True`: counter 1, exactly one 201 without the replay header, the rest replay or 409.

### Notes for the next engineer
- Scope: authenticated user -> `user:<id>`; otherwise `ip:<REMOTE_ADDR>`. Behind a proxy `REMOTE_ADDR` is the proxy unless the deployment rewrites it, so anonymous scope would be shared.
- The hash covers method, path and parsed body only; query strings are not part of it.
- The view runs outside the claim transaction. If a view must be atomic with its side effect, wrap it with `transaction.atomic()` inside the view.
- Multipart: put `MultiPartParser` on the view; Core's default parser is JSON only.

### Known limitations and follow-ups
- A crash or kill between claim and completion leaves an `in_progress` row for up to 24 h; the client keeps getting 409 until it expires. The spec has no stale-claim timeout; worth deciding on one (for example in F07 when the purge is scheduled).
- `pip-audit` not run locally in this session (see above).
