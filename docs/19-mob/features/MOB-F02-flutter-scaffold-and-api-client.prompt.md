# MOB-F02: Flutter scaffold and API client

Module: MOB (Mobile App (Flutter))   Order: 2 of 7   Size: M
Depends on: MOB-F01   Unlocks: MOB-F03

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/mob-module.md` (MOB-A6 to A10), the Implementation Report of MOB-F01, and `apps/web`'s API client for error handling and wording. Reuse them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All MOB tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Create the Flutter app with everything later screens share: configuration, navigation, API access with token refresh, error handling, theme, and a test command (FR13.1.1, A-06).

## 2. Context From Earlier Work
- Error envelope `{error: {code, message, details, request_id}}`; lists `{results, next_cursor}`; `Idempotency-Key` on money and decision POSTs.
- `POST /auth/token/refresh`; mobile login returns the refresh token in the body when the header `X-Client: mobile` is sent.
- `GET /api/v1/schema`; root `Makefile` targets `lint`, `test`, `test-core`, `test-ai`, `test-rt`. The repository has no CI workflow files.
- Texts: LI-1 disclaimer on legal screens; "AI output is informational only and is not investment advice."
- If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional
1. `apps/mobile`, Flutter stable (pin the version in `.fvmrc` or the README), Android `minSdk` 24 and iOS 14, flavours `dev` and `prod`, app id `com.crowdraise.app` (with `.dev`).
2. Packages: `flutter_riverpod`, `go_router`, `dio`, `flutter_secure_storage`, `web_socket_channel`, `freezed`, `json_serializable`, `intl`, `hive` or `sqflite` (choose one, record why).
3. Layout: `lib/core/{api,auth,config,realtime,storage,theme,widgets}`, `lib/features/<name>/{data,application,presentation}`.
4. Configuration through `--dart-define`: `API_BASE_URL`, `RT_URL`, `FLAVOR`. Missing values stop the app with a readable message.
5. API client: adds the bearer token, `X-Client: mobile`, `X-App-Version` and `Accept-Language`; parses the error envelope into `ApiException(code, message, details, requestId)`; retries only GETs, twice, on network errors.
6. Refresh: on 401, one refresh for all waiting requests, then each is repeated once. A failed refresh signs the user out.
7. `idempotentPost(path, body, key)`: the key is created once per user action and reused for its retries.
8. Realtime client: `RealtimeClient.connect(channel)` with the token as subprotocol `["bearer", token]`, answers `ping` with `pong`, reconnects after 1, 2, 4 … 30 seconds with jitter, refreshes the token on 4401, and stops on 4403.
9. Widgets: `AiLabel`, `AiInfoDisclaimer`, `LegalDisclaimer`, `MoneyText` (integer minor units), `ErrorView`, `EmptyView`, `OfflineBanner`, `ReasonDialog`.
10. `make test-mobile` (`dart format --set-exit-if-changed`, `flutter analyze`, `flutter test`) and `make mobile-run`. `make lint` includes the analyse step only when Flutter is installed.

### Business and validation rules
- The refresh token lives in secure storage, the access token only in memory (module rule 3).
- Money is never a `double`. Dates are shown in local time and sent in UTC.
- Works from 360 dp width, with text scaled to 200%, in light and dark mode, and with screen-reader labels.
- Release builds refuse plain `http` and don't log requests. The `dev` flavour may use `http` on local addresses only.
- No API keys in the repository. Texts never say "escrow" or "custody".

### Non-functional
- `flutter analyze` without warnings (`flutter_lints`, `strict-casts`). Cold start under 3 s on a mid-range device.

### Out of scope
- Real screens beyond a placeholder home, push (F07).

## 4. Design
- **Hand-written typed models** for the endpoints used, checked against the schema in a test, instead of a generated client for the whole API (MOB-A8).
- **CI:** the repository has no pipeline, so the deliverable is the `make` target. Don't invent a CI system (MOB-A9).

## 5. Architecture Diagrams
```mermaid
flowchart TB
  UI[features: presentation] --> APP[application: Riverpod]
  APP --> DATA[data: repositories]
  DATA --> API[dio client]
  DATA --> RT[RealtimeClient]
  DATA --> DB[(local cache)]
  API --> SEC[(secure storage: refresh token)]
```

## 6. Implementation Steps
1. Create the project, flavours, lints and Makefile targets.
2. Write configuration, client, refresh, storage and errors.
3. Write the realtime client, theme and shared widgets.
4. Add the router with a placeholder home.
5. Run the checks; update the documents and `apps/mobile/README.md`.

## 7. Done when
- [ ] `make lint` and `make test-mobile` are clean; no backend file changed unless Section 3 says so.
- [ ] `make test-mobile` passes and `make test-core` is unaffected.
- [ ] The app starts on an Android emulator and an iOS simulator in both flavours (paste the commands).
- [ ] With the local stack running, a debug screen shows the answer of `/mobile/config`.
- [ ] Three parallel requests with an expired token cause one refresh (shown with a mock adapter).
- [ ] Every shared widget is visible on a debug gallery page at 360 dp.

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/mob-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] `progress.md` updated
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report

**Files:** `apps/mobile/` with both platforms, `lib/core/` (API client, session, realtime, uploads, theme, shared widgets), `lib/app/` (router, start-up), `Makefile` targets `test-mobile` and `mobile-run`, `apps/mobile/README.md`.

**As built:** one refresh at a time for any number of 401 answers; the next refresh token is saved before the first is forgotten. A money action keeps its `Idempotency-Key` until the server gives a final answer. Photos lose their place and time before the upload.

**Deviations**
- Models are extension types over the JSON, not `freezed` classes: nothing to generate, and a missing field has one clear default.
- iOS minimum is 15, because the Firebase packages need it. The plan says 14 (MOB-A7, MOB-Q2).
- `make lint` does not include the app, because most people who run it have no Flutter. `make test-mobile` runs the analyzer.
- iOS has one scheme. The flavours must be added in Xcode on a Mac.

**Checks:** see Section 12 of `tests/README.md`. Tests of this feature: T13–T22, written together with it.
