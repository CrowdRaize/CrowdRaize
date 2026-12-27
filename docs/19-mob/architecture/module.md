# Module 19 MOB: Mobile App (Flutter)

Build order: **19** of 19  ·  Code: `MOB`  ·  Features: 7  ·  Spec source: M13 (FE-1–FE-4; FR13.1.1–13.1.4; UIFR10.1–10.4; OE-2, OE-7; HI-1; SI-6; USE-6)

Status: Phase 1 (decomposition, rebuilt from spec v1.5). Feature prompt files are written on `Generate module: MOB`. 

## 1. Purpose

Give founders and investors a Flutter app for Android and iOS with auth, onboarding status, dashboards with an offline cache, the real-time deal room with the private agent panel, contract and legal views including signing hand-off and milestone actions, and FCM push notifications that deep-link into the right screen.

## 2. Scope

- Backend: version-gating config endpoint, device registration, push-target registry for PLAT notifications.
- Flutter scaffold (Riverpod, go_router, dio), secure storage, API client and error handling.
- Auth (local + social), onboarding status and ID upload, role routing, settings, notification preferences, forced/soft update (FR13.1.1).
- Dashboards with read-only offline cache (FR13.1.2, UIFR10.1).
- Deal room with WS reconnect, agent panel and terms panel (FR13.1.3, UIFR10.2).
- Contracts, legal briefing, BoldSign in-app browser hand-off, milestone approve/reject and evidence upload (UIFR10.3).
- FCM push, token refresh, deep links in foreground/background/killed states (FR13.1.4, UIFR10.4).
- Funding instructions, held-payment status, accreditation status and dispute raise/respond on mobile (§12).

### Not in scope

- Admin screens.
- Marketplace seller console (web only, A).
- Biometric unlock and certificate pinning (MAY; follow-ups).

## 3. Dependencies

| Module | What this module uses from it |
|---|---|
| 01 PLAT (Platform Foundation) | notifications |
| 02 AUTH (Authentication & Authorization) | tokens, mobile refresh |
| 03 ONBD (Profile Onboarding & User Verification) | onboarding/verification |
| 09 NEGO (Assisted Chat Mode / Negotiation) | deal room |
| 10 CNTR (Contract Core & State Machine) | contracts |
| 11 LEGAL (Legal Context Agent & E-Signature) | briefings, signing |
| 13 MILE (Milestones, Releases & Founder Payouts) | milestones |
| 15 DASH (Founder & Investor Dashboards and Workspace Sync) | dashboards |
| 18 ADMN (Admin Panel & Dispute Resolution) | dispute raise and respond |
| 12 FUND (Ledger, Held Payments & Contract Funding) | funding instructions and held-payment status |

Used by: —

## 4. User stories

- As a founder or investor, I sign in on my phone and land on my role's dashboard, which still shows the last data when I'm offline.
- As a party, I negotiate in the deal room on mobile with full history, my private agent and the shared terms.
- As a party, I read my contract, briefing and milestones, sign via BoldSign, and approve/reject (investor) or upload evidence (founder).
- As a user, I get push notifications for deadlines, releases, payments, state changes, messages and signatures, and tapping one opens the right screen.
- As a user, I'm told to update the app when my version is too old.

## 5. Features

Ordered so each feature depends only on earlier features (in this module or in earlier modules).

| # | ID | Feature | Size | Depends on | Spec |
|---|---|---|---|---|---|
| 1 | MOB-F01 | Mobile backend: config, devices, push targets | S | PLAT-F16, AUTH-F04 | §8 M13 API |
| 2 | MOB-F02 | Flutter scaffold and API client | M | MOB-F01 | FR13.1.1, A-06 |
| 3 | MOB-F03 | Mobile auth, onboarding status and settings | M | MOB-F02, ONBD-F07 | FR13.1.1 |
| 4 | MOB-F04 | Mobile dashboards with offline cache | M | MOB-F03, DASH-F06 | FR13.1.2, UIFR10.1 |
| 5 | MOB-F05 | Mobile deal room | M | MOB-F04, NEGO-F13 | FR13.1.3, UIFR10.2 |
| 6 | MOB-F06 | Mobile contracts, legal and milestones | M | MOB-F05, LEGAL-F10, MILE-F05, FUND-F09, ADMN-F06 | UIFR10.3 |
| 7 | MOB-F07 | Push notifications and deep links | M | MOB-F06 | FR13.1.4, UIFR10.4 |

### MOB-F01: Mobile backend: config, devices, push targets  (S)

- **Description:** Version-gating config endpoint, device registration/removal, and registration of the push-target resolver so PLAT notifications reach devices through FCM.
- **Inputs:** Endpoints per interface.
- **Outputs:** Devices; FCM pushes via PLAT.
- **Key rules:**
  - Rules per module rules; endpoints allowed through the access gate.
- **Depends on:** PLAT-F16, AUTH-F04  ·  **Unlocks:** MOB-F02
- **Spec:** §8 M13 API
- **Prompt file (Phase 2):** `features/MOB-F01-mobile-backend-config-devices-push-targets.prompt.md`

### MOB-F02: Flutter scaffold and API client  (M)

- **Description:** Flutter app in `apps/mobile` with flavours (dev, prod), Riverpod, go_router, dio client with auth interceptor and refresh, error envelope parsing, secure storage, theming, AI label and legal disclaimer widgets, CI job for `flutter analyze` and `flutter test`.
- **Inputs:** `API_BASE_URL`, `RT_URL` via `--dart-define`.
- **Outputs:** App shell and shared widgets.
- **Key rules:**
  - Product name CrowdRaise; min screen width 360 dp.
- **Depends on:** MOB-F01  ·  **Unlocks:** MOB-F03
- **Spec:** FR13.1.1, A-06
- **Prompt file (Phase 2):** `features/MOB-F02-flutter-scaffold-and-api-client.prompt.md`

### MOB-F03: Mobile auth, onboarding status and settings  (M)

- **Description:** Login, register, social sign-in (Google, LinkedIn via AppAuth/PKCE), onboarding status with ID document upload, role routing, settings, notification preferences, logout (device removal), forced/soft update gate.
- **Inputs:** Auth, onboarding, notifications, mobile config APIs.
- **Outputs:** Screens and routing guards.
- **Key rules:**
  - Non-active users only see onboarding status/upload screens.
- **Depends on:** MOB-F02, ONBD-F07  ·  **Unlocks:** MOB-F04
- **Spec:** FR13.1.1
- **Prompt file (Phase 2):** `features/MOB-F03-mobile-auth-onboarding-status-and-settings.prompt.md`

### MOB-F04: Mobile dashboards with offline cache  (M)

- **Description:** Founder and investor dashboards (cards, funding progress, milestones, countdowns, balances, held payment, returns) with live invalidation and an offline cache.
- **Inputs:** Dashboard APIs + WS.
- **Outputs:** `/dashboard`.
- **Key rules:**
  - Offline rules per module rules.
- **Depends on:** MOB-F03, DASH-F06  ·  **Unlocks:** MOB-F05
- **Spec:** FR13.1.2, UIFR10.1
- **Prompt file (Phase 2):** `features/MOB-F04-mobile-dashboards-with-offline-cache.prompt.md`

### MOB-F05: Mobile deal room  (M)

- **Description:** Deals list and deal room: history, real-time messages with reconnect and gap-fill, private agent panel (ask, use, dismiss), shared terms with agree, summary confirm.
- **Inputs:** Deal APIs + WS.
- **Outputs:** `/deals`, `/deals/:id`.
- **Key rules:**
  - Use inserts into the composer; never auto-sends.
- **Depends on:** MOB-F04, NEGO-F13  ·  **Unlocks:** MOB-F06
- **Spec:** FR13.1.3, UIFR10.2
- **Prompt file (Phase 2):** `features/MOB-F05-mobile-deal-room.prompt.md`

### MOB-F06: Mobile contracts, legal and milestones  (M)

- **Description:** Contract list/detail with state timeline, phases and pay links, milestones, private briefing, signing hand-off in an in-app browser, investor approve/reject, founder evidence upload with camera/gallery. Adds ACH funding instructions (view only, with fees), accreditation-required banner and dispute raise/respond.
- **Inputs:** Contract, legal, milestone, file APIs.
- **Outputs:** `/contracts/*` routes.
- **Key rules:**
  - LI-1 disclaimer on legal screens; approve/reject send Idempotency-Key.
- **Depends on:** MOB-F05, LEGAL-F10, MILE-F05, FUND-F09, ADMN-F06  ·  **Unlocks:** MOB-F07
- **Spec:** UIFR10.3
- **Prompt file (Phase 2):** `features/MOB-F06-mobile-contracts-legal-and-milestones.prompt.md`

### MOB-F07: Push notifications and deep links  (M)

- **Description:** FCM setup (Android + iOS/APNs), permission prompt, token registration and refresh, foreground banners, deep-link routing in all three app states, integration tests.
- **Inputs:** FCM messages with `data.link`.
- **Outputs:** Correct navigation.
- **Key rules:**
  - Deep-link scheme per module rules; unknown link → notifications screen.
- **Depends on:** MOB-F06  ·  **Unlocks:** —
- **Spec:** FR13.1.4, UIFR10.4
- **Prompt file (Phase 2):** `features/MOB-F07-push-notifications-and-deep-links.prompt.md`

## 6. Data entities

| Entity | Fields | Notes |
|---|---|---|
| Device | id, user, platform {android, ios}, fcm_token (encrypted), token_hash (unique), app_version, locale, last_seen, revoked_at | §7 |
| MobileConfig (settings) | min_supported_version, latest_version, store_urls{android, ios}, feature_flags{} | Env/config, not a table. |

### Relationships

```mermaid
erDiagram
  USER ||--o{ DEVICE : "registers"
  DEVICE ||--o{ NOTIFICATION : "receives push for"
```

## 7. Business rules

1. `GET /mobile/config?platform=&version=` → `{update: none|soft|forced, min_supported_version, latest_version, store_url}`; forced when version < min_supported_version (semver compare).
2. `POST /mobile/devices {platform, fcm_token, app_version}` upserts by token hash for the caller; re-registering a token owned by another user moves it (logout on shared device); `DELETE /mobile/devices/{id}` on logout. Push targets = non-revoked devices; FCM `UNREGISTERED` responses revoke the device.
3. Tokens: refresh token in `flutter_secure_storage`; access token in memory; mobile login sends `X-Client: mobile`.
4. Offline cache: last successful dashboard JSON stored (Hive/sqflite) per user; shown read-only with "Last updated <time>"; all actions disabled offline.
5. WS: reconnect with exponential backoff (1 s → 30 s), gap-fill by `last_seq`, refresh token on 4401.
6. Deep links: `crowdraise://deals/{id}`, `crowdraise://contracts/{id}`, `crowdraise://contracts/{id}/milestones/{mid}`, `crowdraise://notifications`; push payload `data.link`; handled in foreground (in-app banner), background (tap) and terminated (initial message) states.
7. Signing: open the embedded signing URL from `POST /contracts/{id}/signing-url` in an in-app browser; on return, poll signature status (never set it locally).
8. Push events per spec §8 M13.5 and §11 (milestone deadlines, releases, payment due, state changes, new messages, signatures).
9. Admin accounts cannot sign in on mobile; the app shows "Admin accounts use the web Admin Panel" on `403 admin_web_only`.
10. Push for `phase.funding_instructions`, `payment.returned`, `accreditation.expiring` and dispute deadlines deep-links to the contract's payment or dispute screen.

## 8. Draft public interface

Routes are under `/api/v1` unless they start with `/health`, `/internal`, `/ws` or `/v1` (AI service). Conventions are in `02-implementer-instructions.md`.

- `GET /mobile/config`, `POST /mobile/devices`, `DELETE /mobile/devices/{id}`
- Flutter routes: `/login`, `/register`, `/onboarding-status`, `/dashboard`, `/deals`, `/deals/:id`, `/contracts`, `/contracts/:id`, `/contracts/:id/briefing`, `/contracts/:id/milestones/:mid`, `/notifications`, `/settings`

## 9. Acceptance criteria

- [ ] Login → dashboard → chat → contract works on an Android emulator and an iOS simulator in integration tests (and is manually checked on one real device each; the manual check is recorded in the report).
- [ ] A push tap deep-links correctly in foreground, background and killed states.
- [ ] Forced update blocks the app; soft update shows a dismissible banner.

## 10. Assumptions that apply

See `00-overview.md` §3: A-06. Rules in this file marked "(A)" are module-level assumptions filling a gap in the spec.
