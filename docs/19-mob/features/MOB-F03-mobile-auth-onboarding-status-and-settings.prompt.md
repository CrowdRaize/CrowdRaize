# MOB-F03: Mobile auth, onboarding status and settings

Module: MOB (Mobile App (Flutter))   Order: 3 of 7   Size: M
Depends on: MOB-F02, ONBD-F07   Unlocks: MOB-F04

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/mob-module.md` (MOB-A11 to A14) and the Implementation Reports of MOB-F02, AUTH (login, social sign-in, `X-Client`) and ONBD (state, documents, verification). Reuse them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All MOB tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Let users sign in, register, finish or follow their verification, change their settings, and be told to update when the app is too old (FR13.1.1, module rules 1, 3 and 9).

## 2. Context From Earlier Work
Exists as built:
- `auth/register`, `auth/login`, `auth/verify-email/resend`, `auth/password/reset`, `auth/password/change`, `auth/social/{google|linkedin}` with `{code, code_verifier, redirect_uri, nonce}`, `auth/social/complete-role`, `auth/token/refresh`, `auth/logout`, `auth/logout-all`, `auth/me` (`status`, `next_step`), `auth/sessions`.
- `redirect_uri` must be a URL and is checked against the allowed list. LinkedIn accepts only `https` addresses.
- `onboarding/state`, `onboarding/documents`, `onboarding/verification`, `onboarding/verification/continue`, `onboarding/accreditation`; file presign and complete endpoints.
- `notifications/preferences`; login of an Admin on mobile → 403 `admin_web_only`.

From earlier prompts: MOB-F01 config and devices, MOB-F02 client.

If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional
1. Start-up: load config, then the session. `forced` → full-screen block with a store button. `soft` → banner that can be closed for this version.
2. Screens `/login`, `/register` (role choice, consents), "check your email", password reset request. The reset itself opens the web page.
3. Google and LinkedIn with PKCE in the system browser. The redirect is an `https` app link (`{WEB_URL}/auth/mobile-callback`), added to Core's allowed list in settings (MOB-A11). A new social user picks a role through `complete-role`.
4. `/onboarding-status`: the steps of `onboarding/state`, the current verification status, the reason when it was rejected, and upload of the ID document from camera or gallery. Steps that need the web (interview, CV mapping) show "Continue on the web" with a link.
5. Hosted verification (`verification/continue`) opens in an in-app browser; afterwards the app reloads the state.
6. Routing guard: signed out → `/login`; not active → only `/onboarding-status`, settings and notifications; active → `/dashboard`.
7. `/settings`: profile summary, password change, active sessions, notification preferences, accreditation status for investors, theme, version, log out, log out everywhere.
8. Log out: delete the device (when F07 has registered one), call `auth/logout`, clear memory, secure storage and cache.

### Business and validation rules
- 403 `admin_web_only` → "Admin accounts use the web Admin Panel".
- Engineers can sign in; their home says the seller console is on the web.
- Error codes are shown as clear texts; an unknown code shows the server's message.
- A login that needs a second factor on a non-Admin account follows what `auth/login` returns; if the backend has no such case for users, don't build one.
- Photos: at most 10 MB, JPEG or PNG, location data removed before upload.
- A suspended user sees the reason text the API gives and nothing else.

### Non-functional
- Passwords and codes never appear in logs or crash reports. The login screen is excluded from screenshots on Android.

### Out of scope
- The full onboarding interview, biometric unlock.

## 4. Design
- **The server decides the next step.** The app follows `status` and `next_step` from `auth/me` and never works them out itself.

## 5. Architecture Diagrams
```mermaid
flowchart TD
  S[start] --> C{update?}
  C -->|forced| B[blocked screen]
  C --> T{session?}
  T -->|no| L[login]
  T -->|yes| M[auth/me]
  M -->|not active| O[onboarding status]
  M -->|active| D[dashboard]
  L --> M
```

## 6. Implementation Steps
1. Write the auth repository, session state and routing guard.
2. Write login, registration and social sign-in; add the redirect to Core's settings and `infra/.env.example`.
3. Write onboarding status with uploads, then settings.
4. Write the update gate; run the checks and update the documents.

## 7. Done when
- [ ] `make lint` and `make test-mobile` are clean; no backend file changed unless Section 3 says so.
- [ ] Against the local stack: register, verify, sign in, restart the app → still signed in.
- [ ] A pending user can't open `/dashboard`, also by typing the route.
- [ ] An ID photo taken on the emulator reaches the verification case.
- [ ] Forced and soft update behave as described (change the settings to test).
- [ ] After logout, secure storage and cache are empty.

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/mob-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] `progress.md` updated
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report

**Files:** `lib/features/auth/`, `onboarding/`, `settings/`.

**As built:** sign-in, register, social sign-in with PKCE through an `https` app link, status page with the next step, ID upload, theme, notification settings, sign out here and everywhere, forced and soft update.

**Deviations**
- ID photos may be 8 MB, as on the server. The plan says 10 MB.
- A social button only shows when its client id is part of the build.

**Checks:** see Section 12 of `tests/README.md`. Tests of this feature: T23–T34, written together with it.
