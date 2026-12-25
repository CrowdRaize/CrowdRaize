# ONBD module architecture (living document)

The Implementer updates this file after every feature: change the feature's node from `✅ built` to `✅ built`, add components, edges and data that really exist, and correct anything that differs from the plan. ONBD-F09, F10, F11 and F14 are built by the frontend engineer (A-31) and are shown for context only.

## Test pattern for this module

ONBD feature files do **not** ask for new automated tests. Each feature ends with a short "Done when" checklist (Section 7): the code is built as specified, migrations apply, `make lint` passes, the existing suite (`make test`) stays green, and a few manual API checks work. After the last backend feature (ONBD-F13) the Implementer receives `tests/README.md`, which writes and runs the tests for all ONBD features together. Then `onbd.module.prompt.md` runs the pipeline checks.

## Assumptions about AUTH (not final when these prompts were written)

The AUTH feature prompts were written in parallel with ONBD; the names below were checked against the AUTH feature files on 2026-12-02. If AUTH was built with different names, adapt the call sites and record the difference in your Implementation Report; do not change AUTH code to fit ONBD unless the ONBD feature file says so.

| ONBD uses | Expected from AUTH | Used by |
|---|---|---|
| `JWTAuthentication`, `IsActiveUser`, `HasRole(*roles)` | AUTH-F04 | all ONBD endpoints |
| Access gate lets non-active users reach `/api/v1/onboarding/*`, `/api/v1/files/*` and `/api/v1/jobs/*`; views may set `gate_exempt = True` | AUTH-F04 | F01–F06, F13 |
| `auth.register_next_step_resolver(fn: Callable[[User], str \| None], *, priority=100)` (first non-None wins) | AUTH-F04 | F02 |
| `accounts.set_status(user, new_status, *, actor, reason=None)` raising `409 invalid_status_transition`; `accounts.register_deactivation_hook(fn(user))` | AUTH-F07 | F02, F06, F07, F12 |
| Status transitions `pending_onboarding → pending_verification → active`, `pending_verification → rejected`, `rejected → pending_verification` | AUTH module rule 3 | F02, F06, F07 |
| `User.deleted_at` set on deactivation | AUTH-F07 | F12 |
| `HasAdminPermission("kyc")` (includes `RequiresMfa` through `ADMIN_BASE_PERMISSIONS`) | AUTH-F10, AUTH-F11 | F07 |


## Component diagram

```mermaid
flowchart TB
  subgraph AUTHM["AUTH (built earlier)"]
    GATE[access gate + IsActiveUser]
    ST[accounts.set_status]
    NS[next_step resolver hook]
    ADM[HasAdminPermission kyc + MFA]
  end
  subgraph PLATM["PLAT (built earlier)"]
    FILES[files + malware scan]
    AI[ai.complete / structured / stream]
    JOBS[jobs]
    EV[events + outbox]
    AUD[audit.record]
    NOTE[notify]
    PS[platform_settings]
    PROV[providers registry]
    SEED[seed.register]
  end
  subgraph ONBD["crowdraise.onboarding (Core)"]
    F01[F01 profiles + basics + completeness ✅ built]
    F02[F02 wizard state + status moves ✅ built]
    F03[F03 AI interview ✅ built]
    F04[F04 CV upload + extraction ✅ built]
    F05[F05 investor preferences + change event ✅ built]
    F06[F06 verification submit + auto-checks ✅ built]
    F07[F07 admin KYC console API ✅ built]
    F08[F08 US eligibility guard ✅ built]
    F12[F12 KYC image retention ✅ built]
    F13[F13 accredited-investor verification ✅ built]
  end
  WEB[F09/F10/F11/F14 web screens<br/>frontend engineer]
  F01 --> F02
  F01 --> F05
  F01 --> F08
  F02 --> F03
  F02 --> F04
  F02 --> F06
  F06 --> F07
  F07 --> F12
  F08 --> F13
  F02 --> NS
  F02 --> ST
  F07 --> ST
  F03 --> AI
  F04 --> AI
  F04 --> FILES
  F04 --> JOBS
  F06 --> FILES
  F06 --> PROV
  F13 --> PROV
  F07 --> NOTE
  F13 --> NOTE
  F07 --> ADM
  F12 --> FILES
  F12 --> PS
  F06 --> PS
  F13 --> PS
  ONBD --> AUD
  ONBD --> EV
  ONBD --> SEED
  WEB -.REST.-> ONBD
```

## Data model (planned)

```mermaid
erDiagram
  USER ||--o| PERSONAL_DETAILS : "basics"
  USER ||--o| FOUNDER_PROFILE : "has"
  USER ||--o| INVESTOR_PROFILE : "has"
  USER ||--o| ENGINEER_PROFILE : "has"
  USER ||--|| ONBOARDING_STATE : "tracks"
  USER ||--o{ ONBOARDING_INTERVIEW : "chats"
  USER ||--o{ CV_EXTRACTION : "uploads"
  CV_EXTRACTION }o--|| DOCUMENT : "reads"
  USER ||--o{ VERIFICATION_CASE : "submits"
  VERIFICATION_CASE }o--o{ DOCUMENT : "id_front, id_back, selfie"
  USER ||--o{ ACCREDITATION_CHECK : "investor"
  ACCREDITATION_CHECK }o--o| DOCUMENT : "letter"
  ACCREDITATION_WEBHOOK_EVENT }o--|| ACCREDITATION_CHECK : "updates"
  PERSONAL_DETAILS {
    uuid user FK
    string state
    string phone_enc
    string date_of_birth_enc
  }
  ONBOARDING_STATE {
    jsonb steps
    string current_step
  }
  VERIFICATION_CASE {
    int attempt
    string status
    jsonb checks
    decimal confidence
    datetime images_deleted_at
  }
  ACCREDITATION_CHECK {
    string method
    string status
    datetime expires_at
  }
```

## Public interface summary (update as built)

| Feature | Exposes |
|---|---|
| F01 | `GET/PATCH /api/v1/onboarding/profile`, `profiles.get_profile(user)`, `profiles.update_profile(user, data, actor)`, `profiles.completeness(user)`, `INDUSTRIES`, events `profile.updated`, `profile.completed`, seeder `onboarding.profiles` |
| F02 | `GET /api/v1/onboarding/state`, `POST /api/v1/onboarding/steps/{key}/complete`, `POST /api/v1/onboarding/steps/cv/skip`, `wizard.state(user)`, `wizard.mark_step(user, key, status)`, `next_step` resolver |
| F03 | `POST /api/v1/onboarding/interview` (`?stream=1` SSE), `GET /api/v1/onboarding/interview/current`, `GET /api/v1/onboarding/interview/{id}`, AI tasks `onboarding_interview`, `onboarding_extract` |
| F04 | `POST /api/v1/onboarding/documents`, `POST /api/v1/onboarding/documents/{id}/complete`, `POST /api/v1/onboarding/documents/{id}/cv-map`, `GET /api/v1/onboarding/cv/{id}`, `POST /api/v1/onboarding/cv/{id}/apply`, job kind `onboarding.cv_extract`, AI task `onboarding_cv_map` |
| F05 | `GET /api/v1/onboarding/preferences`, `profiles.get_investor_preferences(user)`, event `profile.preferences_changed` |
| F06 | `POST/GET /api/v1/onboarding/verification`, provider `identity_check`, events `verification.submitted`, `verification.resubmitted` |
| F07 | `GET /api/v1/admin/verifications`, `GET /api/v1/admin/verifications/{id}`, `GET /api/v1/admin/verifications/{id}/documents/{kind}`, `POST /api/v1/admin/verifications/{id}/decision`, `kyc.register_conflict_checker`, `kyc.open_queue_count()`, events `verification.approved|rejected|document_requested`, notification `verification.review_pending`, beat `onboarding.notify_pending_reviews` |
| F08 | `eligibility.check(user)`, `eligibility.require_financial_eligibility` (DRF permission), `GET /api/v1/onboarding/eligibility` |
| F12 | beat `onboarding.purge_kyc_images`, command `purge_kyc_images [--dry-run]`, audit `verification.images_deleted` |
| F13 | `POST/GET /api/v1/onboarding/accreditation`, `POST /api/v1/webhooks/accreditation`, provider `accreditation`, `accreditation.current(user)`, `accreditation.assert_current(user)`, `eligibility.require_accreditation`, events `accreditation.verified|rejected|expiring|expired`, beats `onboarding.accreditation_expiry` |

## Additions to PLAT made by ONBD

- PLAT-F16 notification catalogue gains `verification.review_pending` (in_app, email, not mandatory, title "Your verification is still in review") in ONBD-F07. Update the catalogue test's expected list in the same change.
- PLAT-F14 task registry gains `onboarding_interview`, `onboarding_extract` (F03) and `onboarding_cv_map` (F04).
- PLAT-F12 `storage.register_access_rule` gets rules for `id_front`, `id_back`, `selfie` (admins with `kyc`, F07).
