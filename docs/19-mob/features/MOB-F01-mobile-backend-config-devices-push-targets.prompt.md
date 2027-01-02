# MOB-F01: Mobile backend: config, devices, push targets

Module: MOB (Mobile App (Flutter))   Order: 1 of 7   Size: S
Depends on: PLAT-F16, AUTH-F04   Unlocks: MOB-F02

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/mob-module.md` (MOB-A1 to A5) and the Implementation Reports of PLAT-F16 (notifications, `providers_push.py`) and AUTH-F04 (sessions, logout). Reuse them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All MOB tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Give the mobile app what it needs from the backend: a version check, device registration, and pushes that reach the right devices and open the right screen (§8 M13 API, module rules 1, 2 and 6).

## 2. Context From Earlier Work
Exists as built:
- `notifications.register_push_targets(fn(user_id) -> list[token])`; `deliver` sends `data={"path": ..., "type": ...}` through `providers.get("push").send(tokens, title, body, data) -> list[str]`.
- `FcmPush.send` skips a 4xx answer silently and returns fewer ids, so the caller cannot tell **which** token is dead.
- The access gate already lets `/mobile/` through for users who are not active yet (`GATE_ALLOWED_PREFIXES`).
- `LogoutView`, `LogoutAllView`, `session.revoked`; field encryption as used for integration tokens.

Not built yet: no `crowdraise.mobile` app.

If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional
1. Create the app `crowdraise.mobile` (label `mobile`) and register it.
2. `GET /mobile/config?platform=android|ios&version=1.4.2` (no sign-in) → `{update: none|soft|forced, min_supported_version, latest_version, store_url, feature_flags}`. `forced` when the version is below the minimum, `soft` when below the latest. Compare as semantic versions.
3. Model `Device` (`module.md` §6). `POST /mobile/devices {platform, fcm_token, app_version, locale?}` → `{id}`; `DELETE /mobile/devices/{id}`.
4. Registering the same token again updates the row. A token that belongs to another user moves to the caller.
5. Register the push-target resolver: tokens of the user's devices that are not revoked.
6. Extend the push provider: `send` returns `list[PushResult(token, message_id|None, error|None)]`. FCM `UNREGISTERED` and invalid-token answers give `error="unregistered"`; `deliver` calls a hook that revokes those devices. Update the fake (with `fail_token(token, error)`) and the pinned tests.
7. `links.to_app_link(path, type, payload) -> str` turns a web path into `crowdraise://…`, and `deliver` adds it as `data.link`; `path` and `type` stay.

| Web path | App link |
|---|---|
| `/deals/{id}…` | `crowdraise://deals/{id}` |
| `/contracts/{id}#payments` and payment types | `crowdraise://contracts/{id}?tab=payments` |
| `/contracts/{id}?tab=milestones` or a milestone type, with a `milestone_id` in the payload | `crowdraise://contracts/{id}/milestones/{mid}` |
| `/contracts/{id}…` | `crowdraise://contracts/{id}` |
| `/disputes/{id}` | `crowdraise://disputes/{id}` |
| `/onboarding/…`, `/account-status` | `crowdraise://onboarding` |
| `/settings/…` | `crowdraise://settings` |
| `/startups/…`, `/admin/…` and anything else | `crowdraise://notifications` |

   The table covers the paths in use when this was written (`/contracts/{id}`, its `/draft`, `/terminate`, `?tab=milestones` and `#payments` forms, `/deals/{id}`, `/disputes/{id}`, `/onboarding/…`, `/account-status`, `/settings/payouts`, `/settings/security`, `/startups/{id}/…`). Search for `path=` again and cover anything new. `deliver` must pass the payload to the mapper for the milestone id.
8. `logout-all`, a password change and suspension revoke the user's devices; a plain logout removes its own device through `DELETE`.

### Business and validation rules
- Tokens are stored encrypted, with a unique SHA-256 hash for lookups. They never appear in responses, logs or audit rows.
- Another user's device id → 404. `DELETE` is safe to repeat.
- At most 10 active devices per user; the oldest is revoked.
- Unknown platform or a version that can't be read → 400.
- Settings: `MOBILE_MIN_VERSION`, `MOBILE_LATEST_VERSION`, `MOBILE_STORE_URL_ANDROID`, `MOBILE_STORE_URL_IOS`, `MOBILE_FEATURE_FLAGS`.

### Non-functional
- `config` is cached for 60 seconds and answers in under 50 ms. Push text contains no amounts beyond what the notification already shows.

### Out of scope
- The app itself. Silent pushes, badges.

## 4. Design
- **Return a result per token**, because revoking a dead device needs to know which one it was.
- **Map links on the server.** Old app versions stay correct when web paths change.

## 5. Architecture Diagrams
```mermaid
sequenceDiagram
  participant N as notifications.deliver
  participant D as mobile devices
  participant F as FCM
  participant A as App
  N->>D: tokens for user
  N->>F: send with data.link
  F-->>N: result per token
  N->>D: revoke unregistered
  F-->>A: push, tap opens data.link
```

## 6. Implementation Steps
1. Create the app, model, migration, config and device endpoints.
2. Extend the push provider and `deliver`; update the notification tests.
3. Write `links.py` from the real list of paths; connect the revocations.
4. Run the checks; update the architecture file, `progress.md` and Section 9.

## 7. Done when
- [ ] `make lint` is clean. The full suite is green with fakes forced (your `infra/.env` may select real providers): `PROVIDER_EMAIL=fake PROVIDER_PUSH=fake PROVIDER_LLM=fake PROVIDER_OAUTH_GOOGLE=fake PROVIDER_OAUTH_LINKEDIN=fake make test`.
- [ ] `python manage.py makemigrations --check` reports no changes.
- [ ] Manual check: versions below the minimum, between, and equal to the latest → `forced`, `soft`, `none`; `1.10.0` counts as newer than `1.9.0`.
- [ ] Registering one token as user A and then B leaves one row, owned by B.
- [ ] Shell: a notification reaches a registered device with the right `data.link`; an unregistered token is revoked and gets nothing next time.
- [ ] A pending user can register a device.
- [ ] `/api/v1/schema` lists `mobile_config`, `mobile_device_register`, `mobile_device_delete`.

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/mob-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] `progress.md` updated
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report

**Files:** `apps/core/crowdraise/mobile/` (config, devices, app version header), `notifications/links.py` (web path to app link), `notifications/providers_push.py` (one result per device, and the Android channel).

**As built:** `GET /mobile/config`, `POST`, `GET` and `DELETE /mobile/devices`. A push carries `path`, `type`, `link` and, when the notification is in the list, `notification_id`.

**Beyond the plan**
- `Device.session_id` ties a phone to its sign-in, so ending that session also stops its pushes.
- FCM messages name an Android channel: `messages`, `money`, `contracts` or `general`. The app creates the same four.

**Checks:** see Section 12 of `tests/README.md`. Tests of this feature: T01–T12, written together with it.
