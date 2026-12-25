# PLAT-F16: Notification framework

Module: PLAT (Platform Foundation)   Order: 16 of 19   Size: M
Depends on: PLAT-F07, PLAT-F09, PLAT-F15   Unlocks: AUTH-F01, CNTR-F02, MOB-F01

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/plat-module.md` and the Implementation Reports of PLAT-F07, PLAT-F09 and PLAT-F15. Reuse `events`, Celery, `providers.register/get`, `rt.publish`, `CursorPagination`, `DomainError` and the PII guard. Do not duplicate them. Do not implement anything outside this file's scope.

## 1. Goal
Every module tells users about things that matter (a payment succeeded, a milestone was approved, a dispute was raised) through one call: `notify(...)`. The framework knows every event type from the spec catalogue, which channels it uses (in-app, email, push), which ones are mandatory, honours each user's preferences, delivers asynchronously at most once per channel, and pushes new in-app notifications live (spec §6.6, §11, SI-6). The frontend engineer builds the bell, list and preference screens on the APIs defined here (PLAT-F18 is theirs).

## 2. Context From Earlier Work
- PLAT-F07: `events.emit/subscribe`, Celery, `drain()`. PLAT-F09: provider registry, `ProviderError`, fakes record `calls`. PLAT-F15: `rt.publish(channel, type, data)`.
- PLAT-F04: `BaseModel`, `User`, `CursorPagination`. PLAT-F06: `crowdraise.audit.pii.assert_no_pii`.
- Mailpit runs in Compose (SMTP 1025, UI 8025).

## 3. Requirements

### Functional (spec §6.6, §11)
1. **Catalogue** `crowdraise/notifications/catalog.py`: a dict `CATALOG[event_type] = EventSpec(title, channels: set[{"in_app","email","push"}], mandatory: bool)`. Mandatory means all its listed channels are always delivered. It mirrors spec §11 exactly:

   | Event type | Channels | M | Title |
   |---|---|---|---|
   | user.email_verification | email | M | Verify your email |
   | verification.approved | in_app, email, push | M | Your identity is verified |
   | verification.rejected | in_app, email, push | M | Identity verification needs attention |
   | verification.document_requested | in_app, email, push | M | More documents needed |
   | artifact.ready | in_app, push | | Your document is ready |
   | artifact.failed | in_app, push | | Document generation failed |
   | artifact.flagged | in_app | | A document needs review |
   | poc.live | in_app, push | | Your PoC is live |
   | poc.spec_generated | in_app | | PoC spec generated |
   | poc.edit_accepted | in_app | | PoC edit accepted |
   | poc.quota_exceeded | in_app | | PoC quota reached |
   | poc.expiring | in_app, email | | Your PoC expires in 7 days |
   | poc.expired | in_app, email | | Your PoC has expired |
   | poc.upgrade_approved / poc.upgrade_rejected / poc.upgrade_started / poc.upgrade_expired | in_app, email | | PoC upgrade approved / rejected / started / expired |
   | startup.published | in_app, email | | A new startup matches your interests |
   | match.high | in_app, email | | New match (80% or higher) |
   | deal.created | in_app, push | | New deal started |
   | deal.message | in_app, push | | New deal message |
   | deal.summary_ready | in_app, email, push | | Deal summary ready |
   | deal.summary_confirmed | in_app, email, push | | Deal summary confirmed |
   | contract.draft_ready | in_app, email, push | M | Contract draft ready |
   | contract.sent_for_signature | in_app, email, push | M | Contract sent for signature |
   | contract.signed | in_app, email, push | M | Contract signed |
   | contract.state_changed | in_app, push | | Contract status changed |
   | contract.held / contract.cleared / contract.returned | in_app, email, push | M | Contract on hold / hold cleared / returned to parties |
   | phase.funding_instructions | in_app, email, push | M | Funding instructions ready |
   | phase.due_reminder | in_app, email, push | M | Payment due soon |
   | phase.overdue | in_app, email, push | M | Payment overdue |
   | payment.succeeded / payment.failed | in_app, email, push | M | Payment received / Payment failed |
   | cooling_off.started / cooling_off.ended | in_app, push | | Cooling-off started / ended |
   | milestone.due / milestone.overdue / milestone.submitted | in_app, email, push | | Milestone due / overdue / submitted |
   | milestone.approved / milestone.rejected | in_app, email, push | M | Milestone approved / rejected |
   | release.completed | in_app, email, push | M | Milestone release completed |
   | pnl.due_reminder / pnl.submitted | in_app, email | | P&L report due / submitted |
   | distribution.completed | in_app, email, push | M | Distribution completed |
   | transfer.failed | in_app, email, push | M | Transfer failed |
   | dispute.raised / dispute.resolved / dispute.response_requested / dispute.apply_failed | in_app, email, push | M | Dispute raised / resolved / response requested / decision could not be applied |
   | dispute.response_overdue / dispute.decision_overdue | in_app, email | | Dispute response overdue / decision overdue |
   | dispute.decision_pending_approval | in_app | | Dispute decision awaits second approval |
   | integration.error / integration.token_expired | in_app, email | | Integration error / Integration needs reconnecting |
   | integration.paused / integration.resumed | in_app, email | | Integration paused / resumed |
   | job.failed | in_app, email | | Background job failed |
   | marketplace.listing_decision / purchase.completed / run.completed / run.failed / payout.sent | in_app, email | | Listing decision / Purchase completed / Run completed / Run failed / Payout sent |
   | payout.held / payout.released / payout.corrected | in_app, email | M | Payout on hold / released / corrected |
   | security.refresh_reuse / security.new_login | email | M | Security alert: session reuse / New sign-in |
   | admin.2fa_locked | email | M | Admin account locked |
   | account.warned / account.suspended / account.reinstated | in_app, email | M | Account warning / suspended / reinstated |
   | moderation.decided / moderation.appeal_decided | in_app, email | | Moderation decision / Appeal decision |
   | ai_budget.level_changed | in_app, email | | AI budget level changed |
   | ai.paused_notice | in_app | | AI features paused |
   | settings.changed | in_app, email | M | Platform setting changed |
   | accreditation.verified / accreditation.rejected | in_app, email | M | Accreditation verified / rejected |
   | accreditation.expiring | in_app, email | | Accreditation expires in 14 days |
   | payout_account.changed | in_app, email | M | Payout account changed |

   Rows with `/` define one entry per event type with the matching title. A test asserts the catalogue has exactly these event types (keep the expected list in the test). Recipients are decided by the emitting module, not the catalogue.
2. **Models** (app `crowdraise.notifications`):
   - `Notification(BaseModel)`: `user` FK, `type` CharField(100), `title` CharField(200), `body` TextField (≤1,000), `payload` JSONField, `path` CharField(300) blank (frontend route, e.g. `/contracts/<id>`), `read_at` DateTimeField null, `dedupe_key` CharField(200). Unique `(user, dedupe_key)`. Only in-app notifications create rows.
   - `NotificationDelivery(BaseModel)`: `user` FK, `type`, `channel` (`email`|`push`), `dedupe_key`, `status` (`pending`,`sent`,`failed`,`skipped`), `provider_ref` blank, `attempts`, `last_error` blank. Unique `(user, channel, dedupe_key)`.
   - `NotificationPreference(BaseModel)`: `user` FK, `event_type`, `in_app` bool, `email` bool, `push` bool. Unique `(user, event_type)`. Absent row → catalogue defaults (all listed channels on).
3. **API** `crowdraise/notifications/services.py`, exported as `from crowdraise.notifications import notify`:
   `notify(user_id: UUID, event_type: str, *, body: str, payload: dict | None = None, path: str = "", dedupe_key: str) -> None`
   - Unknown event type → `ValueError`. `body` is a plain-text sentence written by the caller (no HTML, ≤1,000 chars; it may name the recipient's own data but never another person's email or ID numbers). `payload` passes `assert_no_pii`.
   - Must run inside a transaction; writes an outbox event `notification.requested` via `events.emit` with dedupe key `notif:{user_id}:{dedupe_key}`; a handler fans out:
     - Effective channels = catalogue channels ∩ (mandatory ? all : user preferences). Users with status `deactivated` get nothing; `suspended` users still get mandatory ones.
     - `in_app` → create `Notification` (ignore duplicate) and `rt.publish(f"user:{user_id}", "notification.created", {"id","type","title","body","path","created_at"})`.
     - `email` / `push` → create `NotificationDelivery(pending)` (ignore duplicate) and schedule `send_delivery(delivery_id)`.
   - `send_delivery`: email → `providers.get("email").send(to=user.email, subject=title, text=body + footer, html=render)`; push → targets from `notifications.register_push_targets(fn)` (fn(user_id) → list of device tokens; default returns `[]` until MOB-F01) and `providers.get("push").send(tokens, title, body, data={"path": path, "type": type})`; no targets → `skipped`. Provider errors → 3 attempts (60 s, 300 s, 900 s) then `failed` and ERROR log. Never retried after `sent`.
4. **Email**: provider `email` registered with interface `EmailProvider.send(to, subject, text, html) -> str (provider message id)`; real `ResendEmail` (HTTP API, `RESEND_API_KEY`, sender `EMAIL_FROM` default `CrowdRaise <no-reply@crowdraise.app>`); fake `FakeEmail` records messages and, when `EMAIL_FAKE_SMTP=true`, also sends via SMTP to `SMTP_HOST:SMTP_PORT` (Mailpit) for local viewing. Template `templates/notifications/email.html` + `.txt`: product name CrowdRaise, title, body, a button linking to `FRONTEND_BASE_URL + path` when `path` is set, and the footer "You can change which emails you receive in Settings → Notifications." (omitted for mandatory events, which instead say "This message is about your account security or money and cannot be turned off.").
5. **Push**: provider `push` with interface `PushProvider.send(tokens, title, body, data) -> list[str]`; real `FcmPush` (FCM HTTP v1, service account JSON in `FCM_SERVICE_ACCOUNT_JSON`, project `FCM_PROJECT_ID`); fake `FakePush`.
6. **Endpoints** (authenticated user; allowed for non-active users too — mark these views gate-exempt with an attribute `gate_exempt = True` that AUTH-F04 will honour):
   - `GET /api/v1/notifications?unread=true|false` → cursor page of `{"id","type","title","body","path","read_at","created_at"}`.
   - `GET /api/v1/notifications/unread-count` → `{"count": n}`.
   - `POST /api/v1/notifications/{id}/read` → 200 notification (idempotent); other user's id → 404.
   - `POST /api/v1/notifications/read-all` → `{"updated": n}`.
   - `GET /api/v1/notifications/preferences` → `{"preferences": [{"event_type","title","channels": ["in_app",...],"mandatory", "in_app","email","push"}]}` for every catalogue type (defaults filled).
   - `PUT /api/v1/notifications/preferences` body `{"preferences": [{"event_type","in_app","email","push"}]}` → 200 same shape as GET. Unknown event type → `400 validation_error`. Turning off any channel of a mandatory event → `400 preference_locked` with `details.event_types`. Values for channels the event does not use are ignored.
7. Env vars: `RESEND_API_KEY`, `EMAIL_FROM`, `EMAIL_FAKE_SMTP`, `FCM_PROJECT_ID`, `FCM_SERVICE_ACCOUNT_JSON`, `FRONTEND_BASE_URL`, `PROVIDER_EMAIL`, `PROVIDER_PUSH`.

### Business and validation rules
- Mandatory channels cannot be disabled; `PUT preferences` returns `400 preference_locked` for them.
- Delivered at most once per (user, channel, dedupe_key) (module rule 4).
- Email templates are plain HTML + text with product name CrowdRaise.
- Push resolves targets via `notifications.register_push_targets(fn)` (returns `[]` until MOB-F01).

### Non-functional
- `notify` adds one outbox row to the caller's transaction; all delivery is asynchronous.
- In-app notification visible (API and WS push) within 2 s of commit locally.

### Out of scope
- Notification screens (frontend engineer, PLAT-F18). Device registration (MOB-F01). Admin broadcast. Emitting the business events (later modules call `notify`).

## 4. Design
- **Catalogue in code** with a test that pins the list keeps spec §11 and the code in sync. Rejected: DB-managed catalogue (needs admin UI, drifts).
- **Outbox-driven fan-out** (PLAT-F07) makes notifications roll back with the business change.
- **Caller-written body, catalogue title**: modules know the context sentence; titles stay consistent.
- Example:
```python
notify(investor.id, "payment.succeeded", body="Your payment of USD 101,000.00 for contract C-1042 was received.", path=f"/contracts/{contract.id}", dedupe_key=f"payment:{payment.id}")
```

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant S as Module service
  participant N as notify()
  participant O as Outbox (PLAT-F07)
  participant H as fan-out handler
  participant RT as rt.publish
  participant D as send_delivery task
  participant P as email/push provider
  S->>N: notify(user, type, body, dedupe_key)
  N->>O: emit notification.requested (same transaction)
  O->>H: after commit
  H->>H: channels = catalogue ∩ preferences (mandatory → all)
  H->>RT: in_app row + notification.created on user:{id}
  H->>D: deliveries (email, push)
  D->>P: send (max 3 attempts)
```

```mermaid
stateDiagram-v2
  [*] --> pending
  pending --> sent
  pending --> skipped: no push targets
  pending --> failed: 3 provider failures
```

```mermaid
erDiagram
  USER ||--o{ NOTIFICATION : receives
  USER ||--o{ NOTIFICATION_DELIVERY : "is sent"
  USER ||--o{ NOTIFICATION_PREFERENCE : sets
  NOTIFICATION {
    uuid id PK
    string type
    string title
    text body
    string path
    datetime read_at
    string dedupe_key
  }
  NOTIFICATION_DELIVERY {
    uuid id PK
    string channel
    string status
    string dedupe_key
  }
  NOTIFICATION_PREFERENCE {
    string event_type
    bool in_app
    bool email
    bool push
  }
```

## 6. Implementation Steps
1. Create app `crowdraise.notifications`; models and migrations.
2. Write `catalog.py` and its pinning test.
3. Register providers `email` (Resend real, FakeEmail with optional SMTP) and `push` (FCM real, FakePush); push-target registry.
4. Implement `notify`, the `notification.requested` handler, `send_delivery` with retries.
5. Implement email templates.
6. Implement the six endpoints with gate-exempt marking and OpenAPI docs.
7. Update `.env.example`.
8. Write tests; run `make test-core`, `make lint`.

## 7. Test Plan (the Implementer must write and run these)

| ID | Scenario | Input | Expected result | Type |
|---|---|---|---|---|
| T01 | Catalogue pinned | Compare `CATALOG` keys with the expected list | Exact match; mandatory flags and channels as in the table | unit |
| T02 | In-app delivery | `notify(u, "artifact.ready", ...)`; `drain()` | Notification row; `rt.publish` called on `user:<u>` with `notification.created` | integration |
| T03 | Email delivery | `notify(u, "poc.expiring", ...)` | FakeEmail has one message with subject "Your PoC expires in 7 days", CrowdRaise branding, link to `FRONTEND_BASE_URL + path` | integration |
| T04 | Push with no targets | `deal.created` | Push delivery `skipped` | edge |
| T05 | Push with targets | Register targets fn returning `["tok1"]` | FakePush called with tok1, title, data.path | integration |
| T06 | Preference opt-out | User disables email for `poc.expiring` | No email; in-app still created | unit |
| T07 | Mandatory ignores opt-out | Preference row with email false for `payment.succeeded` (inserted directly) | Email still sent | security |
| T08 | preference_locked | `PUT` turning off push for `contract.signed` | 400 `preference_locked`, `details.event_types=["contract.signed"]` | negative |
| T09 | Dedupe | `notify` twice with same dedupe_key | One row, one email | integration |
| T10 | Rollback | `notify` in a transaction that rolls back | Nothing delivered | integration |
| T11 | Unknown type | `notify(u, "nope.x", ...)` | `ValueError` | negative |
| T12 | PII in payload | payload `{"email":"a@b.com"}` | `ValueError` | security |
| T13 | Deactivated user | User status deactivated | Nothing delivered | edge |
| T14 | Suspended user | Suspended; mandatory and non-mandatory events | Only mandatory delivered | edge |
| T15 | Provider failure | FakeEmail raising `ProviderError` 3× | Delivery `failed` after 3 attempts | negative |
| T16 | List and unread count | 3 notifications, 1 read | List paginated; `unread-count` = 2; `?unread=true` returns 2 | unit |
| T17 | Mark read ownership | Other user's id | 404 | security |
| T18 | Read all | `POST read-all` | `{"updated": n}`; count becomes 0 | unit |
| T19 | Preferences GET defaults | New user | Every catalogue type with defaults and `mandatory` flags | unit |
| T20 | Mailpit (optional) | `EMAIL_FAKE_SMTP=true`, Compose up | Message visible via Mailpit API | integration |
| T21 | Regression | Earlier PLAT tests | All pass | integration |

## 8. Definition of Done
- [ ] All tests in Section 7 written and passing
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/plat-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report

**Files created/modified**
- Core `crowdraise/notifications/` (new app, label `notifications`): `__init__.py` (lazy `notify`, `register_push_targets`), `apps.py`, `catalog.py` (the §11 table: 82 event types, channels, mandatory flag), `models.py` (`Notification`, `NotificationDelivery`, `NotificationPreference`) + `migrations/0001_initial.py`, `services.py` (`notify`, `effective_channels`, `fan_out`, `deliver`, retries), `handlers.py` (outbox subscriber for `notification.requested`), `tasks.py` (Celery `notifications.send_delivery`), `providers_email.py` (`FakeEmail`, `ResendEmail`), `providers_push.py` (`FakePush`, `FcmPush`), `serializers.py`, `views.py`, `urls.py`, `templates/notifications/email.{txt,html}`, `tests/test_notifications.py` (39 tests).
- `config/settings.py` (app, `FRONTEND_BASE_URL`, `RESEND_API_KEY`, `EMAIL_FROM`, `EMAIL_FAKE_SMTP`, `FCM_*`), `config/urls.py`, `infra/.env.example`, `infra/docker-compose.yml` (core env), provider-mode expectations in `platform/tests/test_core_api.py` and `test_providers.py` (now also `email`, `push`), `pyproject.toml`/`uv.lock` unchanged by this feature.

**Public interface as built**
- `notifications.notify(user_id, event_type, *, body, payload=None, path="", dedupe_key)`: call inside a transaction; emits `notification.requested` through the outbox, so a rollback sends nothing. Raises `ValueError` for an unknown type, a body outside 1-1000 characters, a dedupe key over 150 characters, a path over 300, or personal data in `payload`/`body`.
- `notifications.register_push_targets(fn(user_id) -> list[str])`: device-token source (AUTH registers it later). With none registered, push deliveries are `skipped`.
- Providers `email` (`send(to, subject, text, html) -> ref`) and `push` (`send(tokens, title, body, data) -> refs`), fake by default.
- `GET /api/v1/notifications?unread=`, `GET .../unread-count`, `POST .../{id}/read`, `POST .../read-all`, `GET|PUT .../preferences`. All are gate-exempt and need login. `PUT` is all-or-nothing; turning off a used channel of a mandatory event returns 400 `preference_locked` with the event types.
- Real-time: a new in-app row publishes `notification.created` on `user:<id>`.

**Tests (real results)**
- `make test`: Core 335 passed (39 new), AI 64 passed (18 live deselected), realtime 29 passed. `make lint` clean (ruff, format, mypy strict, env-example check). `make security`: no findings.
- Latency to visible (T18): in-process, fake providers, one machine: well under the 2 s limit; it does not include a real broker hop or a real mail provider.

**Deviations and notes**
- Retries: 3 attempts in total with waits of 60 s and 300 s between them. The spec lists a third wait of 900 s; with 3 attempts it is never used, so it is not in `RETRY_COUNTDOWNS`.
- `NotificationDelivery` carries `title`, `body` and `path` copies so the delivery task needs nothing else.
- Mandatory events are never stored as preference rows; `GET preferences` reports them as on for every channel they use.
- The dedupe key is per user, not per event type: reusing one key for two event types drops the second. Callers should build keys from the thing that happened.
- `ResendEmail` and `FcmPush` are written to the vendors' documented HTTP APIs but were not run against the live services (no keys here); they are covered only through the fakes and breaker behaviour.

**Known limitations**
- Push needs a registered token source (AUTH) before anything is sent.
- No digest or quiet-hours logic; every notification is sent as it arrives.
- Email bounces and unsubscribes from the provider are not read back.
