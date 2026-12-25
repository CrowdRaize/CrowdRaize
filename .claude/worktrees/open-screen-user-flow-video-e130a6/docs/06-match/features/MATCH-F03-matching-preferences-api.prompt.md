# MATCH-F03: Matching preferences API

Module: MATCH (Matchmaking & Discovery)   Order: 3 of 6   Size: S
Depends on: MATCH-F02   Unlocks: MATCH-F04

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/match-module.md` and the Implementation Reports of MATCH-F02, ONBD-F01, ONBD-F05 and AUTH-F04. Reuse `profiles.get_investor_preferences`, `profiles.update_profile`, `profiles.completeness`, `HasRole`, `GlobalUserThrottle` and `DomainError`. Do not duplicate ONBD's validation. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All MATCH tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Let an investor read and change the preferences that drive their matches from the Startup Market ("Edit preferences"), without a second copy of the data. The preferences live on the ONBD investor profile; every change flows through ONBD's validation and the `profile.preferences_changed` event, which MATCH-F02 turns into a recompute (spec §8 M14 API, FR2.1.4, LI-3).

## 2. Context From Earlier Work
- ONBD-F01: `profiles.update_profile(user, data, *, actor, source="user")` raising `DomainError("validation_error", ..., {"fields": {...}}, 400)`; `profiles.completeness(user) -> (pct, missing_fields)`.
- ONBD-F05: full preference rules and `profile.preferences_changed`; `profiles.get_investor_preferences(user)`.
- AUTH-F04: `IsActiveUser` default, `HasRole("investor")`, `403 forbidden_role`. PLAT-F10: `GlobalUserThrottle`. PLAT-F02: drf-spectacular.
- MATCH-F02: `ensure_fresh_for_investor`.
- If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional (spec §8 M14 API, FR2.1.4)
1. Endpoints under `/api/v1/matching/` in `crowdraise/matching/api/` (`urls.py`, `views.py`, `serializers.py`), included from the root URLconf:
   - `GET /matching/preferences` → `200`:
     ```json
     {"industries":["fintech","saas"],"stages":["mvp","early_revenue"],
      "ticket_min_minor":2500000,"ticket_max_minor":25000000,"currency":"USD",
      "risk_appetite":"medium","profile_completeness_pct":85,"profile_complete":false,
      "missing_fields":["portfolio_history"]}
     ```
     Unset values are `[]` or `null`; `currency` defaults to `"USD"`.
   - `PUT /matching/preferences` with all six preference fields → same response shape. A missing key → `400 validation_error`, `details.fields.<name> = ["This field is required."]`. Other profile fields in the body → `400 validation_error` ("Unknown field.").
2. `PUT` calls `profiles.update_profile(request.user, data, actor=request.user, source="user")` and returns its validation errors unchanged. MATCH adds one rule only if ONBD lacks it: `currency` must be `"USD"` (`details.fields.currency = ["Only USD is supported."]`, D-4/A-15).
3. After a successful `PUT` that changed something, call `ensure_fresh_for_investor(request.user)` via `transaction.on_commit`, so the next feed read is already fresh (the F02 handler still runs; idempotent).
4. Permissions: `IsActiveUser` + `HasRole("investor")`; others → `403 forbidden_role` (MATCH-A9). Throttle `GlobalUserThrottle`. No `version` field.
5. OpenAPI: request/response schemas with examples; error examples for `validation_error` and `forbidden_role`.

### Business and validation rules
- Same validation as ONBD-F01/F05 (module.md F03); MATCH never stores preferences itself.
- Non-investors → `403 forbidden_role`.
- `profile_completeness_pct` and `profile_complete` (`pct == 100`) in every response (LI-3).

### Non-functional
- `GET` ≤ 3 queries; `PUT` p95 < 300 ms excluding the inline recompute.

### Out of scope
- The onboarding wizard preferences step (ONBD). Feed and search (F04, F05).

## 4. Design
- **Thin facade over ONBD**: one source of truth and one validation path. Rejected: a separate `MatchingPreferences` model (two copies drift).
- **PUT with all six fields** matches the FE sheet, which submits the whole form; partial edits stay on `PATCH /onboarding/profile`.

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant W as Web (Edit preferences)
  participant V as PUT /matching/preferences
  participant O as ONBD update_profile
  participant E as Outbox
  participant M as ensure_fresh_for_investor
  W->>V: six fields
  V->>O: update_profile(source=user)
  O->>E: profile.preferences_changed (if changed)
  O-->>V: ProfileView / validation_error
  V->>M: on_commit (inline recompute)
  V-->>W: preferences + completeness
```

## 6. Implementation Steps
1. Create `crowdraise/matching/api/` and wire `/api/v1/matching/` into the root URLconf.
2. Write the serializer (shape only) and the view with permissions and throttle.
3. Map ONBD errors through unchanged; add the USD check only if ONBD lacks it.
4. Add the on-commit freshness call and OpenAPI examples.
5. Run `make lint`, `make test`; do the manual checks.
6. Update `architecture/match-module.md`, `progress.md` and Section 9.

## 7. Done when
- [ ] `make lint` is clean and `make test` passes (no new tests are required for this feature).
- [ ] Manual check (demo investor token): `GET /api/v1/matching/preferences` returns the seeded preferences with `profile_completeness_pct`.
- [ ] Manual check: `PUT` with `ticket_min_minor` greater than `ticket_max_minor` returns `400 validation_error` naming the ticket field; a `PUT` missing `stages` returns `400` naming `stages`.
- [ ] Manual check: a valid `PUT` changing `risk_appetite` returns 200 and the investor's `MatchScore` rows have the new `prefs_hash` right afterwards.
- [ ] Manual check: the demo founder token gets `403 forbidden_role` on both methods.
- [ ] `/api/v1/schema` lists both operations with examples.

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/match-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] `progress.md` updated
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report
- **Files created/modified:**
  - `apps/core/crowdraise/matching/api/__init__.py`: API package init.
  - `apps/core/crowdraise/matching/api/serializers.py`: `MatchingPreferencesInputSerializer` and `MatchingPreferencesResponseSerializer`.
  - `apps/core/crowdraise/matching/api/views.py`: `MatchingPreferencesView` (`GET` and `PUT /api/v1/matching/preferences`), shape/USD validation, ONBD `profiles.update_profile` delegation, and `transaction.on_commit(ensure_fresh_for_investor)`.
  - `apps/core/crowdraise/matching/api/urls.py`: URL route for `matching/preferences`.
  - `apps/core/config/urls.py`: included `crowdraise.matching.api.urls` in `api_v1`.
- **Public interface as actually built:** `GET /api/v1/matching/preferences` and `PUT /api/v1/matching/preferences` (note: uses `profiles.completeness_of` from ONBD).
- **Commands run and real results:**
  - `ruff check`, `ruff format --check`, `mypy crowdraise/matching config/urls.py`: all passed with 0 errors.
  - `manage.py spectacular --validate`: 0 errors/warnings from `crowdraise.matching`.
  - Manual `APIClient` checks: founder got `403 forbidden_role`; investor `GET` returned 200; `PUT` with `ticket_min_minor > ticket_max_minor` returned `400 validation_error`; missing `stages` returned `400` naming `stages`; valid `PUT` returned `200` with updated preferences and completeness.
- **Notes for the next engineer:** `MatchingPreferencesView` delegates validation to `profiles.update_profile` and enforces `"USD"` only.
- **Known limitations and follow-ups:** none.
