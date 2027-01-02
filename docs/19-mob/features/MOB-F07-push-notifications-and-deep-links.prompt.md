# MOB-F07: Push notifications and deep links

Module: MOB (Mobile App (Flutter))   Order: 7 of 7   Size: M
Depends on: MOB-F06   Unlocks: —

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/mob-module.md` (MOB-A23 to A26) and the Implementation Reports of MOB-F01 and MOB-F06. Reuse them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All MOB tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Deliver pushes on both platforms and open the right screen when one is tapped, whether the app is open, in the background or closed (FR13.1.4, UIFR10.4, module rules 6, 8 and 10).

## 2. Context From Earlier Work
- MOB-F01: `POST` and `DELETE /mobile/devices`, `data.link`, `data.type`, `data.path`.
- MOB-F03 routing guard and logout; screens of F04 to F06.
- Notification preferences with the `push` channel.
- If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional
1. `firebase_messaging` and `flutter_local_notifications` for Android and iOS (APNs key in the Firebase project, capability and background mode in Xcode). Firebase files per flavour come from outside the repository; `apps/mobile/README.md` lists the steps.
2. Ask for permission after the first visit to the dashboard, with a sentence that explains why. After a refusal ask no more; settings show how to turn it on.
3. Register the token after sign-in and on `onTokenRefresh`; delete it on logout.
4. Foreground: an in-app banner with title and text that opens the link; no system notification.
5. Background and closed: the system notification opens the link (`onMessageOpenedApp`, `getInitialMessage`).
6. `DeepLinkParser.parse(uri) -> AppRoute`: exactly the links of MOB-F01's table, plus the `https` app links of F03 and F06. Unknown or broken → `/notifications`.
7. When a link arrives while the user is signed out or not active, keep it, and open it after sign-in if the same user signs in within 10 minutes.
8. Android channels `messages`, `money`, `contracts`, `general`, chosen from `data.type`.
9. An open deal room suppresses banners for its own messages.
10. The app marks the notification as read when it is opened from a push and `data.notification_id` is present; add that field in MOB-F01's code if it is missing.

### Business and validation rules
- Links are data from outside: accept only the scheme `crowdraise` and the configured web host, UUIDs in the id places, and known tabs.
- A link never performs an action; it only opens a screen, and that screen loads from the API with the user's rights.
- A screen the user may not see shows "Not available" and a button to the dashboard.
- Push failures never block the app; without Firebase files the `dev` flavour runs with push switched off and says so in settings.

### Non-functional
- A tap opens the screen within 2 s from the background and 4 s from closed.

### Out of scope
- Rich media, action buttons, badges.

## 4. Design
- **One parser for every source** (push, app link, banner), written as pure Dart, so all states behave the same and can be tested without a device.

## 5. Architecture Diagrams
```mermaid
flowchart TD
  F[foreground message] --> B[banner] --> P[DeepLinkParser]
  G[background tap] --> P
  K[closed, initial message] --> P
  P --> S{signed in and active?}
  S -->|no| H[keep 10 min, then sign in]
  H --> R[route]
  S -->|yes| R
  P -->|unknown| N[notifications]
```

## 6. Implementation Steps
1. Write the parser and the pending-link store.
2. Set up Firebase per flavour, permission, token and channels.
3. Connect the three states and the suppression rule.
4. Write the README steps, including the manual check on real devices.
5. Run the checks and update the documents.

## 7. Done when
- [ ] `make lint` and `make test-mobile` are clean; no backend file changed unless Section 3 says so.
- [ ] Every notification type with `push` opens the right screen from all three states on an Android emulator (list them in the report).
- [ ] The same on iOS. The simulator can show pushes from a file (`xcrun simctl push`); a real device is needed for APNs.
- [ ] After logout the device gets no push.
- [ ] A link with a wrong scheme, a broken id or an unknown path opens `/notifications`.
- [ ] A tap while signed out leads to the screen after sign-in, but not for a different user.

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/mob-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] `progress.md` updated
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report

**Files:** `lib/features/push/`, `MainActivity.kt` (channels), `deploy/` (app-link files with placeholders).

**As built:** permission is asked after the first dashboard; a banner while the app is open, except in the room it is about; taps from the background and from a closed app; links kept for 10 minutes for the same user. A link only opens a screen, and only to a known address.

**Deviation:** no `flutter_local_notifications`. It needs an Android SDK that the current build tools cannot use, and the system and an in-app banner cover its job.

**Not verified:** a real push. It needs the owner's Firebase project (MOB-Q1).

**Checks:** see Section 12 of `tests/README.md`. Tests of this feature: T68–T76, written together with it.
