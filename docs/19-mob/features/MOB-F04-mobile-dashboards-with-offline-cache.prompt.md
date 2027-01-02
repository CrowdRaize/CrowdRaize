# MOB-F04: Mobile dashboards with offline cache

Module: MOB (Mobile App (Flutter))   Order: 4 of 7   Size: M
Depends on: MOB-F03, DASH-F06   Unlocks: MOB-F05

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/mob-module.md` (MOB-A15) and the Implementation Reports of MOB-F03 and DASH-F01, F02 and F06. Reuse them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All MOB tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Show founders and investors their dashboard with live updates, and the last known data when they are offline (FR13.1.2, UIFR10.1, module rule 4).

## 2. Context From Earlier Work
- `GET /dashboards/founder` and `/dashboards/investor`; WebSocket channel `dashboard:{user_id}` with `dashboard.invalidate {sections|reason}`.
- MOB-F02 `RealtimeClient`, cache package, `OfflineBanner`; MOB-F03 session.
- If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional
1. `/dashboard` for founders: startups, deals, contracts, funding progress, milestones with countdown, held payment, payouts, distributions.
2. `/dashboard` for investors: portfolio, deals, contracts, payments due, milestones to review, returns and distributions, accreditation expiry.
3. Pull to refresh, refresh on return to the foreground, and on `dashboard.invalidate` (at most once every 2 seconds).
4. Cache: after each success store the JSON with user id, role, app version and time. Offline, or when loading fails, show it with "Last updated {time}".
5. A connectivity state for the whole app. Offline: every action button is disabled with a hint, and lists can still be read.
6. Bottom navigation: Dashboard, Deals, Contracts, Notifications, Settings. `/notifications` shows the list with read state and "read all".

### Business and validation rules
- The cache belongs to one user. Another user or a new cache version never reads it; logout deletes it.
- Only dashboards are cached. Contracts, messages and documents are not (MOB-A15).
- Money, dates and counts are shown exactly as the API sends them. No calculation in the app.
- Countdowns use the due date from the server and update every minute.
- "Held payment" is the only name for held money.

### Non-functional
- Cached dashboard visible within 500 ms of opening. Smooth scrolling with 50 contracts.

### Out of scope
- Editing anything, charts beyond a progress bar, engineer dashboard.

## 4. Design
- **Show the cache first, then refresh.** The screen is never empty for a returning user, and the time label makes old data clear.

## 5. Architecture Diagrams
```mermaid
sequenceDiagram
  participant U as Screen
  participant C as cache
  participant A as API
  participant W as WebSocket
  U->>C: last dashboard
  C-->>U: show with time
  U->>A: load
  A-->>U: fresh data
  U->>C: store
  W-->>U: dashboard.invalidate
  U->>A: reload
```

## 6. Implementation Steps
1. Write models, repository and cache with its version.
2. Write both dashboards from shared cards, then notifications and navigation.
3. Connect realtime and connectivity.
4. Run the checks and update the documents.

## 7. Done when
- [ ] `make lint` and `make test-mobile` are clean; no backend file changed unless Section 3 says so.
- [ ] Against the local stack: both dashboards show the same figures as the web.
- [ ] A change made on the web appears within 5 seconds without a tap.
- [ ] In flight mode, after a restart, the last data and its time are shown and actions are disabled.
- [ ] Signing in as another user never shows the first user's data.
- [ ] Usable at 360 dp and with 200% text.

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/mob-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] `progress.md` updated
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report

**Files:** `lib/features/dashboard/`, `notifications/`, `lib/core/storage/dashboard_cache.dart`.

**As built:** founder and investor dashboards, pull to refresh, the last dashboard offline with its age, notifications list. Engineers start on their notifications.

**Deviation:** the one cached dashboard is a JSON file in the app's private folder, not `hive` or `sqflite`. It is removed on sign-out and never read for another user.

**Checks:** see Section 12 of `tests/README.md`. Tests of this feature: T35–T41, written together with it.
