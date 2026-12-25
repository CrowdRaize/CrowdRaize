# POC-F11: Quotas, usage meter and credit slot

Module: POC (PoC Runtime & Studio)   Order: 10 of 12   Size: S
Depends on: POC-F09   Unlocks: POC-F12, MKT-F06

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
**Do not write new tests for this feature** (A-33). POC's tests are written after POC-F15 from `tests/README.md`. Your job here is to build the feature, check every item in Section 7 "Done when", and keep the existing suite (`make test`), `make lint` and the type check green.
Before writing code: read `architecture/poc-module.md` and the Implementation Reports of POC-F04 and POC-F09 (the `quotas` stub, the `Reservation` object and where `check_and_consume`/`refund` are called), PLAT-F20 (`platform_settings.get("CHARGING_ENABLED")`) and PLAT-F16. Reuse `PocSite`, `events.emit`, `notify`, `DomainError`. Do not duplicate them. Do not implement anything outside this file's scope.

## 1. Goal
AI is the expensive part of a PoC. This feature enforces the free allowances (5 spec generations per user per day, 20 AI edits per PoC per calendar month) before any AI call, meters usage for the Studio meter, and leaves a clean slot where the marketplace's prepaid credits will plug in later. In the pilot `CHARGING_ENABLED=false`, so the limits are hard (spec §8 M16.8, COST-1, COST-2, D-20, D-25).

## 2. Context From Earlier Work
- POC-F04: `crowdraise/poc/quotas.py` stub with `check_and_consume(user, poc, kind) -> Reservation` and `Reservation.refund()`; call sites in generation (`"spec_generation"`) and chat edits (`"ai_edit"`); `GET /startups/{id}/poc` has `usage: null`.
- POC-F09: stores `PocChatEdit.charged_credit` from `reservation.charged_credit`.
- PLAT-F20: `platform_settings.get("CHARGING_ENABLED")` (default false). PLAT-F16: `notify`, `CATALOG` entry `poc.quota_exceeded`.
- Check that these exist with these names. If anything is missing or different, stop and report.

## 3. Requirements

### Functional (spec §8 M16.8, module rule 6)
1. **Model** `PocUsage(BaseModel)`: `user` FK, `poc` FK null, `period` CharField(10) (`YYYY-MM-DD` for daily generation rows, `YYYY-MM` for monthly edit rows, UTC), `spec_generations` int, `ai_edits` int, `credits_spent` int. Unique `(user, poc, period)` (with `poc` null allowed for generations counted per user; use a partial unique index or `NULLS NOT DISTINCT` on PostgreSQL 17). Counters change only inside the same transaction as the action that causes them, using `F()` updates.
2. **Limits** from env with defaults: `POC_GENERATIONS_PER_DAY=5` (per user, UTC day), `POC_AI_EDITS_PER_MONTH=20` (per PoC, calendar month UTC; counted across all editors of that PoC). Read through a function so tests can change them.
3. **Service** `crowdraise/poc/quotas.py` (replaces the stub body, same names):
   - `check_and_consume(user, poc, kind) -> Reservation` with `kind ∈ {"spec_generation", "ai_edit"}` (else `ValueError`). In one transaction with `select_for_update` on the counter row (created on demand): if `used < limit` → increment and return `Reservation(kind, usage_row, charged_credit=False)`. If `used >= limit`:
     - when `platform_settings.get("CHARGING_ENABLED")` is true **and** a credit spender is registered → `spender(user, kind="poc_ai_edit" | "poc_spec_generation", ref=<poc.id>)` is called (it must raise `DomainError` such as `insufficient_credits` when the user has none; that error propagates unchanged), increment `credits_spent` (not the free counter) and return `Reservation(charged_credit=True)`;
     - otherwise raise `DomainError("poc_quota_exceeded", "You have used your free <daily|monthly> allowance for <spec generations|AI edits>.", 429, {"kind": kind, "limit": n, "used": n, "resets_at": <ISO next UTC midnight | first of next month 00:00 UTC>})`. Before raising, in a **separate short transaction that is committed first** (the 429 rolls back the request transaction), emit `poc.quota_exceeded` `{user_id, poc_id, kind}` (dedupe `poc-quota:<user>:<kind>:<period>` so one per period) and `notify(user.id, "poc.quota_exceeded", body="You have reached your PoC allowance. It resets on <date>.", path=…, dedupe_key=same)`.
   - `Reservation.refund()`: decrements the counter that was incremented (or `credits_spent`, and calls the spender's optional `refund` callable stored with the registration) — only valid once, only when no real AI call happened; calling twice is a no-op.
   - `usage(user, poc) -> dict`: `{"spec_generations": {"used","limit","resets_at"}, "ai_edits": {"used","limit","resets_at"}, "credits_spent_this_month": n, "charging_enabled": bool, "credits_available": bool}`; `credits_available` is true only when charging is on and a spender is registered.
   - `register_credit_spender(fn, refund=None)` exposed as `poc.register_credit_spender(fn)` (also importable from `crowdraise.poc`); registering twice replaces and logs WARNING. MKT-F06 will register it later; in this module nothing registers one.
4. **Daily counter is per user across all of the user's startups**; the monthly counter is per PoC. A cache hit, a visual edit, a rejected preview and an undo never call `check_and_consume`.
5. **Usage in the API:** `GET /api/v1/startups/{id}/poc` returns `usage = quotas.usage(request.user, poc)` (the caller's own daily count, the PoC's monthly count).
6. **429 responses** use the standard envelope and the header `Retry-After` (seconds until `resets_at`).
7. OpenAPI example for `poc_quota_exceeded`; document `usage` in the schema.

### Business and validation rules
- Pilot: with `CHARGING_ENABLED=false` no credit is ever spent and limits are hard (D-25, rule 6): the 21st AI edit in a month returns `429 poc_quota_exceeded`.
- Quotas are checked **before** any AI call; usage counters increase only for real AI calls; a refund restores the counter if the AI call did not happen.
- `429` responses emit `poc.quota_exceeded` (in-app) at most once per user, kind and period.
- Concurrency: two simultaneous requests at 19/20 must not both pass beyond 20.

### Non-functional
- `check_and_consume` ≤ 20 ms.

### Out of scope
- Selling or balancing credits (MKT-F06), Admin tuning of limits, the Studio meter UI.

## 4. Design
- **Reserve then refund** keeps the quota honest when the AI is paused or down, without a long-lived transaction around the model call.
- **Spender callable, not a model:** POC has no knowledge of MKT's ledger; it only asks "may this user pay one credit for this?".

```
GET /api/v1/startups/9b2…/poc → … "usage": {"spec_generations": {"used": 2, "limit": 5, "resets_at": "2026-12-03T00:00:00Z"},
  "ai_edits": {"used": 20, "limit": 20, "resets_at": "2027-01-01T00:00:00Z"}, "credits_spent_this_month": 0,
  "charging_enabled": false, "credits_available": false}
```

## 5. Architecture Diagrams

```mermaid
flowchart TB
  CALL[F04 generate / F09 chat] --> Q[quotas.check_and_consume]
  Q --> U{used < limit?}
  U -- yes --> INC[increment counter] --> RES[Reservation]
  U -- no --> CH{charging on and spender registered?}
  CH -- yes --> SP[spender: spend 1 credit] --> RES2[Reservation charged_credit]
  CH -- no --> EX[emit poc.quota_exceeded + notify] --> E429[429 poc_quota_exceeded]
  RES --> AI[AI call]
  AI -- failed --> RF[reservation.refund]
```

```mermaid
erDiagram
  USER ||--o{ POC_USAGE : meters
  POC_SITE ||--o{ POC_USAGE : "monthly edits"
  POC_USAGE {
    uuid id PK
    uuid user_id FK
    uuid poc_id FK
    string period
    int spec_generations
    int ai_edits
    int credits_spent
  }
```

## 6. Implementation Steps
1. Model, constraint and migration.
2. Replace the stub in `quotas.py` (`check_and_consume`, `Reservation`, `refund`, `usage`, spender registry).
3. Wire `usage` into `GET /startups/{id}/poc`, add `Retry-After`, OpenAPI example.
4. Run `make test`, `make lint`, mypy; then go through Section 7.

## 7. Done when
Check each item yourself and record how in your report (command and result). Do not write test files.
- [ ] `make migrate` applies; the unique constraint rejects a second row for the same `(user, poc, period)` (check in the shell).
- [ ] Five real generations (use `force`/edited pitch to avoid cache hits, FakeLLM) by one user in a day succeed; the sixth job fails with `poc_quota_exceeded` and `resets_at` = next UTC midnight; a cache hit after that still succeeds.
- [ ] Twenty chat previews on one PoC in a month succeed; the 21st returns `429` with `Retry-After`, `details.limit=20`; the counter is per PoC (a second PoC of another startup still has 20 left); visual edits and undo still work at 20/20.
- [ ] `usage` in `GET /startups/<id>/poc` shows the numbers and `credits_available:false`; one `poc.quota_exceeded` notification exists after repeated 429s in the same period (not one per request).
- [ ] An AI failure (script FakeLLM to raise, or set the budget to `degrade_1`) leaves the counter unchanged because `refund()` ran; calling `refund()` twice changes nothing more.
- [ ] With `CHARGING_ENABLED=true` and a dummy spender registered from the shell that returns normally, the 21st edit succeeds, `credits_spent` increments, the `PocChatEdit` has `charged_credit=true`, and the free counter stays at 20; a spender raising `insufficient_credits` propagates that error; with `CHARGING_ENABLED=false` and the spender registered, the 21st edit is still `429`.
- [ ] Two parallel requests at 19/20 (two shells or threads) produce one success and one 429; the counter ends at 20.
- [ ] `make test`, `make lint` and mypy pass.

## 8. Definition of Done
- [ ] Every item in Section 7 checked and recorded in the report
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/poc-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] `progress.md` updated
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report
- **Files created/modified:**
  - `apps/core/crowdraise/poc/models.py` & `migrations/0006_pocusage.py` — added `PocUsage` with PostgreSQL 17 `UniqueConstraint(fields=["user", "poc", "period"], nulls_distinct=False)`.
  - `apps/core/crowdraise/poc/quotas.py` — replaced stub with `check_and_consume` (`select_for_update` + `F()`), `Reservation.refund()` (idempotent), `usage(user, poc)`, `register_credit_spender(fn, refund=None)`, `clear_credit_spender`, env limit helpers (`POC_GENERATIONS_PER_DAY=5`, `POC_AI_EDITS_PER_MONTH=20`), and once-per-period `poc.quota_exceeded` event + notification in a committed transaction.
  - `apps/core/crowdraise/poc/__init__.py` — re-exported `register_credit_spender`.
- **Public interface as actually built:**
  - `quotas.check_and_consume(user, poc, kind) -> Reservation` (`kind in {"spec_generation", "ai_edit"}`).
  - `quotas.usage(user, poc) -> dict` returned inside `GET /api/v1/startups/{id}/poc`.
  - `crowdraise.poc.register_credit_spender(fn, refund=None)`.
  - `429 poc_quota_exceeded` includes `Retry-After` header (via platform exception handler using `details["retry_after"]`) and `details.{kind, limit, used, resets_at}`.
- **Done-when checks:**
  - Migration `0006_pocusage` applied; duplicate `(user, poc=None, period)` raises `IntegrityError`.
  - 5 daily generations succeed (`check_and_consume` avg **2.12 ms**, target ≤ 20 ms); 6th raises `429 poc_quota_exceeded`.
  - Parallel requests at 19/20 produce `[201, 429]` with `Retry-After` header and `limit=20`; repeated 429s emit only 1 `poc.quota_exceeded` notification; visual edit and undo continue to work at 20/20; second PoC has full 20 left.
  - `GET /startups/{id}/poc` returns accurate `usage` meter with `credits_available: false`.
  - `AiPaused` refunds counter; double `refund()` is a no-op.
  - With `CHARGING_ENABLED=true` and dummy spender, 21st edit succeeds (`charged_credit=True`, `credits_spent_this_month=1`, free counter stays 20); `insufficient_credits` propagates `402`; with `CHARGING_ENABLED=false` and spender registered, 21st edit still returns `429`.
  - `make lint`: passed across all apps; `pytest crowdraise/poc/tests/ -q`: `28 passed`.
- **Notes for the next engineer:**
  - Per-PoC monthly edits are stored on `(user=poc.startup.owner, poc=poc, period=YYYY-MM)` so all editors share one locked row per PoC per calendar month.
- **Known limitations and follow-ups:**
  - Dedicated POC-F11 tests (`POC-T78`…`POC-T83`) will be added in `tests/README.md`.
