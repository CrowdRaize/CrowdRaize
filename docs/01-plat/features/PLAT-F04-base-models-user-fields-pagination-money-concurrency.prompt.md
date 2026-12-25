# PLAT-F04: Base models, User fields, pagination, money, concurrency

Module: PLAT (Platform Foundation)   Order: 4 of 19   Size: M
Depends on: PLAT-F02   Unlocks: PLAT-F05, PLAT-F06, PLAT-F07, PLAT-F11, PLAT-F12, PLAT-F19, PLAT-F20, AUTH-F01, FUND-F01

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/plat-module.md` and the Implementation Report of PLAT-F02. Reuse `DomainError`, the exception handler and settings. Do not duplicate them. Do not implement anything outside this file's scope.

## 1. Goal
Provide the building blocks every model and list endpoint uses: a UUID base model with timestamps, the custom `User` model (fields only, so Django's first migration is right), optimistic concurrency with a `version` column, cursor pagination with one response shape, and money helpers that keep amounts as integer minor units with an ISO-4217 currency.

## 2. Context From Earlier Work
- PLAT-F02: `crowdraise.platform` app, `DomainError(code, message, status, details)`, envelope handler mapping `DomainError` to JSON, settings with `DATABASE_URL`.
- Verify no migration has been created for any app yet (the custom user model must be in the first migration). If migrations already exist, stop and report.

## 3. Requirements

### Functional (spec §6.4, §7, §5.2 rule 5)
1. `crowdraise/platform/models.py`:
   - `BaseModel(models.Model)` abstract: `id = UUIDField(primary_key=True, default=uuid.uuid4, editable=False)`, `created_at = DateTimeField(auto_now_add=True, db_index=True)`, `updated_at = DateTimeField(auto_now=True)`. `Meta.abstract = True`, default ordering `("-created_at", "-id")`.
   - `VersionedModel(BaseModel)` abstract: adds `version = PositiveIntegerField(default=1)`; method `save_with_version(expected_version: int, update_fields: list[str] | None = None) -> None` that performs `UPDATE ... SET ..., version = version + 1 WHERE id = %s AND version = %s`; zero rows → raises `VersionConflict(current_version)`; on success sets `self.version += 1`.
   - `VersionConflict(DomainError)` with code `version_conflict`, status 409, message `"This record was changed by someone else. Reload and try again."`, `details={"current_version": <int>}`.
2. Django app `crowdraise.accounts` with `User(AbstractBaseUser, PermissionsMixin, BaseModel)` — **fields only**:

   | Field | Type | Rules |
   |---|---|---|
   | email | `CITextField` (via `django.contrib.postgres`) unique | normalised to lower case on save |
   | full_name | CharField(200) | blank allowed |
   | role | CharField choices `founder, investor, engineer, admin` | required |
   | status | CharField choices `pending_email, pending_onboarding, pending_verification, active, rejected, suspended, deactivated` | default `pending_email` |
   | email_verified_at | DateTimeField null | |
   | token_version | PositiveIntegerField default 0 | |
   | country | CharField(2) null | ISO-3166 alpha-2 upper case |
   | deleted_at | DateTimeField null | |
   | is_staff | BooleanField default False | Django admin only; not a CrowdRaise role |

   `USERNAME_FIELD = "email"`, `REQUIRED_FIELDS = ["role"]`. A `UserManager` with `create_user(email, password=None, **fields)` and `create_superuser` (used only by tests and PLAT-F19). `AUTH_USER_MODEL = "accounts.User"` set before the first migration. No views, serializers or auth logic (AUTH owns them).
3. `crowdraise/platform/pagination.py`: `CursorPagination` subclass of DRF's, `page_size=20`, `max_page_size=100`, `page_size_query_param="limit"`, `cursor_query_param="cursor"`, ordering `("-created_at", "-id")`. Response body exactly `{"results": [...], "next_cursor": "<opaque>" | null}` (no `previous`, no `count`). Invalid cursor → `400 invalid_cursor`. `limit` outside 1–100 → `400 validation_error` with `details.fields.limit`. Set as `DEFAULT_PAGINATION_CLASS`.
4. `crowdraise/platform/money.py`:
   - `validate_currency(code: str) -> str`: returns upper-case code if in the ISO-4217 active list (bundle a static tuple; no network); else raises `DomainError("invalid_currency", "Unsupported currency.", 400, {"currency": code})`.
   - `minor_units(currency) -> int` (USD 2, JPY 0, KWD 3 …) from the same table.
   - `to_minor(amount: Decimal | str, currency) -> int` (round half up; rejects more decimals than the currency allows with `400 invalid_amount`) and `from_minor(amount_minor: int, currency) -> Decimal`.
   - `format(amount_minor: int, currency: str) -> str` → `"USD 1,234.56"` (always code + space + grouped amount; negative as `"-USD 1,234.56"`).
   - `percent_of(amount_minor: int, pct: Decimal) -> int`: `amount_minor * pct / 100`, round half up (used later for the 1% platform fees).
   - Model mixin/fields: `MoneyField` is **not** a custom field; models declare `<name>_minor = BigIntegerField()` and `currency = CharField(3)`. Provide `money.check_constraints(prefix)` helper returning a `CheckConstraint` list (`currency ~ '^[A-Z]{3}$'`).
   - Floats are rejected everywhere: passing a `float` to `to_minor` or `percent_of` raises `TypeError`.

### Business and validation rules
- Money is stored as `amount_minor: BigInteger` + `currency: char(3)` upper-case ISO-4217 (LI-6).
- Version conflicts always surface as `409 version_conflict`.
- Pagination defaults: 20 per page, max 100.

### Non-functional
- `save_with_version` is atomic at the DB level (single UPDATE), safe under concurrency.

### Out of scope
- Any auth behaviour, user endpoints or admin roles (AUTH). Ledger (FUND-F01).

## 4. Design
- **UUID primary keys** (spec §7) generated in Python so ids exist before insert (needed by the outbox later).
- **Optimistic concurrency via conditional UPDATE**, not `select_for_update`: no lock held across user think time. Rejected: Django's `F('version')` save without checking rowcount (silently loses updates).
- **Cursor pagination** prevents skipped/duplicate rows on inserts; opaque cursor is DRF's base64 position.
- **Static currency table** avoids a dependency; `babel` rejected as too heavy for one lookup.
- **CITEXT** requires `CREATE EXTENSION citext` — add `CITextExtension()` operation in the accounts `0001` migration before the table.

Example list response:
```json
{"results":[{"id":"3f0c...","created_at":"2026-12-02T10:00:00Z"}],"next_cursor":"cD0yMDI2LTEyLTAy"}
```

## 5. Architecture Diagrams

```mermaid
classDiagram
  class BaseModel {
    UUID id
    datetime created_at
    datetime updated_at
  }
  class VersionedModel {
    int version
    save_with_version(expected)
  }
  class User {
    citext email
    str full_name
    str role
    str status
    datetime email_verified_at
    int token_version
    str country
    datetime deleted_at
  }
  BaseModel <|-- VersionedModel
  BaseModel <|-- User
```

```mermaid
sequenceDiagram
  participant S as Service
  participant M as VersionedModel
  participant DB as Postgres
  S->>M: save_with_version(expected=3)
  M->>DB: UPDATE ... SET version=4 WHERE id=? AND version=3
  alt 1 row
    DB-->>M: ok
    M-->>S: version=4
  else 0 rows
    M-->>S: raise VersionConflict(current=5) → 409
  end
```

```mermaid
erDiagram
  USER {
    uuid id PK
    citext email UK
    string role
    string status
    int token_version
    char2 country
  }
```

## 6. Implementation Steps
1. Add `django.contrib.postgres` and `crowdraise.accounts` to `INSTALLED_APPS`; set `AUTH_USER_MODEL`.
2. Write `platform/models.py` (`BaseModel`, `VersionedModel`, `VersionConflict`).
3. Write `accounts/models.py` (`User`, `UserManager`) and the first migration with `CITextExtension()`.
4. Write `platform/pagination.py` and register it in DRF settings; add `invalid_cursor` handling.
5. Write `platform/money.py` with the currency table.
6. Add a test-only app or test models (in `platform/tests/models.py` with `app_label` set via a test settings flag) for `VersionedModel` and pagination tests.
7. Write the Section 7 tests (hypothesis for money properties); run `make test-core`, `make lint`.

## 7. Test Plan (the Implementer must write and run these)

| ID | Scenario | Input | Expected result | Type |
|---|---|---|---|---|
| T01 | UUID and timestamps | Create a test model | `id` is UUID4, `created_at`/`updated_at` set | unit |
| T02 | User email normalised | Create user `A@B.com` then lookup `a@b.com` | Same row; unique violation on second `a@b.com` | unit |
| T03 | User defaults | `create_user("x@y.com", role="founder")` | status `pending_email`, token_version 0 | unit |
| T04 | Version happy path | Save with expected 1 | version becomes 2 in DB and instance | unit |
| T05 | Version conflict | Two instances loaded at v1; first saves; second saves with expected 1 | `VersionConflict`, `details.current_version=2`; through a test view → 409 `version_conflict` | negative |
| T06 | Concurrent version saves | 2 threads save with expected 1 (`transaction=True`) | Exactly one succeeds | integration |
| T07 | Pagination shape | 25 rows, `GET ?limit=10` | 10 results, `next_cursor` non-null; following cursors yield 10, 5, then `next_cursor=null`; no duplicates | integration |
| T08 | Pagination limits | `limit=0`, `limit=101` | 400 `validation_error`, `details.fields.limit` | negative |
| T09 | Invalid cursor | `cursor=garbage` | 400 `invalid_cursor` | negative |
| T10 | Currency validation | `validate_currency("usd")`, `("XXX1")`, `("ZZZ")` | `"USD"`; 400 `invalid_currency` twice | unit |
| T11 | to_minor rounding and precision | `to_minor("10.005","USD")` | 400 `invalid_amount`; `to_minor("10.00","USD")` = 1000; `to_minor("5","JPY")` = 5 | edge |
| T12 | Float rejected | `to_minor(1.5,"USD")`, `percent_of(100, 1.0)` | `TypeError` | negative |
| T13 | percent_of property | hypothesis: amount 0–10^12, pct 0.00–100.00 | Result equals `Decimal` half-up reference; 1% of 10,000,000 = 100,000 | unit |
| T14 | format | `format(123456,"USD")`, `format(-5,"USD")`, `format(5,"JPY")` | `"USD 1,234.56"`, `"-USD 0.05"`, `"JPY 5"` | unit |
| T15 | Regression | PLAT-F02 tests | All pass | integration |

## 8. Definition of Done
- [ ] All tests in Section 7 written and passing
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/plat-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report

Status: ✅ green (2026-12-02). Verified first: no migration existed for any app before this feature.

### Files created/modified
- `apps/core/crowdraise/platform/models.py`: `BaseModel`, `VersionedModel` (+ `save_with_version`), `VersionConflict`.
- `apps/core/crowdraise/accounts/{__init__,apps,models,fields}.py`: `accounts` app; `User`, `UserManager`, `Role`, `UserStatus`, `normalize_email_address`; `CIEmailField` (citext column).
- `apps/core/crowdraise/accounts/migrations/0001_initial.py`: generated, with `CITextExtension()` inserted as the first operation.
- `apps/core/crowdraise/platform/pagination.py`: `CursorPagination` (shape, limit validation, `invalid_cursor`, OpenAPI schema).
- `apps/core/crowdraise/platform/money.py`: currency table and money helpers.
- `apps/core/config/settings.py`: `django.contrib.contenttypes`, `django.contrib.auth`, `django.contrib.postgres`, `crowdraise.accounts`; `AUTH_USER_MODEL = "accounts.User"`; `DEFAULT_PAGINATION_CLASS`; `TEST_MODELS` flag.
- `apps/core/crowdraise/platform/tests/testapp/{apps,models}.py`: test-only models `Note` (BaseModel), `Widget` (VersionedModel), `Payment` (money pair + constraints).
- `apps/core/crowdraise/platform/tests/urls.py`: test views `GET /api/v1/test/notes` (paginated) and `PATCH /api/v1/test/widgets/<id>` (versioned).
- `apps/core/crowdraise/platform/tests/test_base_models_pagination_money.py`, `apps/core/crowdraise/accounts/tests/test_user_model.py`: tests.
- `apps/core/pyproject.toml` (+lock): dev `hypothesis`.
- `pyproject.toml` (root): ruff `extend-exclude = ["**/migrations/*"]` (generated code; mypy still checks it).
- `Makefile`: Core's mypy run sets `DJANGO_TEST_MODELS=true` so the plugin sees the test models.

### Public interface as built
- `BaseModel`: `id` UUID4 (Python-side default), `created_at` (indexed), `updated_at`; `Meta.ordering = ("-created_at", "-id")`. Subclasses that define `Meta` should inherit it (`class Meta(BaseModel.Meta)`) to keep the ordering.
- `VersionedModel.save_with_version(expected_version: int, update_fields: list[str] | None = None) -> None`: one `UPDATE ... SET <fields>, version = version + 1, updated_at = now() WHERE id = %s AND version = %s`. 0 rows → `VersionConflict(current)` (`current_version` is `None` if the row no longer exists). Unknown names in `update_fields` → `ValueError`. Default writes every concrete field except `id`, `version`, `created_at`, `updated_at`.
- `VersionConflict(current_version)`: `DomainError` with code `version_conflict`, 409, the specified message, `details={"current_version": n}`.
- `User` fields exactly as specified; `USERNAME_FIELD = "email"`, `REQUIRED_FIELDS = ["role"]`; `objects.create_user(email, password=None, **fields)` (requires email and role; no password → unusable password), `objects.create_superuser(...)` (defaults role admin, status active, staff, superuser). `str(user)` is the id (no personal data in logs).
- `CursorPagination`: page 20, max 100, `?limit=` and `?cursor=`; body `{"results": [...], "next_cursor": str | null}` (the cursor token only, not a URL); bad `limit` (non-integer, <1, >100) → 400 `validation_error` with `details.fields.limit`; bad cursor → 400 `invalid_cursor`.
- `money`: `validate_currency(code) -> str`, `minor_units(currency) -> int`, `to_minor(amount: Decimal | str | int, currency) -> int`, `from_minor(amount_minor: int, currency) -> Decimal`, `format(amount_minor, currency) -> str`, `percent_of(amount_minor: int, pct: Decimal | int) -> int`, `check_constraints(prefix="") -> list[CheckConstraint]` (checks `<prefix>currency ~ '^[A-Z]{3}$'`, constraint name `<app>_<model>_<prefix>currency_iso4217`), `CURRENCY_MINOR_UNITS`. Floats → `TypeError` (bools too). `to_minor` errors: `invalid_amount` 400 for too many decimals, non-numbers, NaN/Infinity.

### Deviations (with reasons)
1. **`CIEmailField` instead of `CITextField`.** `django.contrib.postgres.fields.CITextField` was removed in Django 5.1; only a stub for old migrations remains and it fails the system check (`fields.E907`). `CIEmailField` is an `EmailField` whose column type is `citext`, so the data model (citext + `CITextExtension` in 0001) is as designed and the DB enforces case-insensitive uniqueness (tested with `bulk_create`, which bypasses `save()`).
2. **Extra DB check constraints on `User`:** `role` in its choices, `status` in its choices, `country` null or `^[A-Z]{2}$`. They enforce the documented rules at the DB level; no behaviour beyond the spec.
3. **`to_minor` precision check is by value:** `"10.000"` USD is accepted (1000) because it has no extra precision; `"10.005"` and `"5.5"` JPY are rejected. Half-up rounding is applied after that check, so it never changes a value. Also accepts `int`.
4. **`percent_of` also accepts `int` pct** (e.g. `percent_of(x, 1)`); floats are still rejected.
5. **Test-only models:** installed when `"pytest" in sys.modules` or `DJANGO_TEST_MODELS=true` (`settings.TEST_MODELS`). pytest-django calls `django.setup()` before any conftest loads, so a conftest cannot add the app. The test app has no migrations; the test DB creates its tables with run-syncdb. It is never installed in a running server.
6. **Currency table:** ISO 4217 active codes with minor units, as a 2026 snapshot (includes e.g. `VED`, `ZWG`, `SLE`, `XCG`; excludes withdrawn `HRK`, `SLL`, `ZWL`, `CUC`, `ANG`, and codes without minor units: metals, SDR, `XTS`, `XXX`).
7. `migrations` folders are excluded from ruff (generated code).

### Tests and real results
- `make test-core` → `63 passed in 3.53s` (29 PLAT-F01/F02 + 34 PLAT-F04 test cases).
- Full suite `make test` → exit 0: Core `63 passed`, AI `2 passed`, realtime `2 passed`.
- `make lint` → exit 0 (mypy strict `Success: no issues found in 37 source files` for Core). `make security` → no fixable vulnerabilities (Core 76 packages).
- Plan IDs: T01 `test_plat_f04_t01_uuid_and_timestamps`; T02 `..._t02_email_normalised_and_case_insensitive_unique`; T03 `..._t03_user_defaults`; T04 `..._t04_version_happy_path`; T05 `..._t05_version_conflict` and `..._t05_version_conflict_through_api` (409 envelope); T06 `..._t06_concurrent_version_saves` (2 threads, barrier, `transaction=True`; exactly one `ok`, one `conflict`); T07 `..._t07_pagination_shape` (25 rows: pages 10/10/5, no duplicates, order matches `-created_at, -id`); T08 `..._t08_pagination_limits` (0, 101, -1, abc); T09 `..._t09_invalid_cursor`; T10–T14 money tests (T13 hypothesis property against an integer-only half-up reference, plus 1% of 10,000,000 = 100,000); T15 = all PLAT-F02 tests still pass.
- Extras: `update_fields` limits columns, conflict on a deleted row, default page size 20, minor-unit table sanity, `from_minor`, money check constraints in the DB, citext column type, citext uniqueness in the DB, country/role constraints, `create_user` validation, `create_superuser`, `str(user)` without personal data, `makemigrations --check` for `accounts`/`platform`.
- Negative check of the migration test: temporarily adding a field to `User` without a migration → `1 failed`; file restored.
- Dev database: `manage.py migrate` applied `accounts.0001_initial` (with the citext extension) cleanly.

### Notes for the next engineer
- Give every model `BaseModel` (or `VersionedModel` for client-edited resources); put `class Meta(BaseModel.Meta)` to keep ordering.
- Versioned endpoints: read `version` from the request body and call `save_with_version(version, update_fields=[...])`; the global handler turns `VersionConflict` into 409.
- Money columns: `<name>_minor = BigIntegerField()` + `currency = CharField(max_length=3)`, `Meta.constraints = [*money.check_constraints()]`; convert at the API edge with `to_minor`/`from_minor`, validate with `validate_currency`.
- List views get the cursor pagination automatically; querysets should be orderable by `created_at`/`id`.
- AUTH: `User.objects.create_user` hashes passwords with Django's default hasher; choose the hasher in AUTH. `is_active` is Django's default property (always True); account state lives in `status`.
- CITEXT needs `CREATE EXTENSION`; managed Postgres must allow it (the dev/CI superuser does).

### Known limitations and follow-ups
- DRF's cursor encodes the position of the first ordering field (`created_at`) plus an offset for ties; this is DRF's standard behaviour and is stable for inserts.
- The currency table needs a review when ISO publishes an amendment (no network lookup by design).
