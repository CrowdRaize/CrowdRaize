# ONBD: Onboarding, identity verification and accreditation

Takes a freshly verified-email user from "I just signed up" to "an active, verified member": choose a role, fill in a role profile (optionally with an AI interview or a CV upload), submit ID documents, get reviewed by an admin, and (for investors) prove accredited-investor status before money features. ONBD also owns the US-only eligibility guard and the deletion of ID images after an account closes.

> **Where the code lives.** `apps/core/crowdraise/onboarding/` (Django app label `onboarding`). Sub-packages: `api/` (views, URLs, serializers), `identity/` (automatic ID checks), `accreditation/` (provider interface, fake, service). This README sits in `docs/03-onbd/` beside the prompts, `progress.md`, `architecture/onbd-module.md` and `tests/README.md`.

> **How this was written.** From the code on disk plus `progress.md` and the architecture note. `progress.md` records the module's own tests as "78 of 78 passing" but marks the module pipeline checks as **not done**; I did not re-run anything. Items I could not confirm are marked *(unverified)*. Web screens (ONBD-F09, F10, F11, F14) belong to the frontend engineer.

## Table of contents

1. [Overview](#1-overview)
2. [Project status: what works today](#2-project-status-what-works-today)
3. [System architecture](#3-system-architecture)
4. [Request lifecycles and state machines](#4-request-lifecycles-and-state-machines)
5. [Concept guide](#5-concept-guide)
6. [Endpoint reference](#6-endpoint-reference)
7. [Configuration, scheduled work, testing](#7-configuration-scheduled-work-testing)
8. [Known gaps and things to check](#8-known-gaps-and-things-to-check)

---

## 1. Overview

The journey, by user status (statuses are owned by AUTH):

| User status | What ONBD does there |
|---|---|
| `pending_onboarding` | Role choice, profile steps, optional AI interview and CV import. Completing all required steps moves the user to `pending_verification`. |
| `pending_verification` | ID documents (front, back, selfie) submitted; automatic checks run; an admin approves, rejects or asks for another document. Approval moves the user to `active`. |
| `rejected` | The user may upload new documents (a new case, attempt number +1) which moves them back to `pending_verification`. |
| `active` (investor) | May start an accredited-investor check (provider webhook decides). Valid for `accreditation_valid_days` (default 90). |

Two guards other modules can apply: `eligibility.require_financial_eligibility` (US residents, with a state) and `eligibility.require_accreditation` (investors need a current accreditation; Rule 506(c)).

## 2. Project status: what works today

| ID | Feature | Status | Notes |
|---|---|---|---|
| F01 | Role profiles and completeness | Built | Founder, investor, engineer profiles; phone and date of birth encrypted |
| F02 | Wizard state and status transitions | Built | Steps per role; moves status to `pending_verification` |
| F03 | AI onboarding interview | Built | Two AI calls per turn; REST and SSE |
| F04 | CV upload and field extraction | Built | Background job `onboarding.cv_extract`; PDF and DOCX |
| F05 | Investor preferences and change events | Built | `GET /onboarding/preferences`, event `profile.preferences_changed` |
| F06 | Identity verification submission and auto-checks | Built | Provider `identity_check` or a non-AI fallback |
| F07 | Admin verification console API | Built | Needs admin permission `kyc` and a 2FA session |
| F08 | US eligibility guard | Built | `FINANCIAL_SUPPORTED_COUNTRIES` default `US` |
| F09, F10, F11, F14 | Web screens | Frontend engineer | Not tracked here |
| F12 | KYC image retention and deletion | Built | Daily purge task and `purge_kyc_images` command |
| F13 | Accredited-investor verification | Built | Webhook only; **no real provider adapter yet** |
| Tests | `tests/README.md` (ONBD-T01 to T78) | In progress per `progress.md` | "78 of 78 passing; smoke run done" |
| Module | `onbd.module.prompt.md` pipeline checks | **Not done** per `progress.md` | |

Test files on disk: `onboarding/tests/test_{accreditation,cv,eligibility,interview,kyc_admin,preferences,profiles,retention,security,verification,wizard}.py`.

## 3. System architecture

### 3.1 High-level architecture

```mermaid
flowchart TB
  subgraph Callers["Callers"]
    USERC["Signed-in user<br/>(founder, investor, engineer)"]
    ADMC["KYC admin<br/>permission kyc + 2FA session"]
    PROVW["Accreditation provider<br/>signed webhook"]
  end

  subgraph ONBD["crowdraise.onboarding"]
    direction TB
    API["api/<br/>profile, interview, documents,<br/>verification, eligibility,<br/>accreditation, admin"]
    PROF["profiles.py + completeness.py<br/>role profiles, validation"]
    WIZ["wizard.py<br/>steps, status moves, next_step"]
    INT["interview.py + suggestions.py<br/>AI interview"]
    CV["cv.py<br/>CV text + AI mapping job"]
    VER["verification.py<br/>submit, resubmit"]
    RUN["identity/runner.py + non_ai.py<br/>checks, confidence"]
    KYC["kyc.py<br/>admin decision, 3-day notice"]
    ELIG["eligibility.py<br/>country and state guard"]
    ACC["accreditation/service.py<br/>start, webhook, expiry"]
    RET["retention.py<br/>purge ID images"]
  end

  subgraph Others["Other modules"]
    AUTH["AUTH<br/>set_status, next_step,<br/>HasAdminPermission kyc"]
    PLAT["PLAT<br/>files, ai.*, jobs,<br/>audit, events, notify,<br/>providers, platform_settings"]
    LATER["Later modules<br/>LEGAL, FUND, PITCH, MATCH<br/>(use the guards)"]
  end

  USERC --> API
  ADMC --> API
  PROVW -->|"POST /webhooks/accreditation"| API
  API --> PROF & WIZ & INT & CV & VER & ELIG & ACC & KYC
  WIZ -->|"set_status"| AUTH
  WIZ -->|"register_next_step_resolver"| AUTH
  KYC -->|"set_status active / rejected"| AUTH
  INT -->|"ai.complete, ai.structured, ai.stream"| PLAT
  CV -->|"files.read_bytes, jobs, ai.structured"| PLAT
  VER --> RUN
  RUN -->|"providers: identity_check"| PLAT
  RUN -->|"platform_settings: kyc_confidence_threshold"| PLAT
  ACC -->|"providers: accreditation"| PLAT
  KYC --> PLAT
  RET --> PLAT
  ELIG -.-> LATER
  ACC -.-> LATER
```

### 3.2 Data model

```mermaid
erDiagram
  USER ||--o| PERSONAL_DETAILS : basics
  USER ||--o| FOUNDER_PROFILE : has
  USER ||--o| INVESTOR_PROFILE : has
  USER ||--o| ENGINEER_PROFILE : has
  USER ||--|| ONBOARDING_STATE : tracks
  USER ||--o{ ONBOARDING_INTERVIEW : chats
  USER ||--o{ CV_EXTRACTION : uploads
  CV_EXTRACTION }o--|| DOCUMENT : reads
  USER ||--o{ VERIFICATION_CASE : submits
  USER ||--o{ ACCREDITATION_CHECK : "investor"
  ACCREDITATION_CHECK ||--o{ ACCREDITATION_WEBHOOK_EVENT : "updated by"
  PERSONAL_DETAILS {
    string state "USPS code"
    text phone "encrypted"
    text date_of_birth "encrypted ISO date"
  }
  ONBOARDING_STATE {
    string role
    json steps "key, status, updated_at"
    string current_step
    timestamptz completed_at
  }
  ONBOARDING_INTERVIEW {
    json turns "encrypted"
    json extracted_fields "encrypted"
    smallint user_turns
    string status "active, completed, abandoned"
  }
  CV_EXTRACTION {
    text raw_text "encrypted"
    json suggested_fields "encrypted"
    json accepted_fields "encrypted"
    string status "pending, extracted, failed, applied"
    uuid job_id
  }
  VERIFICATION_CASE {
    smallint attempt
    string status "submitted, auto_passed, needs_review, document_requested, approved, rejected"
    string id_document_type "drivers_licence, state_id, passport"
    json documents "id_front, id_back, selfie"
    json superseded_documents
    json image_hashes
    json checks
    decimal confidence
    string check_mode "ai_provider, non_ai"
    timestamptz images_deleted_at
  }
  ACCREDITATION_CHECK {
    string method "income, net_worth, professional_licence, entity, third_party_letter"
    string status "pending, verified, rejected, expired"
    string provider_ref
    timestamptz verified_at
    timestamptz expires_at
  }
  ACCREDITATION_WEBHOOK_EVENT {
    string provider
    string event_id "unique with provider"
    string outcome
  }
```

Database guards confirmed in `models.py`: one open verification case per user, one active interview per user, one pending accreditation per investor, unique provider reference, unique webhook event id.

## 4. Request lifecycles and state machines

### 4.1 The wizard: steps per role

Step lists from `wizard.py`:

| Role | Steps (in order) |
|---|---|
| founder | basics, background, startup_history, cv (optional), identity |
| investor | basics, background, preferences, cv (optional), identity |
| engineer | basics, background, identity |

`identity` is completed only by submitting documents, never by the manual "complete" call. A user whose role is still `unassigned` sees a single `role` step first (`POST /onboarding/role`).

```mermaid
sequenceDiagram
  autonumber
  participant U as User
  participant API as onboarding API
  participant W as wizard.py
  participant ST as accounts.set_status
  participant EV as audit + events

  U->>API: PATCH /onboarding/profile (fields for the role)
  API->>API: validate, encrypt phone and date of birth, recompute completeness
  U->>API: POST /onboarding/steps/{key}/complete
  API->>W: complete_step
  W->>W: missing_fields(key)? -> 400 step_incomplete {missing}
  W->>W: mark step completed (row locked)
  alt all required steps done (identity and cv excluded)
    W->>ST: pending_onboarding -> pending_verification
  end
  API-->>U: wizard state {steps, current_step, progress_pct}
  Note over U,W: POST /onboarding/steps/cv/skip marks the CV step skipped
```

### 4.2 AI interview (optional way to fill the profile)

```mermaid
sequenceDiagram
  autonumber
  participant U as User
  participant I as interview.py
  participant AI as ai.* (PLAT)
  participant DB as OnboardingInterview

  U->>I: POST /onboarding/interview {message} (?stream=1 for SSE)
  I->>I: validate 1-2000 chars, max 40 turns, load or create the one active interview
  I->>AI: complete task onboarding_interview (reply), data blocks: transcript + new message
  AI-->>I: reply (tokens streamed when stream=1)
  I->>AI: structured task onboarding_extract over the whole transcript
  alt extraction failed (invalid output, unavailable, paused, quota)
    I->>I: keep earlier suggestions, return extraction_error
  end
  I->>DB: append turns, merge suggested_fields, mark completed if model says done or 40 turns
  I-->>U: {reply, suggested_fields, done, turn, ai_generated, ai_model, ...}
  Note over U,DB: Suggestions are never written to the profile.<br/>The user accepts them through PATCH /onboarding/profile.
```

Turns and suggestions are encrypted at rest. A nightly task abandons interviews idle for 30 days.

### 4.3 CV import

```mermaid
sequenceDiagram
  autonumber
  participant U as User
  participant F as files (PLAT)
  participant CV as cv.py
  participant J as jobs onboarding.cv_extract
  participant AI as ai.structured

  U->>F: upload CV (kind cv) and complete -> virus scan -> clean
  U->>CV: POST /onboarding/documents/{id}/cv-map
  CV->>CV: document must be kind cv and scan clean, else 400
  CV->>J: start job (returns existing pending extraction if any)
  CV-->>U: 202 extraction + job
  J->>CV: read PDF or DOCX text (unreadable -> cv_unreadable)
  J->>AI: task onboarding_cv_map with role-specific schema
  alt AI unavailable
    J->>J: retry (jobs.Retryable) up to the limit, then failed
  end
  J->>CV: store suggested_fields, status extracted
  U->>CV: GET /onboarding/cv/{id}, then POST /onboarding/cv/{id}/apply {accepted fields}
  CV->>CV: write only the accepted fields to the profile, status applied
```

### 4.4 Identity verification: case lifecycle

```mermaid
stateDiagram-v2
  [*] --> submitted: user submits id_front, id_back, selfie
  submitted --> auto_passed: all checks pass and score at or above threshold (AI provider mode only)
  submitted --> needs_review: any check fails or is uncertain, or non-AI mode
  auto_passed --> approved: auto-approve switch on, or admin approves
  needs_review --> approved: admin approve
  needs_review --> rejected: admin reject (reason)
  needs_review --> document_requested: admin asks for 1 to 3 documents
  document_requested --> submitted: user uploads the requested documents, checks run again
  approved --> [*]
  rejected --> [*]
```

Admin decisions are possible on cases in `auto_passed` or `needs_review` (the review queue). A new case (attempt + 1) is created when a user whose last case was rejected submits again.

```mermaid
sequenceDiagram
  autonumber
  participant U as User
  participant V as verification.py
  participant R as identity/runner.py
  participant P as identity_check provider
  participant K as kyc.py
  participant A as Admin (kyc)
  participant ST as accounts.set_status

  U->>V: POST /onboarding/verification {id_front, id_back, selfie, id_document_type}
  V->>V: status must not be active; onboarding steps done; documents owned, kind-matched,<br/>scan clean, and never reused in an earlier case
  V->>V: create case (attempt+1), mark wizard step identity completed
  V->>V: audit + outbox verification.submitted, schedule checks
  R->>R: choose mode
  alt provider registered AND (provider does not send images to AI OR KYC_AI_ZERO_RETENTION_AGREEMENT set) AND date of birth known
    R->>P: check(front, back, selfie, type, name, dob)
    P-->>R: per-check result and score
  else any condition fails, or provider errors
    R->>R: non_ai.run: document type and legibility checks only
    R->>R: force status needs_review
  end
  R->>R: confidence = lowest score; auto_passed only if every check passes and every score >= kyc_confidence_threshold (default 0.85)
  R->>K: maybe_auto_approve (only if VERIFICATION_AUTO_APPROVE, default off)
  A->>K: POST /admin/verifications/{id}/decision {approve | reject | request_document}
  K->>K: reject self-review and conflict-of-interest checkers
  alt approve
    K->>ST: -> active, outbox verification.approved, notify
  else reject
    K->>ST: -> rejected, identity step back to pending, notify with reason
  else request_document
    K->>K: status document_requested, identity step pending, notify
  end
  K->>K: audit verification.decided (before, after, reason)
  Note over K,A: beat: if a case waits 3 business days, the user gets one "still in review" notice
```

### 4.5 Accredited-investor check

```mermaid
sequenceDiagram
  autonumber
  participant I as Investor
  participant S as accreditation/service.py
  participant P as accreditation provider
  participant W as POST /webhooks/accreditation
  participant EV as audit + events + notify

  I->>S: POST /onboarding/accreditation {method} (Idempotency-Key required)
  S->>S: investor only; financial eligibility; method supported; none pending;<br/>not still valid for more than 14 days
  S->>P: start_check(investor_ref, method, return_url, callback_url)
  P-->>S: provider_ref + redirect_url
  S->>S: create AccreditationCheck (pending), audit accreditation.started
  S-->>I: 201 {redirect_url, ...}
  I->>P: completes the check at the provider
  P->>W: signed result (X-Signature, X-Timestamp)
  W->>W: verify signature, then timestamp within 5 min, else 401 / 400
  W->>S: apply_webhook
  S->>S: record event id (duplicate -> ignored), find check by provider_ref
  alt verified
    S->>S: status verified, expires_at = now + accreditation_valid_days
    S->>EV: outbox accreditation.verified + notify
  else rejected
    S->>EV: outbox accreditation.rejected + notify
  end
  Note over S: hourly beat: reminder 14 days before expiry (once), then status expired
```

Verified is reachable only through the webhook. There is no admin or self-certification path (stated in the module docstring).

### 4.6 ID image retention

```mermaid
flowchart TD
  A["Daily task onboarding.purge_kyc_images 04:15 UTC<br/>or manage.py purge_kyc_images --dry-run"] --> B["For each closed account"]
  B --> C{"deactivated?"}
  C -->|yes| D["closure = deleted_at"]
  C -->|no| E{"rejected and latest case rejected?"}
  E -->|yes| F["closure = decision time + 90 days resubmission window"]
  E -->|no| X["skip: not closed"]
  D --> G["purge time = closure + KYC_IMAGE_RETENTION_DAYS_AFTER_CLOSURE (default 90)"]
  F --> G
  G --> H{"now >= purge time?"}
  H -->|yes| I["delete id_front, id_back, selfie objects and mark Documents deleted;<br/>keep hashes, results, reviewer, timestamps;<br/>audit verification.images_deleted"]
  H -->|no| X
```

## 5. Concept guide

**`unassigned` role.** Users who register without picking a role get role `unassigned`; the wizard's first question (`choose_role`, `POST /onboarding/role`) assigns founder, investor or engineer.

**Privacy.** Phone and date of birth are `EncryptedTextField`s; interview turns, CV text and extracted fields are encrypted JSON/text. Logs and audit entries carry ids and hashes, not content.

**KYC image access.** ID images are readable only by admins with the `kyc` permission, only for documents attached to a case, and through the audited admin endpoint (`/admin/verifications/{id}/documents/{kind}`). This is enforced by a file access rule registered in `OnboardingConfig.ready`.

**Zero-retention rule for AI KYC.** A provider that sends images to an AI is used only when platform setting `KYC_AI_ZERO_RETENTION_AGREEMENT` is true; otherwise Core falls back to the non-AI checks and every case needs a human.

**Conflict of interest.** An admin cannot decide their own case, and modules may add `kyc.register_conflict_checker(fn)`.

**Eligibility.** `eligibility.check(user)` returns one of `country_required`, `country_not_supported`, `state_required`, or eligible. Admins are always eligible. `GET /onboarding/eligibility` exposes it. The guard classes are meant to be added to money endpoints in LEGAL and FUND.

**Notifications and events.** Events: `profile.updated`, `profile.completed`, `profile.preferences_changed`, `verification.submitted`, `.resubmitted`, `.approved`, `.rejected`, `.document_requested`, `accreditation.verified`, `.rejected`, `.expiring`, `.expired`. Notifications: `verification.approved`, `.rejected`, `.document_requested`, `.review_pending`, `accreditation.*`.

## 6. Endpoint reference

All under `/api/v1/` (from `onboarding/api/urls.py`). Unless noted, the signed-in user, who may still be `pending_*` (the access gate allows `/onboarding/`).

| Method and path | Purpose |
|---|---|
| `GET/PATCH /onboarding/profile`, `POST /onboarding/role`, `GET /onboarding/state` | Profile and wizard |
| `POST /onboarding/steps/{key}/complete`, `POST /onboarding/steps/cv/skip` | Step control |
| `GET /onboarding/preferences` | Investor preferences view |
| `POST /onboarding/interview` (`?stream=1`), `GET /onboarding/interview/current`, `GET /onboarding/interview/{id}`, `POST /onboarding/interview/{id}/finish` | AI interview |
| `POST /onboarding/documents`, `POST /onboarding/documents/{id}/complete`, `POST /onboarding/documents/{id}/cv-map`, `GET /onboarding/cv/{id}`, `POST /onboarding/cv/{id}/apply` | Uploads and CV import |
| `GET /onboarding/eligibility` | Country/state eligibility |
| `GET/POST /onboarding/verification` | Submit or read ID verification |
| `GET/POST /onboarding/accreditation` | Investor only |
| `POST /webhooks/accreditation` | Public, signature-checked |
| `GET /admin/verifications`, `GET /admin/verifications/{id}`, `GET .../documents/{kind}`, `POST .../decision` | Admin KYC console (`kyc` permission) |

## 7. Configuration, scheduled work, testing

Settings: `FINANCIAL_SUPPORTED_COUNTRIES` (default `US`; startup fails on unknown codes), `VERIFICATION_AUTO_APPROVE` (default false), `ACCREDITATION_WEBHOOK_SECRET` (dev default exists, set a real one), `API_BASE_URL`, `FRONTEND_BASE_URL`. Platform settings: `kyc_confidence_threshold` (0.85), `KYC_AI_ZERO_RETENTION_AGREEMENT` (false), `KYC_IMAGE_RETENTION_DAYS_AFTER_CLOSURE` (90), `accreditation_valid_days` (90).

Beat schedule (`config/celery.py`): `onboarding.abandon_stale_interviews` 03:30 UTC daily, `onboarding.notify_pending_reviews` at minute 7 hourly, `onboarding.purge_kyc_images` 04:15 UTC daily, `onboarding.accreditation_expiry` at minute 17 hourly.

```sh
make up && make test-core
cd apps/core && uv run pytest crowdraise/onboarding
```

The full test catalogue (ONBD-T01 to T78) is in `docs/03-onbd/tests/README.md`.

## 8. Known gaps and things to check

- **No real identity-check or accreditation provider.** Both register with `real=None`; only fakes exist (`accreditation/__init__.py` says "No real adapter exists yet (D-36)"). In production today every KYC case would go through the non-AI path and need a human, and accreditation cannot complete.
- **Guards not applied anywhere yet.** `require_financial_eligibility` and `require_accreditation` are defined, but in the files I read the only consumers are ONBD itself (accreditation start); LEGAL and FUND, which are meant to use them, are not built.
- **Pipeline checks not run.** `progress.md` shows `onbd.module.prompt.md` as not done.
- **Stray file:** `onboarding/izard.py` is a 0-byte file (looks accidental; not removed).
- **Live AI untested:** interview, CV mapping and extraction have only been exercised through the fake AI client *(unverified, per PLAT's note that no live key was used)*.
- I did not read `profiles.py`/`validation.py` in full; field-level validation rules are not documented here.
