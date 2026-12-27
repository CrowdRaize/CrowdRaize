# Module: Mobile App (Flutter) (MOB)

## 0. Instructions to the Implementer
All features of this module are implemented and tested. Do not add features. Your job: run end-to-end pipeline checks across the features, finalise the architecture file, and write the module report.
Before starting, confirm every feature in `progress.md` is ✅ **and** the MOB test README row is ✅ with its gate met (MOB-T01 … MOB-T82 passing). One exception is allowed: MOB-F06 may be 🟡 and T63 blocked if LEGAL's briefing isn't built; say so at the top of your report. If anything else is missing, stop and report.
The module's tests live in `tests/README.md` (A-33). This file adds only the cross-feature pipeline checks in Section 4.

## 1. Module Overview
MOB is the founder and investor app for Android and iOS. Users sign in, follow their verification, see their dashboard (also offline), negotiate in the deal room, read and sign contracts, follow payments, handle milestones and disputes, and open the right screen from a push. A small backend part provides the version check, device registration and app links.

### Final public interface
- **HTTP (`/api/v1`)**: `GET /mobile/config`, `POST /mobile/devices`, `DELETE /mobile/devices/{id}`.
- **Python**: push-target resolver, `links.to_app_link`, `PushResult`.
- **App routes and links**: see `architecture/mob-module.md`.
- **Commands**: `make test-mobile`, `make mobile-run`.

### How other modules consume it
PLAT asks this module for push targets and links. Any module that adds a notification with the `push` channel must check that its path is covered by `links.to_app_link`.

## 2. Feature Index

| Order | ID | Feature | Prompt file |
|---|---|---|---|
| 1 | MOB-F01 | Mobile backend: config, devices, push targets | [features/MOB-F01-mobile-backend-config-devices-push-targets.prompt.md](../features/MOB-F01-mobile-backend-config-devices-push-targets.prompt.md) |
| 2 | MOB-F02 | Flutter scaffold and API client | [features/MOB-F02-flutter-scaffold-and-api-client.prompt.md](../features/MOB-F02-flutter-scaffold-and-api-client.prompt.md) |
| 3 | MOB-F03 | Mobile auth, onboarding status and settings | [features/MOB-F03-mobile-auth-onboarding-status-and-settings.prompt.md](../features/MOB-F03-mobile-auth-onboarding-status-and-settings.prompt.md) |
| 4 | MOB-F04 | Mobile dashboards with offline cache | [features/MOB-F04-mobile-dashboards-with-offline-cache.prompt.md](../features/MOB-F04-mobile-dashboards-with-offline-cache.prompt.md) |
| 5 | MOB-F05 | Mobile deal room | [features/MOB-F05-mobile-deal-room.prompt.md](../features/MOB-F05-mobile-deal-room.prompt.md) |
| 6 | MOB-F06 | Mobile contracts, legal and milestones | [features/MOB-F06-mobile-contracts-legal-and-milestones.prompt.md](../features/MOB-F06-mobile-contracts-legal-and-milestones.prompt.md) |
| 7 | MOB-F07 | Push notifications and deep links | [features/MOB-F07-push-notifications-and-deep-links.prompt.md](../features/MOB-F07-push-notifications-and-deep-links.prompt.md) |
| — | Tests | MOB test README | [tests/README.md](../tests/README.md) |

## 3. Final Architecture
Update `architecture/mob-module.md` so every node is ✅ and matches the code, then copy its component and ER diagrams here.

```mermaid
sequenceDiagram
  participant M as Module (e.g. MILE)
  participant N as notifications
  participant D as mobile backend
  participant F as FCM
  participant A as App
  M->>N: notify(user, type, path)
  N->>D: devices and app link
  N->>F: push
  F->>A: message
  A->>A: parse link, check session
  A->>M: load the screen through the API
```

## 4. Full-Pipeline Checks
Write as `apps/mobile/integration_test/pipeline_test.dart`, with `apps/core/crowdraise/mobile/tests/test_mob_pipeline.py` for the backend side. Run on an Android emulator and an iOS simulator against the local stack.

| ID | Journey | Expected |
|---|---|---|
| P01 | Register on mobile → upload ID → Admin approves on the web → dashboard | the app moves on without a new sign-in |
| P02 | Founder on mobile, investor on the web: negotiate, agree terms, confirm the summary | same history and terms on both |
| P03 | Contract → sign → fund → submit evidence → approve → release | states right on both devices; money once |
| P04 | Reject → dispute → answer on mobile → Admin decides | both see the result and get a push |
| P05 | Connection lost during P02 and P03 | nothing lost, nothing sent twice |
| P06 | Two users on one phone, one after the other | no data, cache or push of the first user |
| P07 | Every push type, three app states | right screen |
| P08 | Update forced while the app is in use | blocked at the next start or return to the foreground |
| P09 | Accessibility and size: 360 dp, 200% text, screen reader | main journeys can be completed |
| P10 | Regression | `make test`, `make test-mobile`, both release builds |

## 5. Implementation Steps
1. Write the pipeline checks, reusing the README fixtures.
2. Run them. For each failure find the real defect, fix it in the owning feature in the smallest way, and add a regression test beside the README tests (next free `MOB-T` number).
3. Re-run until the pipeline checks and all suites are green.
4. Do the manual check on one real device per platform and record model, system version and results.
5. Update `architecture/mob-module.md`, `progress.md` (module row ✅) and fill the report below.

## 6. Definition of Done
- [ ] P01–P10 written and passing on an emulator and a simulator; full suites green apart from listed environment-only failures
- [ ] Real-device check recorded, or listed as open with the reason (for example no APNs key)
- [ ] `architecture/mob-module.md` matches the code; changes to PLAT recorded in its architecture file
- [ ] `progress.md`: every row, the test row and the module row ✅, or MOB-F06 🟡 with the reason
- [ ] MOB-A1 … MOB-A26 reviewed; MOB-Q1 … MOB-Q4 answered or raised with the project owner
- [ ] No TODOs, hard-coded secrets, Firebase files or skipped tests left behind

## 7. Module Report (left blank; the Implementer fills this in)
- Final architecture as built
- Commands run and real results, with devices and system versions
- Defects found and how they were fixed
- Deviations and open questions
- Known limitations and follow-ups
