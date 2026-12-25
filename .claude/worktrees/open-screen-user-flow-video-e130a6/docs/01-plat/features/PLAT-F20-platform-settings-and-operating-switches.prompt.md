# PLAT-F20: Platform settings and operating switches

Module: PLAT (Platform Foundation)   Order: 18 of 19   Size: S
Depends on: PLAT-F06, PLAT-F04, PLAT-F07   Unlocks: PLAT-F21, ONBD-F12, ONBD-F13, ADMN-F02

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/plat-module.md` and the Implementation Reports of PLAT-F04, PLAT-F06 and PLAT-F07 (and PLAT-F02 for the config view). Reuse `BaseModel`, `audit.record`, `events.emit`, the Django cache and `DomainError`. Do not duplicate them. Do not implement anything outside this file's scope.

## 1. Goal
The pilot runs on a set of operating switches and thresholds (spec §1.3, §1.4): whether held payments are live, how contracts are drafted, whether marketplace charging is on, the AI budget, the platform fee rates, accreditation validity, the payout-change hold, dispute timings and quality thresholds. They must be changeable only by a Super Admin, always with a reason and an audit entry, and read everywhere through one cached function. Turning on held payments requires Stripe's written approval and a counsel opinion to be recorded first.

## 2. Context From Earlier Work
- PLAT-F04: `BaseModel`, `User`, `money.validate_currency`.
- PLAT-F06: `audit.record(actor, action, target_type, target_id, before, after, reason)`.
- PLAT-F07: `events.emit`. PLAT-F10: Redis-backed Django cache. PLAT-F02: `GET /api/v1/config` with `features: {}`.
- No admin roles yet: the Super Admin HTTP API is ADMN-F02. Here only the service function and a development command exist.

## 3. Requirements

### Functional (spec §1.3, §1.4, §7 PlatformSetting)
1. Model `PlatformSetting(BaseModel)` in `crowdraise.platform`: `key` CharField(64) unique, `value` JSONField, `value_type` CharField(16), `updated_by` FK User null, `reason` TextField blank.
2. **Registry of keys** `crowdraise/platform/settings_registry.py` — every key with type, default, validation and whether it is public (exposed in `GET /config`):

   | Key | Type | Default | Validation | Public |
   |---|---|---|---|---|
   | `HELD_PAYMENTS_ENABLED` | bool | false | launch gate (rule 3) | yes |
   | `LEGAL_DRAFTING_MODE` | enum | `template_only` | `template_only` \| `full` | yes |
   | `CHARGING_ENABLED` | bool | false | — | yes |
   | `AI_MONTHLY_BUDGET` | money object or null | null | `{"amount_minor": int > 0, "currency": ISO-4217}` or null | no |
   | `UPGRADE_TIER_ENABLED` | bool | false | — | yes |
   | `platform_fee_investor_pct` | decimal string | `"1.00"` | 0.00–10.00, 2 decimals | yes |
   | `platform_fee_founder_pct` | decimal string | `"1.00"` | 0.00–10.00, 2 decimals | yes |
   | `kyc_confidence_threshold` | decimal string | `"0.85"` | 0.50–1.00 | no |
   | `KYC_AI_ZERO_RETENTION_AGREEMENT` | bool | false | — | no |
   | `KYC_IMAGE_RETENTION_DAYS_AFTER_CLOSURE` | int | 90 | 1–3650 | no |
   | `accreditation_valid_days` | int | 90 | 1–365 | yes |
   | `payout_change_hold_hours` | int | 72 | 0–720 | yes |
   | `dual_approval_amount_minor` | object | `{"USD": 100000}` | currency → int ≥ 0 | no |
   | `dispute_window_days` | int | 14 | 1–90 | yes |
   | `dispute_response_days` | int | 3 | 1–30 | yes |
   | `dispute_decision_days` | int | 7 | 1–60 | yes |
   | `quality_thresholds` | object | `{"weighted": "3.5", "min_dimension": "3", "grounding": "4"}` | decimal strings 1.0–5.0 | no |
   | `stripe_approval_ref` | string | `""` | ≤ 500 chars | no |
   | `counsel_opinion_ref` | string | `""` | ≤ 500 chars | no |

   Decimals are stored as strings to avoid float drift; `get` returns `Decimal` for decimal types.
3. **Launch gate** (spec §1.4): setting `HELD_PAYMENTS_ENABLED=true` is rejected unless `stripe_approval_ref` and `counsel_opinion_ref` are both non-empty at that moment → `DomainError("launch_gate_not_met", "Held payments need Stripe's written approval and a counsel opinion recorded first.", 422, {"missing": ["stripe_approval_ref", ...]})`. Clearing either ref while `HELD_PAYMENTS_ENABLED=true` is rejected with the same error (`details.missing` lists the ref being cleared). In the FYP demo (fake provider / Stripe test mode) the switch stays false; the fake payment provider works regardless of the switch (FUND decides behaviour).
4. **API** `crowdraise/platform/settings_service.py` exported as `from crowdraise.platform import settings as platform_settings`:
   - `get(key: str)` → typed value (default if no row). Unknown key → `KeyError`. Cached in the Django cache under `psetting:<key>` for 60 s and invalidated on write; a per-request memo avoids repeated cache hits.
   - `get_many(keys) -> dict`, `public() -> dict` (public keys only, JSON-safe; decimals as strings).
   - `set(key, value, *, actor: User | None, reason: str) -> None`: validates type and range (`400 validation_error` with `details.fields.value`), `reason` 10–2,000 chars (`400 validation_error` with `details.fields.reason`), runs the launch gate, writes in a transaction with `select_for_update` on the row, records audit `settings.changed` with `before`, `after`, `reason`, `target_type="platform_setting"`, `target_id=key`, and emits event `settings.changed` `{key, before, after, actor_id}` (refs and budget amounts included; no personal data). No change when the value is equal (no audit, no event).
   - `register_validator(key, fn(value) -> None)` lets later features add checks to a key (raise `DomainError` to reject); PLAT-F21 uses it for the `AI_MONTHLY_BUDGET` currency rule.
   - `set_many(changes: dict, *, actor, reason)` applies several keys atomically, running the gate on the final state (so `stripe_approval_ref`, `counsel_opinion_ref` and `HELD_PAYMENTS_ENABLED=true` can be set together).
5. **Config exposure**: `GET /api/v1/config` `features` now returns `platform_settings.public()` (for the frontend: e.g. whether to show fee lines and held-payment flows).
6. **Development command** `python manage.py setsetting <key> <json-value> --reason "<text>"` (actor `None` → audit role `system`); refuses to run when `DJANGO_DEBUG=false` unless `--force-production` is passed (then requires the reason and logs WARNING).
7. Migration seeds no rows (defaults come from the registry). A data check at startup (`checks` framework, tag `crowdraise`) warns if stored values fail current validation.

### Business and validation rules
- Keys and defaults exactly as in the table (module plan PLAT-F20).
- `HELD_PAYMENTS_ENABLED=true` requires non-empty `stripe_approval_ref` and `counsel_opinion_ref` (`422 launch_gate_not_met`).
- No HTTP endpoint here; the Super Admin API is ADMN-F02.
- Every change is audited with before/after/reason (REL-6) and emits `settings.changed` (ADMN notifies Super Admins).
- Code must read these values only through `get` (never hard-code a pilot value).

### Non-functional
- `get` p95 < 1 ms when cached. Cache invalidation is immediate on the writing process and ≤ 60 s elsewhere (documented).

### Out of scope
- Super Admin settings API and screen (ADMN-F02, frontend engineer). Budget metering (PLAT-F21). Notification of Super Admins on change (ADMN subscribes to the event).

## 4. Design
- **Code registry + DB overrides**: defaults reviewed in code, values changed at runtime with audit. Rejected: env-only switches (needs redeploy, no audit); free-form DB keys (typos, no validation).
- **Gate evaluated on the final state** in `set_many` so the Super Admin can record both refs and enable in one action.
- Example:
```python
platform_settings.set_many({"stripe_approval_ref": "Stripe email 2027-03-01 #4411", "counsel_opinion_ref": "Opinion letter 2027-03-05", "HELD_PAYMENTS_ENABLED": True}, actor=super_admin, reason="Pilot go-live after approvals")
```

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant A as Caller (ADMN-F02 / command)
  participant S as settings.set_many
  participant G as launch gate
  participant DB as Postgres
  participant AU as audit.record
  participant E as events.emit
  A->>S: changes, actor, reason
  S->>S: validate types/ranges/reason
  S->>G: check final state
  alt gate fails
    G-->>A: 422 launch_gate_not_met
  else ok
    S->>DB: upsert rows (select_for_update)
    S->>AU: settings.changed before/after/reason
    S->>E: settings.changed
    S->>S: invalidate cache
  end
```

```mermaid
stateDiagram-v2
  [*] --> held_off: default
  held_off --> held_on: set true with both refs recorded
  held_on --> held_off: set false
  held_on --> held_on: clearing a ref rejected (422)
```

```mermaid
erDiagram
  USER ||--o{ PLATFORM_SETTING : "last updated"
  PLATFORM_SETTING {
    uuid id PK
    string key UK
    jsonb value
    string value_type
    text reason
  }
```

## 6. Implementation Steps
1. Add model and migration.
2. Write the registry with types, defaults, validators and public flags.
3. Implement `get`, `get_many`, `public`, `set`, `set_many` with cache, audit, events and the gate.
4. Update the config view to return `public()`.
5. Add the `setsetting` command and the startup check.
6. Write tests; run `make test-core`, `make lint`.

## 7. Test Plan (the Implementer must write and run these)

| ID | Scenario | Input | Expected result | Type |
|---|---|---|---|---|
| T01 | Defaults | No rows | `get` returns every default with the right Python type (`Decimal("1.00")` for fees) | unit |
| T02 | Set and get | `set("CHARGING_ENABLED", True, reason="Pilot charging test")` | `get` → True; audit `settings.changed` with before False/after True/reason; event emitted | integration |
| T03 | Same value | Set the current value | No audit, no event | edge |
| T04 | Type validation | `set("accreditation_valid_days", "x")`, `set(..., 0)` | 400 `validation_error` `details.fields.value` | negative |
| T05 | Reason required | Reason "short" | 400 `validation_error` `details.fields.reason` | negative |
| T06 | Gate blocks | `set("HELD_PAYMENTS_ENABLED", True)` with empty refs | 422 `launch_gate_not_met`, `missing` lists both | security |
| T07 | Gate partial | Only `stripe_approval_ref` set | 422, `missing=["counsel_opinion_ref"]` | security |
| T08 | Gate passes atomically | `set_many` with both refs and true | All three stored; one audit entry per key | integration |
| T09 | Clearing ref while on | Held on; `set("counsel_opinion_ref", "")` | 422 | security |
| T10 | Unknown key | `get("nope")` | `KeyError` | negative |
| T11 | Cache invalidation | `get` (cached), `set`, `get` | New value immediately in the same process | unit |
| T12 | Concurrency | Two threads set different values (`transaction=True`) | Final value is one of them; two audit entries; no error | integration |
| T13 | Public config | `GET /api/v1/config` | `features` has public keys only (no refs, no budget, no thresholds); fees as strings | security |
| T14 | Money object | `set("AI_MONTHLY_BUDGET", {"amount_minor": 50000, "currency": "usd"})` | Stored with `USD`; invalid currency → 400 | unit |
| T15 | setsetting guard | `DJANGO_DEBUG=false` without `--force-production` | `CommandError` | security |
| T16 | Audit has no PII | Inspect `settings.changed` entries | Only key/values/reason/actor id | security |
| T17 | Regression | Earlier PLAT tests | All pass | integration |

## 8. Definition of Done
- [ ] All tests in Section 7 written and passing
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/plat-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report

**Files created/modified**
- Core `crowdraise/platform/`: `models.py` (`PlatformSetting`) + `migrations/0002_platform_setting.py`; `settings_registry.py` (the 19 keys: type, default, validation, public flag, `GATE_KEYS`); `settings_service.py` (implementation) and `settings.py` (the `platform_settings` import surface); `checks.py` (system check); `management/commands/setsetting.py`; `views.py` (`GET /config` `features` is now `platform_settings.public()`); `apps.py` (registers the check).
- Tests: `platform/tests/test_platform_settings.py` (46 tests). Existing config tests in `test_core_api.py`, `test_providers.py`, `test_service_auth.py` now carry `django_db` (the config view reads settings) and the F02 config-shape test expects the public defaults.
- `crowdraise/conftest.py`: autouse fixture that clears the cached `psetting:*` keys and any registered validators around every test.

**Public interface as built**
- `from crowdraise.platform import settings as platform_settings`: `get(key)`, `get_many(keys)`, `public()`, `set(key, value, *, actor, reason)`, `set_many(changes, *, actor, reason)`, `register_validator(key, fn)`, `clear_validators()`. Typed values: `bool`, `int`, `str`, `Decimal` for fees and the KYC threshold, a dict of `Decimal` for `quality_thresholds`, a dict for money and dual approval, `None` for an unset budget.
- Errors: `400 validation_error` with `details.fields.value` or `details.fields.reason`; `422 launch_gate_not_met` with `details.missing`; unknown key `KeyError`.
- `manage.py setsetting KEY JSON --reason TEXT [--force-production]`.
- Each change writes audit `settings.changed` (`before` and `after` as `{"value": ...}`, `reason`, target `platform_setting`/key) and emits event `settings.changed` `{key, before, after, actor_id}`.

**Tests (real results)**
- `make test`: Core 402 passed (46 new), AI 64 passed (18 live deselected), realtime 29 passed. `make lint` clean. `make security`: no findings. `manage.py check --database default`: no issues; `makemigrations --check`: no changes.
- Cached read p95 is under 1 ms (asserted; real local Redis).

**Deviations and notes**
- No per-request memo: the Django cache read (about 0.2 ms) is fast enough, and a process-level memo would have kept stale values past the 60 s bound. Reads are not memoised beyond the cache.
- `value` is a nullable JSON column so `AI_MONTHLY_BUDGET = null` is a real stored value (a row exists only after a first write or a lock; defaults still apply with no row).
- A write creates a default-valued row for each key it touches (and for the three gate keys when any of them changes) so the row can be locked; nothing is audited unless the value changes.
- Free-text values (refs, reason) are checked for personal data (email addresses): a ref or reason containing one is rejected as `validation_error` rather than reaching the audit log.
- `dual_approval_amount_minor` must have at least one currency; the spec did not say, and an empty map would be ambiguous.
- The startup check runs with `manage.py check --database default` (Django only runs database checks when asked); it warns on stored values that fail validation (`crowdraise.W001`) or unknown keys (`W002`).
- `setsetting` writes with actor `None`, so the audit role is `system`.

**Known limitations**
- Other processes may serve the old value for up to 60 s after a change (documented); the writing process sees it at once.
- No HTTP endpoint or notification yet (ADMN-F02 and ADMN subscribe to `settings.changed`).
