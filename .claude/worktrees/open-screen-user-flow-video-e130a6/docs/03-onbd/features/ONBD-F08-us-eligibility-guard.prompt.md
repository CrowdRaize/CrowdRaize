# ONBD-F08: US eligibility guard

Module: ONBD (Profile Onboarding & User Verification)   Order: 8 of 10   Size: S
Depends on: ONBD-F01   Unlocks: ONBD-F13, FUND-F04, MILE-F04, MKT-F04

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/onbd-module.md` and the Implementation Reports of ONBD-F01, AUTH-F04 and PLAT-F02. Reuse `DomainError`, `HasRole`/`IsActiveUser` and `profiles.get_profile`. Do not duplicate them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All ONBD tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Investing, funding, payouts and marketplace purchases are open to US residents only in the pilot (spec LI-5, A-15). This feature gives every money endpoint one ready-made permission and helper that checks the user's country and state and answers with a clear, consistent error the frontend can turn into a banner.

## 2. Context From Earlier Work
- ONBD-F01: `User.country`, `PersonalDetails.state`, constants `US_STATES`.
- PLAT-F02/F04: `DomainError`, error envelope. Setting `FINANCIAL_SUPPORTED_COUNTRIES` is an environment value, default `US` (A-15), read from Django settings.
- AUTH-F04: DRF permission conventions (`IsActiveUser` is the default; a permission class in a view's `permission_classes` runs after it).
- If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional (spec LI-5, module rule 11)
1. Settings: `FINANCIAL_SUPPORTED_COUNTRIES` (env, comma list of ISO alpha-2 codes, default `US`) exposed as `settings.FINANCIAL_SUPPORTED_COUNTRIES` (tuple). Add to `infra/.env.example` with a comment. Validate at startup (unknown code → `ImproperlyConfigured`).
2. Module `crowdraise/onboarding/eligibility.py`:
   ```python
   @dataclass(frozen=True)
   class Eligibility:
       eligible: bool
       reason: str | None        # None | "country_required" | "country_not_supported" | "state_required"
       country: str | None
       supported_countries: tuple[str, ...]
   def check(user) -> Eligibility
   def assert_financial_eligible(user) -> None   # raises the DomainErrors below
   class require_financial_eligibility(BasePermission): ...   # DRF permission class (lower-case name kept: it is used as `permission_classes = [IsActiveUser, require_financial_eligibility]`)
   ```
   Rules: no `country` → `country_required`; country not in the supported list → `country_not_supported`; country `US` with an empty `PersonalDetails.state` → `state_required`; else eligible. Admin users are not subject to the check (return eligible; admin money actions are not user financial actions).
3. Errors (all `403`, envelope as usual):
   - `country_required`: message "Add your country in your profile to use payments and investments." `details = {"country": null, "supported_countries": ["US"]}`.
   - `country_not_supported`: message "Investing and fundraising on CrowdRaise are currently available to US residents only." `details = {"country": "<code>", "supported_countries": [...]}`.
   - `state_required`: message "Add your US state in your profile to continue." `details = {"country": "US", "supported_countries": [...]}`.
   The permission class raises these `DomainError`s (so the code is the specific one, not a generic `permission_denied`).
4. `GET /api/v1/onboarding/eligibility` (authenticated, any non-admin role, gate-exempt for non-active users) → `200 {"eligible","reason","country","state","supported_countries","message"|null}`. This lets screens show the banner before the user clicks a money action (answers the FE `FinancialEligibilityBanner`).
5. Documentation: in the module docstring list the endpoint families that must use it (FUND, MILE, DIST, MKT money endpoints); later feature files name it explicitly.
6. The check reads the current stored values on every call (no caching) so a profile fix takes effect immediately.

### Business and validation rules
- `country ∈ FINANCIAL_SUPPORTED_COUNTRIES`, else `403 country_not_supported` (module rule 11).
- No country → `403 country_required`. `FINANCIAL_SUPPORTED_COUNTRIES=US` by default (A-15); state is required for US users.
- Only money endpoints use the guard; browsing and onboarding do not.

### Non-functional
- `check(user)` costs at most one extra query (PersonalDetails) and none when the country is missing or unsupported.

### Out of scope
- Startup incorporation checks (PITCH). Accreditation (F13). Applying the permission to money endpoints (those features do it).

## 4. Design
- **Specific error codes through the permission class** give the frontend three distinct banners without parsing messages.
- **Setting via environment**, not a platform setting: it is a legal fence, changed only with a deploy (A-15). Rejected: a Super Admin switch (too easy to flip).
- Example:
```json
GET /api/v1/onboarding/eligibility
200 {"eligible":false,"reason":"country_not_supported","country":"PK","state":"","supported_countries":["US"],"message":"Investing and fundraising on CrowdRaise are currently available to US residents only."}
```

## 5. Architecture Diagrams

```mermaid
flowchart TD
  U[User calls a money endpoint] --> A{admin?}
  A -->|yes| OK[allowed]
  A -->|no| C{country set?}
  C -->|no| E1[403 country_required]
  C -->|yes| S{in supported list?}
  S -->|no| E2[403 country_not_supported]
  S -->|yes| ST{state set?}
  ST -->|no| E3[403 state_required]
  ST -->|yes| OK2[allowed]
```

## 6. Implementation Steps
1. Add the setting and its startup validation.
2. Write `check`, `assert_financial_eligible` and the permission class.
3. Add `GET /onboarding/eligibility` with OpenAPI examples.
4. Run `make lint` and `make test`; do the manual checks.

## 7. Done when
- [ ] `make lint` clean; `make test` passes.
- [ ] Manual check: users with no country, country `PK`, country `US` without state, and country `US` with state `CA` get `country_required`, `country_not_supported`, `state_required` and `eligible: true` from `GET /onboarding/eligibility`.
- [ ] Manual check in the Django shell: a dummy view using `[IsActiveUser, require_financial_eligibility]` returns the matching 403 code for each of the first three users.
- [ ] Manual check: with `FINANCIAL_SUPPORTED_COUNTRIES=US,CA`, a `CA` user with no state is eligible (state is required for US users only).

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
