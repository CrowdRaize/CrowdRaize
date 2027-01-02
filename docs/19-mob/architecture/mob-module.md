# MOB module architecture (living document)

The Implementer updates this file after every feature: change the feature's node from `⬜ planned` to `✅ built`, add components, edges and data that really exist, and correct anything that differs from the plan. This module has no features owned by the frontend engineer: the mobile app is built from these prompts.

## Test pattern for this module
Feature files do **not** ask for new automated tests (A-33). After MOB-F07 the Implementer receives `tests/README.md`: pytest for the backend part, `flutter test` for units and widgets, and `integration_test` on an emulator and a simulator. Then `mob.module.prompt.md` runs the pipeline checks.

## Rules from the spec that shape this module

| Rule | What it means here |
|---|---|
| The server decides | Status, next step, money and permissions come from the API. The app calculates nothing. |
| Refresh token in secure storage, access token in memory | Module rule 3. |
| Read-only offline | Only the last dashboard is kept on the device. |
| No Admin on mobile | `403 admin_web_only`. |
| AI and legal labels (LI-1, LI-11, LI-8) | Shared widgets on every such screen. |
| Held payment, not escrow (`[PAY]`) | Same wording as the web. |

## Module assumptions (MOB-A1 …)
Rows marked **(owner)** should be confirmed by the project owner.

| ID | Assumption | Why |
|---|---|---|
| MOB-A1 | Core app `crowdraise.mobile`; Flutter app in `apps/mobile`. | `02-implementer-instructions.md` §4, A-06. |
| MOB-A2 | `PushProvider.send` returns one result per token. | Today a dead token can't be identified, so it could never be revoked. |
| MOB-A3 | The server maps web paths to app links and sends `data.link` beside `path`. | Notifications carry only `path` today. |
| MOB-A4 | At most 10 active devices per user. | Limits abuse; not in the spec. |
| MOB-A5 | Log out everywhere, password change and suspension revoke devices. | A signed-out phone must not get private pushes. |
| MOB-A6 | Riverpod, go_router, dio. | Named in `module.md`. |
| MOB-A7 | Android 7 (API 24) and iOS 14 as minimum. **(owner)** | Not in the spec. |
| MOB-A8 | Typed models are written by hand and checked against the schema. | Only part of the API is used. |
| MOB-A9 | No CI pipeline is created; `make test-mobile` is the entry point. | The repository has none. |
| MOB-A10 | The app id is `com.crowdraise.app`. **(owner)** | Needed for the stores. |
| MOB-A11 | Social sign-in returns through an `https` app link, not a custom scheme. | LinkedIn refuses custom schemes, and Core validates a URL. |
| MOB-A12 | The interview and CV mapping stay on the web. | `module.md` lists only status and ID upload. |
| MOB-A13 | Engineers can sign in but have no home of their own. | The seller console is web only. |
| MOB-A14 | Password reset finishes on the web. | One secure path. |
| MOB-A15 | Only dashboards are cached. | Rule 4; other data is private. |
| MOB-A16 | `seq` is the only order of messages. | NEGO guarantees it has no gaps. |
| MOB-A17 | Private positions are edited on the web only. **(owner)** | Not in the F05 list. |
| MOB-A18 | Signing and payment open in an in-app browser. | Rule 7. |
| MOB-A19 | The briefing is hidden behind a flag until LEGAL provides it. | It wasn't in the code when this was written. |
| MOB-A20 | Signature polling lasts 60 seconds, then a push follows. | Webhooks can be slow. |
| MOB-A21 | Links open only for hosts on a list from the config. | Stops a manipulated link from opening a false payment page. |
| MOB-A22 | Contracts and documents are not stored on the device. | Same as A15. |
| MOB-A23 | Permission for pushes is asked after the first dashboard visit. | Better acceptance; Android 13 and iOS both need it. |
| MOB-A24 | A link received while signed out is kept for 10 minutes, for the same user. | Otherwise it would be lost or shown to someone else. |
| MOB-A25 | A deep link never performs an action. | Safety. |
| MOB-A26 | Firebase files are not in the repository. | They belong to the owner's project. |

## Open questions for the project owner

| ID | Question | Built until answered |
|---|---|---|
| MOB-Q1 | Who creates the Firebase project, APNs key and store accounts? | The `dev` flavour runs without push. |
| MOB-Q2 | Are the app id (A10) and minimum versions (A7) right? | As written. |
| MOB-Q3 | Which web host serves the app-link files (`assetlinks.json`, `apple-app-site-association`)? | `WEB_URL`; the files are prepared in `apps/mobile/deploy/`. |
| MOB-Q4 | Is Codemagic, GitHub Actions or nothing planned for builds? | Nothing. |

## What MOB uses from other modules

| Used | From | By |
|---|---|---|
| Notifications, push provider, files | PLAT | F01, F03, F07 |
| Sessions, social sign-in | AUTH | F01, F03 |
| Onboarding state, verification, accreditation | ONBD | F03, F06 |
| Dashboards | DASH | F04 |
| Deals, terms, agent | NEGO | F05 |
| Contracts, disputes | CNTR, ADMN | F06 |
| PDF, signing; briefing | LEGAL | F06 |
| Phases, instructions, fees, held payment | FUND | F06 |
| Milestones, statement | MILE | F06 |

If a name differs when you build, adapt the call site and record it in your report. If something does not exist at all, stop and report.

## Component diagram

```mermaid
flowchart TB
  subgraph APP["apps/mobile (Flutter)"]
    F02[F02 scaffold, API client, realtime 🟡 built]
    F03[F03 sign-in, onboarding, settings 🟡 built]
    F04[F04 dashboards + cache 🟡 built]
    F05[F05 deal room 🟡 built]
    F06[F06 contracts, milestones, disputes 🟡 built]
    F07[F07 push + deep links 🟡 built]
  end
  subgraph CORE["Core"]
    F01[F01 mobile: config, devices, links 🟡 built]
    API[existing REST API]
    NOTE[PLAT notifications]
  end
  RT[realtime service]
  FCM[FCM / APNs]
  F02 --> F03 --> F04 --> F05 --> F06 --> F07
  F02 -- REST --> API
  F02 -- WebSocket --> RT
  F03 --> F01
  F07 -- register device --> F01
  NOTE -- targets, link --> F01
  NOTE --> FCM --> F07
```

## Data model

```mermaid
erDiagram
  USER ||--o{ DEVICE : registers
  DEVICE {
    uuid id PK
    uuid user_id
    string session_id
    string platform "android|ios"
    bytes fcm_token "encrypted"
    string token_hash UK
    string app_version
    string locale
    datetime last_seen
    datetime revoked_at
  }
```

On the device: the refresh token (secure storage), one dashboard JSON per user, theme, closed update banner, pending link (memory).

## Routes

| Route | Feature |
|---|---|
| `/login`, `/register`, `/onboarding-status`, `/settings` | F03 |
| `/dashboard`, `/notifications` | F04 |
| `/deals`, `/deals/:id` | F05 |
| `/contracts`, `/contracts/:id`, `/contracts/:id/milestones/:mid`, `/contracts/:id/briefing`, `/disputes/:id` | F06 |

## App links

| Link | Screen |
|---|---|
| `crowdraise://deals/{id}` | deal room |
| `crowdraise://contracts/{id}` (`?tab=payments`) | contract |
| `crowdraise://contracts/{id}/milestones/{mid}` | milestone |
| `crowdraise://disputes/{id}` | dispute (added to `module.md`'s list because of rule 10) |
| `crowdraise://onboarding`, `crowdraise://settings` | onboarding status, settings (added, because existing notifications point there) |
| `crowdraise://notifications` and everything unknown | notifications |

## As built

| Layer | Where | Rule |
|---|---|---|
| Server access | `lib/core/api/` | The only place that talks HTTP. Every error becomes an `ApiException` with a text for people. |
| Session | `lib/core/auth/` | Refresh token in secure storage, access token in memory. |
| Realtime | `lib/core/realtime/` | A socket only says that something changed or adds a message. The API stays the truth. |
| Screens | `lib/features/*/presentation/` | Money and permissions are shown as the API sends them. |

- `redirectFor(session, path)` in `lib/app/router.dart` is the only place that decides who may open which screen.
- Every link, from a push or a browser, passes `DeepLinkParser`. Unknown links open the notifications.
- Pages on other sites open only when their host is on the list of `GET /mobile/config`.
- `MainActivity.kt` blocks screenshots on private screens and creates the push channels.

**Differences from the plan** are listed in Section 9 of each feature file. The main ones: iOS 15 instead of 14, disputes cannot be answered yet, and tables of terms are edited on the web.
