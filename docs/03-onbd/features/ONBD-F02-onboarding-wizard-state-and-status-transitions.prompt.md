# ONBD-F02: Onboarding wizard state and status transitions

Module: ONBD (Profile Onboarding & User Verification)   Order: 2 of 10   Size: M
Depends on: ONBD-F01   Unlocks: ONBD-F03, ONBD-F04, ONBD-F06

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/onbd-module.md` and the Implementation Reports of ONBD-F01, AUTH-F04 and AUTH-F07. Reuse `profiles.get_profile`, `profiles.validate_fields`, `accounts.set_status` and `auth.register_next_step_resolver`. Do not duplicate them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All ONBD tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
New users move through a short, role-specific step wizard before they can use the platform. The wizard records which steps are done, tells the client which step comes next, and moves the account from `pending_onboarding` to `pending_verification` once every required step except identity is done. `GET /auth/me` returns the right `next_step` so web and mobile can route the user (spec FR2.1.1, §6.1 access gate).

## 2. Context From Earlier Work
- ONBD-F01: `profiles.get_profile(user)` (flat `profile` dict, `missing_fields`), `profiles.validate_fields(role, data)`, the field names per role, `crowdraise.onboarding` app.
- AUTH-F04: `auth.register_next_step_resolver(fn)` — the resolver returns a string or `None`; AUTH already returns `verify_email` for `pending_email`. `GET /api/v1/auth/me` includes `next_step`.
- AUTH-F07: `accounts.set_status(user, new_status, actor, reason=None)`; allowed transitions include `pending_onboarding → pending_verification`; illegal ones raise `409 invalid_status_transition`. It audits and emits `user.status_changed`.
- If any of these is missing or named differently, stop and report (see "Assumptions about AUTH" in the architecture file).

## 3. Requirements

### Functional (spec FR2.1.1, module rules 1–3)
1. Model `OnboardingState(BaseModel)` in `crowdraise.onboarding`: `user` OneToOne CASCADE, `role` CharField, `steps` JSONField (ordered list `[{"key","status","updated_at"}]`), `current_step` CharField(32) blank, `completed_at` DateTimeField null (set when the account moves to `pending_verification`). Created lazily (get-or-create) with all steps `pending`.
2. Steps per role (exact order) and step statuses `pending | completed | skipped`:

   | Role | Steps |
   |---|---|
   | founder | `basics`, `background`, `startup_history`, `cv`, `identity` |
   | investor | `basics`, `background`, `preferences`, `cv`, `identity` |
   | engineer | `basics`, `background`, `identity` |

   `cv` is optional (may be `skipped`); every other step is required. `identity` is never completed through this feature's endpoints: ONBD-F06 marks it `completed` on submission and ONBD-F07 resets it to `pending` on rejection or a document request.
3. Required fields to complete each step (checked against the current stored profile, using F01 field names):

   | Step | Founder | Investor | Engineer |
   |---|---|---|---|
   | basics | full_name, country, date_of_birth, state (when country = US) | same | same |
   | background | headline, background, skills (≥1) | background, investor_type | headline, background, skills (≥1) |
   | startup_history | startup_history not null (`[]` allowed) | — | — |
   | preferences | — | industries, stages, ticket_min_minor, ticket_max_minor, risk_appetite | — |
   | cv | nothing (always completable) | nothing | — |

   Missing → `400 step_incomplete` with message "Complete the highlighted fields to continue." and `details.missing: [field names]`.
4. Service `crowdraise/onboarding/wizard.py`:
   - `state(user) -> WizardState` (`steps`, `current_step`, `progress_pct`).
   - `complete_step(user, key, *, actor) -> WizardState`; `skip_step(user, key, *, actor)` (only `cv`, else `400 step_not_skippable`).
   - `mark_step(user, key, status)` for internal use by F06/F07 (no validation, no status move).
   - `current_step` = first step in order whose status is `pending`; when none is pending it is `identity` if identity is pending, else empty string.
   - `progress_pct` = (steps `completed` or `skipped`) / total steps × 100, rounded half up.
   - Completing a step that is already `completed` re-validates and keeps it `completed` (idempotent). Steps may be completed in any order, except `identity` (rule 2).
5. Status transition: after any `complete_step`/`skip_step`, if every required step other than `identity` is `completed` (cv may be `pending`, `completed` or `skipped`) and the user's status is `pending_onboarding`, call `accounts.set_status(user, "pending_verification", actor=user, reason="onboarding steps completed")` in the same transaction and set `completed_at`. Users in any other status keep their status (an `active` user editing their profile through the wizard is fine).
6. `next_step` resolver registered in `OnboardingConfig.ready()` with `auth.register_next_step_resolver(resolve_next_step)`:

   | User status | Returns |
   |---|---|
   | `pending_onboarding` | `current_step` (e.g. `basics`) |
   | `pending_verification` | `identity` if the identity step is `pending`, else `await_verification` |
   | `rejected` | `identity` |
   | anything else | `None` (AUTH's own values win for `pending_email`) |

   Admin users → `None`.
7. Endpoints under `/api/v1/onboarding/` (roles founder, investor, engineer; allowed for non-active users by the gate):
   - `GET /state` → `200 {"steps":[{"key","status"}],"current_step","progress_pct","next_step"}`.
   - `POST /steps/{key}/complete` → `200` state. Unknown key or a key not in the caller's role list → `404 not_found`. `key = identity` → `400 step_not_manual` ("Identity is completed by submitting your documents.").
   - `POST /steps/cv/skip` → `200` state (`cv` only; engineers get `404`).
8. Seeder `onboarding.state` (depends `onboarding.profiles`): active demo users get every step `completed`; `pending@demo.crowdraise.app` gets `basics` completed only.

### Business and validation rules
- A step completes only if its required fields validate (`400 step_incomplete` with `details.missing`).
- Steps can be revisited; out of order is allowed except `identity`, which is completed only by verification submission.
- Completing all required steps except identity moves `pending_onboarding → pending_verification` (module rule 3).
- Later profile edits never un-complete a step (A).

### Non-functional
- Completing a step and the status move are one transaction with `select_for_update` on `OnboardingState`.

### Out of scope
- Verification submission (F06), admin decisions (F07), the access gate itself (AUTH-F04).

## 4. Design
- **Steps stored as an ordered JSON list on one row** keeps reads to one query and the role order explicit. Rejected: one row per step (more joins, nothing gained).
- **Validation against the stored profile** (not the request body) means clients always `PATCH /profile` first, then complete the step, matching the FE flow "Save and continue".
- Example:
```json
POST /api/v1/onboarding/steps/background/complete
400 {"error":{"code":"step_incomplete","message":"Complete the highlighted fields to continue.","details":{"missing":["headline","skills"]}}}

GET /api/v1/onboarding/state
200 {"steps":[{"key":"basics","status":"completed"},{"key":"background","status":"pending"},{"key":"startup_history","status":"pending"},{"key":"cv","status":"pending"},{"key":"identity","status":"pending"}],"current_step":"background","progress_pct":20,"next_step":"background"}
```

## 5. Architecture Diagrams

```mermaid
stateDiagram-v2
  [*] --> pending_onboarding: email verified (AUTH)
  pending_onboarding --> pending_verification: all required steps except identity done (F02)
  pending_verification --> active: admin approves (F07)
  pending_verification --> rejected: admin rejects (F07)
  rejected --> pending_verification: resubmits documents (F06)
```

```mermaid
sequenceDiagram
  participant C as Client
  participant W as wizard.complete_step
  participant P as profiles.get_profile
  participant A as accounts.set_status
  C->>W: POST /steps/preferences/complete
  W->>P: current values
  alt missing fields
    W-->>C: 400 step_incomplete
  else ok
    W->>W: mark completed, recompute current_step
    opt all required except identity done and status pending_onboarding
      W->>A: pending_verification
    end
    W-->>C: 200 state
  end
```

## 6. Implementation Steps
1. Add the model and migration.
2. Write `wizard.py` (step table, required-field table, state, complete, skip, mark, status move).
3. Register the `next_step` resolver in `AppConfig.ready()`.
4. Add the endpoints and OpenAPI examples for `step_incomplete`, `step_not_manual`, `step_not_skippable`.
5. Add the seeder `onboarding.state`.
6. Run `make lint` and `make test`; do the manual checks.

## 7. Done when
- [ ] Migration applies; `make lint` clean; `make test` passes.
- [ ] Manual check (founder from `seed --profile test` reset to `pending_onboarding`): completing `background` with an empty profile returns `400 step_incomplete` listing the missing fields; after filling basics, background and startup_history and completing them, `GET /auth/me` shows status `pending_verification` and `next_step = identity`.
- [ ] Manual check: `POST /steps/identity/complete` returns `400 step_not_manual`; an engineer calling `POST /steps/cv/skip` gets 404.
- [ ] `GET /state` for an investor lists the five investor steps in order with a correct `progress_pct`.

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
