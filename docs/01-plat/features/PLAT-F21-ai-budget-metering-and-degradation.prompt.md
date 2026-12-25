# PLAT-F21: AI budget metering and degradation

Module: PLAT (Platform Foundation)   Order: 19 of 19   Size: M
Depends on: PLAT-F14, PLAT-F20   Unlocks: PITCH-F12, POC-F04, ADMN-F01

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/plat-module.md` and the Implementation Reports of PLAT-F14 and PLAT-F20 (and PLAT-F06, PLAT-F07 for audit and events). Reuse `ai.register_pre_call/register_post_call`, the task registry (`budget_class`, `tier`), `platform_settings.get("AI_MONTHLY_BUDGET")`, `audit.record`, `events.emit`. Do not duplicate them. Do not implement anything outside this file's scope.

## 1. Goal
The pilot has a capped monthly AI and hosting budget paid by a partner or grant (spec §10 COST-2). This feature meters the cost of every LLM call and any hosting cost entered, tracks spend per month, and degrades AI features in a fixed order as spend approaches the cap, so essential work (negotiation agents in open deals, contract filling, KYC checks, dispute summaries) keeps running and nothing non-AI is ever affected.

## 2. Context From Earlier Work
- PLAT-F14: Core `ai.complete/structured/stream` with hooks `register_pre_call(fn(task, user) -> dict | None)` (returned dict merged into the AI request, e.g. `model_override`) and `register_post_call(fn(task, user, result))`; `AIResult.usage{input_tokens, output_tokens}`, `AIResult.model`; task registry `packages/schemas/ai/tasks.v1.json` with `budget_class` ∈ `essential|standard|reducible` and `tier`.
- PLAT-F20: `platform_settings.get("AI_MONTHLY_BUDGET")` → `{"amount_minor", "currency"}` or `None`; settings change event `settings.changed`.
- PLAT-F06/F07: `audit.record`, `events.emit`, `@events.subscribe`.

## 3. Requirements

### Functional (spec §10 COST-2, D-25)
1. **Models** (`crowdraise.platform`):
   - `AiBudgetPeriod(BaseModel)`: `month` CharField(7) unique (`YYYY-MM`, UTC), `budget_minor` BigInteger null, `currency` CharField(3), `spent_minor` BigInteger default 0, `level` choices `normal, alert, degrade_1, degrade_2, essential_only` default `normal`, `level_changed_at` DateTimeField null.
   - `AiCostEntry(BaseModel)`: `period` FK, `kind` (`llm` | `hosting`), `task` CharField(64) blank, `model` CharField(64) blank, `input_tokens` int, `output_tokens` int, `amount_minor` BigInteger, `currency`, `ref` CharField(200) blank (e.g. invoice id), `user_id` UUID null. Used for "spend by feature" (ADMN-F01).
2. **Price table**: env `AI_PRICE_TABLE` JSON `{"<model id>": {"input_per_mtok_minor": int, "output_per_mtok_minor": int}}` in the budget currency's minor units per million tokens; `AI_PRICE_CURRENCY` (default `USD`). Cost per call = `ceil((input_tokens × input_price + output_tokens × output_price) / 1,000,000)`. Model missing from the table → use the most expensive entry and log WARNING `ai_budget.price_missing`. Budget currency ≠ `AI_PRICE_CURRENCY` → `ImproperlyConfigured` check error at startup and `set` rejects it (add a validator hook to the `AI_MONTHLY_BUDGET` setting from PLAT-F20).
3. **Metering**: a post-call hook records an `AiCostEntry(kind="llm")` and atomically increments `spent_minor` (`F()` update) for the current month's period (created on first use with the current budget setting). `ai_budget.add_cost(kind="hosting", amount_minor, currency, ref)` adds hosting costs (same currency rule; negative → `ValueError`).
4. **Level computation** after every increment and on `settings.changed` for `AI_MONTHLY_BUDGET` (which also updates the current period's `budget_minor`): `pct = spent / budget × 100`; level = `essential_only` if pct ≥ 100, `degrade_2` if ≥ 95, `degrade_1` if ≥ 85, `alert` if ≥ 70, else `normal`. Budget `None` → `normal` always (no alerts) and `ai_budget.status()` reports `budget_unset: true` (the admin overview shows a warning). Raising the budget can lower the level. On change: update `level`, `level_changed_at`, record audit `ai_budget.level_changed` (`actor=None`, before/after level, pct), emit event `ai_budget.level_changed` `{month, from, to, pct}` (ADMN notifies Super Admins via the catalogue entry `ai_budget.level_changed`).
5. **Policy** `ai_budget.policy() -> BudgetPolicy` (read by modules):

   | Level | `reducible` tasks | `standard` tasks | `essential` tasks | hosted marketplace runs per user per day | document regeneration |
   |---|---|---|---|---|---|
   | normal / alert | allowed | allowed | allowed | quota from MKT (100/month) | allowed |
   | degrade_1 | refused | allowed | allowed | capped at 10 | allowed |
   | degrade_2 | refused | allowed; `chat` tier tasks routed to `claude-haiku-5-5` | allowed | capped at 10 | paused |
   | essential_only | refused | refused | allowed | 0 | paused |

   `BudgetPolicy` fields: `level`, `allows(budget_class) -> bool`, `model_override_for(task) -> str | None`, `hosted_runs_daily_cap: int | None` (None = no extra cap), `document_regeneration_paused: bool`, `paused_until` (first day of next month 00:00 UTC).
   Cache hits never call the gateway, so callers that serve from cache are unaffected (spec "cache hits only").
6. **Enforcement** via the pre-call hook: if the task's budget class is not allowed → raise `AiPaused` = `DomainError("ai_paused", "AI features are paused until <date> because the monthly AI budget is nearly used up.", 503, {"until": "<ISO>", "level": "<level>"})`; if `model_override_for(task)` returns a model → return `{"model_override": model}`. Non-AI features never call this code (rule: only `ai.*` checks the budget).
7. `ai_budget.status() -> {"month","budget_minor","currency","spent_minor","pct","level","budget_unset","by_task": [{"task","amount_minor"}] }` for ADMN-F01 (no endpoint here).
8. Budget class assignments to verify in `tasks.v1.json` now: the platform test tasks keep `standard`; later modules add theirs. Document in the report that the quality checker and PoC fit check tasks must be `reducible` and negotiation agents in open deals, contract filling/review, KYC checks and dispute summaries `essential` (their feature files repeat this).

### Business and validation rules
- Thresholds 70 / 85 / 95 / 100 % of `AI_MONTHLY_BUDGET` (module rule 12).
- Refused calls raise `AiPaused` → `503 ai_paused {until}`.
- Budget unset → level `normal`, no alerts, admin overview warning (open question; the pilot must not start without a value).
- Tests use fixed prices.

### Non-functional
- Metering adds ≤ 2 DB writes per AI call. Level check uses the cached period (refreshed on each write).

### Out of scope
- Admin budget screen and Super Admin notifications (ADMN-F01/F02 and frontend engineer). Hosted-run counting (MKT applies `hosted_runs_daily_cap`). Document regeneration pause enforcement (PITCH reads the policy).

## 4. Design
- **Hooks on the Core AI client** keep the budget a single choke point: every model call already goes through `ai.*`. Rejected: enforcing inside the AI service (it has no DB and would need budget state pushed to it).
- **Cost entries + running total**: totals are fast to read; entries give per-feature spend and an audit trail for the partner.
- Example refusal:
```json
503 {"error":{"code":"ai_paused","message":"AI features are paused until 2027-04-01 because the monthly AI budget is nearly used up.","details":{"until":"2027-04-01T00:00:00Z","level":"degrade_1"},"request_id":"..."}}
```

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant M as Module
  participant A as ai.* (PLAT-F14)
  participant B as ai_budget
  participant G as AI gateway
  M->>A: structured(task, ...)
  A->>B: pre_call(task)
  alt class not allowed
    B-->>M: 503 ai_paused {until}
  else allowed
    B-->>A: {model_override?}
    A->>G: call
    G-->>A: result + usage
    A->>B: post_call → AiCostEntry, spent += cost
    B->>B: recompute level → audit + event on change
  end
```

```mermaid
stateDiagram-v2
  [*] --> normal
  normal --> alert: ≥ 70 %
  alert --> degrade_1: ≥ 85 %
  degrade_1 --> degrade_2: ≥ 95 %
  degrade_2 --> essential_only: ≥ 100 %
  essential_only --> normal: new month or budget raised
  degrade_2 --> alert: budget raised
```

```mermaid
erDiagram
  AI_BUDGET_PERIOD ||--o{ AI_COST_ENTRY : accrues
  AI_BUDGET_PERIOD {
    uuid id PK
    string month UK
    bigint budget_minor
    string currency
    bigint spent_minor
    string level
  }
  AI_COST_ENTRY {
    uuid id PK
    string kind
    string task
    string model
    int input_tokens
    int output_tokens
    bigint amount_minor
  }
```

## 6. Implementation Steps
1. Add models and migration; price table loading and startup check; currency validator hook on `AI_MONTHLY_BUDGET`.
2. Implement metering (`post_call` hook, `add_cost`) with atomic increments.
3. Implement level computation, audit, event, and the `settings.changed` handler.
4. Implement `policy()`, `BudgetPolicy`, `AiPaused`, the `pre_call` hook.
5. Implement `status()`.
6. Write a table-driven test over all levels × budget classes × tiers; run `make test-core`, `make lint`.

## 7. Test Plan (the Implementer must write and run these)

| ID | Scenario | Input | Expected result | Type |
|---|---|---|---|---|
| T01 | Cost calculation | Prices in 300/1,500 per Mtok; usage 1,000/2,000 | cost = ceil((300,000 + 3,000,000)/1e6) = 4 | unit |
| T02 | Metering | One fake AI call | `AiCostEntry` row; `spent_minor` increased | integration |
| T03 | Levels | Budget 10,000; spend to 6,999 / 7,000 / 8,500 / 9,500 / 10,000 | normal / alert / degrade_1 / degrade_2 / essential_only | unit |
| T04 | Level change side effects | Cross 70 % | Audit `ai_budget.level_changed`; event emitted once | integration |
| T05 | Policy table | Every level × budget class (table-driven) | `allows` exactly as the table; non-listed combos refused | unit |
| T06 | Refusal | Level degrade_1, reducible task | `ai.*` raises 503 `ai_paused` with `until` = next month start; no gateway call recorded | integration |
| T07 | Model downgrade | degrade_2, `chat` tier standard task | Request carries `model_override=claude-haiku-5-5` (FakeAIClient records it) | integration |
| T08 | Essential only | essential_only; essential task allowed, standard refused | As stated | integration |
| T09 | Budget unset | `AI_MONTHLY_BUDGET=None`, large spend | Level normal; `status().budget_unset=true`; no events | edge |
| T10 | Budget raised | At degrade_2, raise budget so pct = 72 % | Level alert; event emitted | edge |
| T11 | New month | Travel to next month | New period, level normal | edge |
| T12 | Hosting cost | `add_cost("hosting", 5000, "USD", "inv-1")` | Entry kind hosting; spend increased; level recomputed | unit |
| T13 | Currency mismatch | Budget in EUR with price currency USD | Setting rejected (400) / startup check error | negative |
| T14 | Missing price | Model not in table | Most expensive price used; WARNING logged | edge |
| T15 | Concurrency | 20 parallel metering calls | `spent_minor` = sum of costs exactly | integration |
| T16 | Non-AI unaffected | essential_only; call `GET /health/ready` and a non-AI test view | 200 | edge |
| T17 | Status | Several tasks | `by_task` sums per task | unit |
| T18 | Regression | Earlier PLAT tests | All pass | integration |

## 8. Definition of Done
- [ ] All tests in Section 7 written and passing
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/plat-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report

**Files created/modified**
- Core `crowdraise/platform/`: `models.py` (`AiBudgetPeriod`, `AiCostEntry`) + `migrations/0003_ai_budget.py`; `ai_budget.py` (price table, task registry lookup, periods and levels, metering, `add_cost`, `policy()`/`BudgetPolicy`, `AiPaused`, `status()`, the two `ai` hooks, the currency validator and the `settings.changed` handler); `checks.py` (price-table, task-registry and currency checks); `apps.py` (registers the hooks and validator at startup).
- `config/settings.py`: `AI_PRICE_TABLE_JSON` (env `AI_PRICE_TABLE`), `AI_PRICE_CURRENCY`, `SCHEMAS_DIR`.
- Infra: `apps/core/Dockerfile` copies only `ai/tasks.v1.json` from the named build context `schemas` (compose `additional_contexts` and the CI core build pass it); compose core env; `.env.example` (`AI_PRICE_TABLE`, `AI_PRICE_CURRENCY`).
- Tests: `platform/tests/test_ai_budget.py` (42 tests). `crowdraise/conftest.py` now saves and restores platform-setting validators instead of clearing them (the budget validator is registered at startup). The F20 validator test uses a different rule so it does not clash with the real currency validator.

**Public interface as built**
- `from crowdraise.platform import ai_budget`: `policy() -> BudgetPolicy`, `status() -> dict`, `add_cost("hosting", amount_minor, currency, ref="")`, `cost_minor(model, in_tokens, out_tokens)`, `AiPaused`, `level_for(spent, budget)`.
- `BudgetPolicy`: `level`, `allows(budget_class)`, `model_override_for(task)`, `hosted_runs_daily_cap` (None, 10 or 0), `document_regeneration_paused`, `paused_until` (first day of next month 00:00 UTC; None at normal and alert).
- Hooks: the pre-call hook raises `503 ai_paused {until, level}` or returns `{"model_override": "claude-haiku-5-5"}` (degrade_2, standard chat-tier tasks only); the post-call hook meters. Every `ai.complete/structured/stream` call is covered.
- Level change: audit `ai_budget.level_changed` (actor system) and event `ai_budget.level_changed {month, from, to, pct}` with `pct` a two-decimal string.

**Tests (real results)**
- `make test`: Core 444 passed (42 new), AI 64 passed (18 live deselected), realtime 29 passed. `make lint` clean. `make security`: no findings.

**Deviations and notes**
- No separate cache of the period: each AI call reads this month's period row (one indexed read) and the cached budget setting. A call writes two rows (the cost entry and the `F()` increment), plus a third only when the level changes. The spec's "cached period" saves one read per call; I judged it not worth stale levels.
- The period follows the budget setting both through the `settings.changed` handler and on every read, so a raised budget takes effect at once even before the event is dispatched.
- `add_cost` accepts only `hosting` (LLM costs are metered automatically), only in `AI_PRICE_CURRENCY`, integer amounts of 0 or more.
- A metering failure is logged (`ai_budget.metering_failed`, ERROR) and never fails the AI call, because the answer is already paid for; the spend of that call is then missing from the total.
- `status()` also returns `hosting_minor`; `pct` is a string.
- Core now needs the task registry file (`SCHEMAS_DIR`) to know each task's budget class and tier; an unreadable registry is a startup check error (`crowdraise.E003`). A task missing from the registry is treated as `standard`.
- The price numbers in `.env.example` are placeholders and must be replaced with the provider's real prices; an empty table meters at 0 and raises a startup warning (`W003`). Budget currency different from the price currency: rejected on `set` (400) and an error check (`E001`, run with `manage.py check --database default`).
- A caller who passes an explicit `model_override` to `ai.complete` overrides the degrade_2 downgrade (the override is merged last by F14).
- Budget classes to use in `tasks.v1.json` (repeated in the feature files): the quality checker and PoC fit check `reducible`; negotiation agents in open deals, contract filling and review, KYC checks and dispute summaries `essential`. The two platform test tasks stay `standard`.

**Known limitations**
- Hosted-run counting and document-regeneration enforcement belong to MKT and PITCH, which read the policy.
- The admin screen and Super Admin notifications are ADMN-F01/F02; nothing subscribes to `ai_budget.level_changed` yet.
- Streams are metered when the `done` event arrives, so a stream that fails mid-way costs nothing in the budget.
