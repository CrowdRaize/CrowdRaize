# ONBD-F01: Role profiles and completeness

Module: ONBD (Profile Onboarding & User Verification)   Order: 1 of 10   Size: M
Depends on: AUTH-F04   Unlocks: ONBD-F02, ONBD-F05, ONBD-F08

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/onbd-module.md` (including "Assumptions about AUTH") and the Implementation Reports of AUTH-F04, PLAT-F04, PLAT-F06, PLAT-F07, PLAT-F11 and PLAT-F19. Reuse `BaseModel`, `DomainError`, `audit.record`, `events.emit`, `EncryptedTextField`, `seed.register` and the AUTH permission classes. Do not duplicate them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All ONBD tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Every founder, investor and engineer gets a profile that holds who they are (basics) and what they bring (background, skills, startup or investment history). The profile is editable at any time, validated on the server, and reports a completeness percentage and the missing fields so the UI can nudge users to finish it (spec FR2.1.2, LI-3, §7).

## 2. Context From Earlier Work
- PLAT-F04: `BaseModel`, `accounts.User` with `full_name`, `role`, `status`, `country` (CharField(2) null). Role values `founder, investor, engineer, admin`.
- PLAT-F06: `audit.record(...)`, `audit.pii.assert_no_pii`. PLAT-F07: `events.emit(type, payload, dedupe_key=None)` inside a transaction.
- PLAT-F11: `EncryptedTextField` (AES-256-GCM, not queryable).
- PLAT-F19: `seed.register(name, fn, depends, profiles)`, demo users from seeder `platform.users`.
- PLAT-F02: `DomainError(code, message, details, status)`, error envelope with `details.fields`.
- AUTH-F04: `JWTAuthentication` and `IsActiveUser` are the DRF defaults; the access gate lets non-active users call `/api/v1/onboarding/*`; views can set `gate_exempt = True`. `HasRole(*roles)`.
- If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional (spec FR2.1.2, LI-3, §7)
1. New Django app `crowdraise.onboarding` (add to `INSTALLED_APPS`). Modules inside: `models.py`, `profiles.py` (profile service), `completeness.py`, `constants.py`, `api/`, `seeds.py`.
2. `constants.py`:
   - `INDUSTRIES = ("fintech","healthtech","edtech","agritech","ecommerce","logistics","saas","ai_ml","cleantech","media","gaming","proptech","other")`
   - `STAGES = ("idea","mvp","early_revenue","growth")`, `RISK_APPETITES = ("low","medium","high")`, `INVESTOR_TYPES = ("angel","vc","corporate","other")`, `STARTUP_OUTCOMES = ("active","acquired","closed","exited","other")`
   - `US_STATES`: the 50 states plus `DC` as USPS codes (also accept `PR`, `GU`, `VI`, `AS`, `MP` territories) (A).
3. Models (all inherit `BaseModel`):

   **PersonalDetails** (basics that do not live on `User`): `user` OneToOne User CASCADE, `state` CharField(2) blank, `phone` `EncryptedTextField` null, `date_of_birth` `EncryptedTextField` null (ISO date string).

   **FounderProfile**: `user` OneToOne, `headline` CharField(120) blank, `background` TextField(≤2000) blank, `skills` JSONField list default [], `education` JSONField list default [], `startup_history` JSONField **null** (null = never answered, `[]` = "no previous startups"), `links` JSONField dict default {}, `completeness_pct` PositiveSmallIntegerField default 0, `completed_at` DateTimeField null.

   **InvestorProfile**: `user` OneToOne, `background` TextField blank, `investor_type` CharField choices `INVESTOR_TYPES` blank, `industries` JSONField list default [], `stages` JSONField list default [], `ticket_min_minor` BigIntegerField null, `ticket_max_minor` BigIntegerField null, `currency` CharField(3) default `USD`, `risk_appetite` CharField choices blank, `portfolio_history` JSONField list default [], `completeness_pct`, `completed_at`.

   **EngineerProfile**: `user` OneToOne, `headline`, `background`, `skills`, `links`, `completeness_pct`, `completed_at`.

   Profiles are created lazily on first `GET` or `PATCH` (get-or-create by role). Admin users have no profile (`403 forbidden_role` on these endpoints).
4. Field set per role (the API uses flat field names; the same names are used by F02 `step_incomplete`, F03/F04 suggestions and `missing_fields`):

   | Field | Founder | Investor | Engineer | Stored on | Validation |
   |---|---|---|---|---|---|
   | full_name | ✓ | ✓ | ✓ | User.full_name | 2–120 chars, trimmed |
   | country | ✓ | ✓ | ✓ | User.country | ISO-3166 alpha-2 (bundle the list), upper-cased |
   | state | ✓ | ✓ | ✓ | PersonalDetails | in `US_STATES`; required when country = `US`; must be empty otherwise (`""` stored) |
   | phone | ✓ | ✓ | ✓ | PersonalDetails (encrypted) | optional; spaces, dashes and brackets removed; a bare 10-digit number gets `+1`; then `^\+[1-9]\d{6,14}$` |
   | date_of_birth | ✓ | ✓ | ✓ | PersonalDetails (encrypted) | `YYYY-MM-DD`, not in the future, age ≥ 18 today (UTC) else `under_age` field error "You must be at least 18 to use CrowdRaise." |
   | headline | ✓ | | ✓ | profile | ≤120 |
   | background | ✓ | ✓ | ✓ | profile | ≤2000 |
   | skills | ✓ | | ✓ | profile | ≤30 items, each 1–40 chars trimmed, case-insensitive duplicates removed (keep first) |
   | education | ✓ | | | profile | ≤10 items `{institution (1–200, required), degree (≤200), year (int 1950..current year+6, optional)}` |
   | startup_history | ✓ | | | profile | null or ≤20 items `{name (1–200, required), role (≤100), years (decimal 0–60, step 0.5), outcome (STARTUP_OUTCOMES)}` |
   | links | ✓ | | ✓ | profile | object with optional keys `linkedin`, `website`, `github`; each a valid `https://` URL ≤ 300 chars; `linkedin` host ends with `linkedin.com`, `github` host is `github.com` or ends with `.github.com`; unknown keys rejected |
   | investor_type | | ✓ | | profile | `INVESTOR_TYPES` |
   | industries, stages, ticket_min_minor, ticket_max_minor, currency, risk_appetite | | ✓ | | profile | owned by ONBD-F05; in F01 accept them with simple type checks only (list of strings, ints, 3-letter code, choice); F05 adds the full rules and the change event |
   | portfolio_history | | ✓ | | profile | ≤50 items `{company (1–200, required), year (1950..current year), amount_minor (int > 0, optional), currency (ISO-4217 via `money.validate_currency`, required when amount given)}` |

   Fields not in the caller's role column → `400 validation_error` with `details.fields.<name> = ["This field is not part of a <role> profile."]`. Unknown names → same error ("Unknown field."). Lists are replaced as a whole (no item-level patching).
5. Profile service `crowdraise/onboarding/profiles.py`:
   - `get_profile(user) -> ProfileView` (dataclass: `role`, `profile: dict` of every field for the role with current values, `completeness_pct`, `missing_fields: list[str]`).
   - `update_profile(user, data: dict, *, actor, source: str = "user") -> ProfileView`: validates every field (collect all field errors, raise once), writes in one transaction (`select_for_update` on the profile row), recomputes completeness, emits events (rule below), returns the new view. `source` ∈ `user`, `interview`, `cv` (stored in the event payload; F03/F04 pass theirs).
   - `completeness(user) -> tuple[int, list[str]]` (pct and missing fields; used by MATCH, DASH and others).
   - `validate_fields(role, data) -> dict` (pure; returns cleaned values or raises `DomainError("validation_error", ..., {"fields": {...}}, 400)`), reused by F03/F04 to check suggestions.
6. Completeness `crowdraise/onboarding/completeness.py`: `compute(role, values: dict) -> (pct: int, missing: list[str])`. A field counts as filled when non-empty (`startup_history` counts when not null, even `[]`; `links` when at least one key; ticket range when both ends set; `state` only counts for US, and for non-US users `country` alone earns the location weight). Weights (each role sums to 100):

   | Founder | | Investor | | Engineer | |
   |---|---|---|---|---|---|
   | full_name | 10 | full_name | 10 | full_name | 10 |
   | country + state | 5 | country + state | 5 | country + state | 10 |
   | date_of_birth | 5 | date_of_birth | 5 | date_of_birth | 10 |
   | phone | 5 | phone | 5 | phone | 5 |
   | headline | 10 | background | 15 | headline | 15 |
   | background | 20 | investor_type | 10 | background | 20 |
   | skills | 10 | industries | 10 | skills | 20 |
   | education | 10 | stages | 10 | links | 10 |
   | startup_history | 10 | ticket range (`ticket_min_minor`) | 10 | | |
   | links | 15 | risk_appetite | 10 | | |
   | | | portfolio_history | 10 | | |

   `pct = round_half_up(filled_weight)` (integer). `missing_fields` lists unfilled field names in table order (for the location row list `country` if empty, else `state`).
7. Events (inside the write transaction, after a real change only):
   - `profile.updated` `{user_id, role, changed_fields: [names], source}` whenever at least one stored value changed. No event when nothing changed.
   - `profile.completed` `{user_id, role}` the first time `completeness_pct` reaches 100 (set `completed_at`; never emitted again even if it drops and returns to 100). Dedupe key `profile.completed:{user_id}`.
   - Payloads carry field names only, never values (PII rule).
8. Endpoints (`crowdraise/onboarding/api/`), base `/api/v1/onboarding/`, authenticated, roles founder/investor/engineer (`HasRole`), allowed for non-active users by the access gate (not `IsActiveUser`; status may be `pending_onboarding`, `pending_verification`, `rejected` or `active`):
   - `GET /profile` → `200 {"role","profile":{...},"completeness_pct","missing_fields"}`. Dates as `YYYY-MM-DD`; money as `_minor` ints with `currency`.
   - `PATCH /profile` partial body with any subset of the role's fields → same shape. Errors: `400 validation_error` with `details.fields`.
   - Suspended and deactivated users are already blocked by AUTH; do not add checks.
9. Audit: none for profile edits (they are user content, not one of §6.3's audited actions) (A). Log `onboarding.profile_updated` at INFO with `user_id` and `changed_fields` only.
10. Seeder `onboarding.profiles` (depends `platform.users`, profiles demo and test) fills complete profiles (100 %) for the active demo users: founders with US basics (state `CA`, fictional phone `+14155550100`, DOB `1990-01-15`), skills, one education row and one startup history row; investors with industries `["fintech","saas"]`, stages `["mvp","early_revenue"]`, ticket 25,000.00–250,000.00 USD (`2500000`–`25000000` minor), risk `medium`; the engineer with headline, skills and a GitHub link. `pending@demo.crowdraise.app` gets basics only. Idempotent.

### Business and validation rules
- Only the caller's own profile is readable or writable through these endpoints (there is no `{user_id}` route).
- Role-specific schema; unknown or foreign fields → `400 validation_error`.
- `INDUSTRIES` is the fixed list above.
- Age ≥ 18 (module rule 2); state is a USPS code and is required for US residents.
- `profile.updated` on every real change; `profile.completed` once, the first time completeness reaches 100.
- Phone and date of birth are encrypted at rest and never logged, audited or put in event payloads.

### Non-functional
- `GET /profile` ≤ 3 queries. `PATCH` validates before taking the row lock.
- OpenAPI (drf-spectacular): one request/response schema per role using `oneOf` with discriminator `role`, plus examples for `validation_error` and `under_age`.

### Out of scope
- Wizard steps and status changes (F02). Full preference rules and `profile.preferences_changed` (F05). Profile pages of other users (later modules show public founder/investor data through their own serializers).

## 4. Design
- **Flat field names across User, PersonalDetails and the role profile** keep the API simple for the frontend, the AI suggestion schemas and the CV diff. The service maps each name to its storage. Rejected: nested `basics`/`profile` objects (the FE spec, AI schemas and CV diff all use flat keys).
- **Separate `PersonalDetails` model** keeps encrypted PII out of the profile tables that later modules read for matching and pitch context.
- **`startup_history` null vs `[]`** distinguishes "not answered" from "no previous startups", so the wizard step can complete for first-time founders.
- Example:
```json
PATCH /api/v1/onboarding/profile
{"full_name":"Ada Founder","country":"US","state":"CA","date_of_birth":"1992-04-01","headline":"Fintech builder","skills":["Python","go-to-market"]}
200 {"role":"founder","profile":{"full_name":"Ada Founder","country":"US","state":"CA","phone":null,"date_of_birth":"1992-04-01","headline":"Fintech builder","background":"","skills":["Python","go-to-market"],"education":[],"startup_history":null,"links":{}},"completeness_pct":45,"missing_fields":["phone","background","education","startup_history","links"]}
```

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant C as Client
  participant V as ProfileView
  participant S as profiles.update_profile
  participant DB as Postgres
  participant E as events
  C->>V: PATCH /onboarding/profile
  V->>S: data, actor
  S->>S: validate_fields(role, data)
  S->>DB: lock profile, write User / PersonalDetails / profile
  S->>S: completeness.compute
  S->>E: profile.updated (+ profile.completed first time)
  S-->>V: ProfileView
  V-->>C: 200 profile + completeness + missing
```

```mermaid
erDiagram
  USER ||--o| PERSONAL_DETAILS : basics
  USER ||--o| FOUNDER_PROFILE : has
  USER ||--o| INVESTOR_PROFILE : has
  USER ||--o| ENGINEER_PROFILE : has
```

## 6. Implementation Steps
1. Create the app, constants (with the ISO-3166 country list and `US_STATES`), models and migration.
2. Write `validate_fields` per role with collected field errors, including phone normalisation and the age check.
3. Write `completeness.compute` with the weight table.
4. Write `get_profile` / `update_profile` with lazy creation, locking, change detection and events.
5. Add the views, serializers and URLs under `/api/v1/onboarding/`; check the OpenAPI output.
6. Add the seeder `onboarding.profiles`.
7. Run `make lint` and `make test`; do the manual checks in Section 7.

## 7. Done when
- [ ] Migrations apply on a fresh database (`make migrate`) and `make lint` is clean.
- [ ] `make test` passes with no failures (no new tests are required for this feature).
- [ ] Manual check: as a `pending_onboarding` founder from `seed --profile test`, `GET /api/v1/onboarding/profile` returns 200 with `completeness_pct` and `missing_fields`; a `PATCH` with `ticket_min_minor` returns `400 validation_error` naming that field; a `PATCH` with a DOB 17 years ago returns the `under_age` field error.
- [ ] Manual check: the phone and date of birth columns in Postgres hold `v1:` ciphertext, not plain values.
- [ ] `seed --profile demo` twice leaves every active demo user at 100 % and creates nothing new the second time.
- [ ] `/api/v1/schema` lists both endpoints with role-specific schemas.

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/onbd-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] `progress.md` updated
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report (left blank; the Implementer fills this in)
- Files created/modified (with one-line purpose each)
- Public interface as actually built (signatures/routes), including any deviations from Section 4 and why
- Commands run and real results (`make lint`, `make test` summary line, manual checks)
- Notes for the next engineer: how to call and extend this feature, pitfalls
- Known limitations and follow-ups
