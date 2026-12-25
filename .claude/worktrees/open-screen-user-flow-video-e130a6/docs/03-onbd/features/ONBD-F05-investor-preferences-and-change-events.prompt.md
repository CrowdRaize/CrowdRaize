# ONBD-F05: Investor preferences and change events

Module: ONBD (Profile Onboarding & User Verification)   Order: 5 of 10   Size: S
Depends on: ONBD-F01   Unlocks: MATCH-F01

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/onbd-module.md` and the Implementation Reports of ONBD-F01 and PLAT-F07. Extend `profiles.validate_fields` and `profiles.update_profile` from ONBD-F01; do not create a second write path. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All ONBD tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
An investor's stated preferences (industries, stages, cheque size, currency and risk appetite) decide how startups are sorted and filtered for them (MATCH) and give context to the AI panels (ADVS, MENT). This feature gives those preferences their full validation, a read model other modules can call, and an event whenever they really change so matches are recomputed. Preferences never turn AI output into a personal investment recommendation (spec FR2.1.4, LI-11).

## 2. Context From Earlier Work
- ONBD-F01: `InvestorProfile` fields `industries`, `stages`, `ticket_min_minor`, `ticket_max_minor`, `currency`, `risk_appetite` (accepted with type checks only), `profiles.validate_fields`, `profiles.update_profile` (emits `profile.updated` with `changed_fields`), constants `INDUSTRIES`, `STAGES`, `RISK_APPETITES`.
- PLAT-F04: `money.validate_currency(code)`. PLAT-F07: `events.emit`.
- If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional (spec FR2.1.4, module rule 5)
1. Preference fields: `industries`, `stages`, `ticket_min_minor`, `ticket_max_minor`, `currency`, `risk_appetite`. Full validation added to `validate_fields` for role investor (collected field errors, `400 validation_error`):

   | Field | Rule | Error message |
   |---|---|---|
   | industries | list of 1–10 distinct values from `INDUSTRIES` | "Choose between 1 and 10 industries." / "Unknown industry." |
   | stages | list of 1–4 distinct values from `STAGES` | "Choose at least one stage." |
   | ticket_min_minor | int > 0 | "Minimum must be more than 0." |
   | ticket_max_minor | int ≥ ticket_min_minor | "Maximum must be at least the minimum." |
   | currency | `money.validate_currency`; must be `USD` while `FINANCIAL_SUPPORTED_COUNTRIES = US` (A) | "Only US dollars are supported." |
   | risk_appetite | one of `RISK_APPETITES` | "Choose your risk appetite." |

   The min/max check uses the merged value (stored value for the side not in the request). Lists are stored de-duplicated and in the order of the constant (stable for change detection).
2. Read model in `crowdraise/onboarding/profiles.py`:
   ```python
   @dataclass(frozen=True)
   class InvestorPreferences:
       user_id: UUID
       industries: tuple[str, ...]
       stages: tuple[str, ...]
       ticket_min_minor: int | None
       ticket_max_minor: int | None
       currency: str
       risk_appetite: str | None
       updated_at: datetime
   def get_investor_preferences(user) -> InvestorPreferences | None
   ```
   Returns `None` for non-investors and for investors who have set none of the six fields. One query.
3. Change event: inside `update_profile`, for investors, compute which of the six fields changed (stored value before vs after normalisation). When at least one changed, emit `profile.preferences_changed` `{"user_id","changed_fields":[...]}` in the same transaction, in addition to `profile.updated`. No event when values are re-sent unchanged. The payload never contains the values.
4. Founder and engineer profile changes never emit `profile.preferences_changed` (founder industry-related edits emit `profile.updated` only).
5. Sub-resource endpoint `GET /api/v1/onboarding/preferences` (role investor; others `403 forbidden_role`) → `200 {"industries","stages","ticket_min_minor","ticket_max_minor","currency","risk_appetite","updated_at"}` (empty lists and nulls when not set). Writes stay on `PATCH /onboarding/profile` so there is one write path (A).
6. AI context helper `profiles.preferences_context(user) -> str | None`: a short neutral sentence for AI prompts, e.g. "Stated interests: fintech, saas; stages: mvp, early revenue; typical cheque USD 25,000–250,000; risk appetite: medium." Later modules pass it inside a `<data>` block. Document in the docstring that it is context only and must never be used to tell the investor what to invest in (LI-11).

### Business and validation rules
- Investor ticket range: `0 < ticket_min ≤ ticket_max`, one currency; `industries` 1–10 values; `stages` 1–4 values (module rule 5).
- The event is emitted only when a value actually changes.
- Founder profile changes emit `profile.updated` only.
- Preferences feed sorting/filtering and AI context only; they never produce a personalised recommendation (LI-11).

### Non-functional
- `get_investor_preferences` is a single indexed query; MATCH may call it per request.

### Out of scope
- Match recompute (MATCH-F02 subscribes to the event). Preference UI (frontend engineer).

## 4. Design
- **Preferences stay on `InvestorProfile`**, with their own read model and event, instead of a separate table: one write path, one transaction, simple completeness. Rejected: a separate `InvestorPreferences` table (two writes to keep in sync).
- Example event:
```json
{"type":"profile.preferences_changed","payload":{"user_id":"a3f1...","changed_fields":["industries","ticket_max_minor"]}}
```

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant C as Investor client
  participant P as profiles.update_profile
  participant E as events
  participant M as MATCH (later)
  C->>P: PATCH /onboarding/profile {industries, ticket_max_minor}
  P->>P: validate (1–10 industries, min ≤ max, USD)
  P->>P: diff before/after
  P->>E: profile.updated + profile.preferences_changed
  E-->>M: recompute matches for user
```

## 6. Implementation Steps
1. Add the full preference validation to `validate_fields` (investor role).
2. Add normalisation, change detection and the event in `update_profile`.
3. Add `InvestorPreferences`, `get_investor_preferences`, `preferences_context`.
4. Add `GET /onboarding/preferences`.
5. Run `make lint` and `make test`; do the manual checks.

## 7. Done when
- [ ] `make lint` clean; `make test` passes.
- [ ] Manual check: an investor `PATCH` with `ticket_min_minor` greater than `ticket_max_minor` returns `400` naming `ticket_max_minor`; 11 industries returns `400`.
- [ ] Manual check: changing `industries` creates one `profile.preferences_changed` outbox row with `changed_fields=["industries"]`; sending the same values again creates none.
- [ ] Manual check: `GET /onboarding/preferences` as a founder returns `403 forbidden_role`.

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
