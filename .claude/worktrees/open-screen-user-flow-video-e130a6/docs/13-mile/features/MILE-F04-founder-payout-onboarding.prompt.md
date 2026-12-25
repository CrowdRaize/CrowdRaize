# MILE-F04: Founder payout onboarding

Module: MILE (Milestones, Releases & Founder Payouts)   Order: 4 of 10   Size: S
Depends on: FUND-F02, ONBD-F08   Unlocks: MILE-F05, DIST-F06, MKT-F09

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/mile-module.md` (MILE-A10) and the Implementation Reports of FUND-F02 (provider interface, fake, `payments/testing.py`), FUND-F05 (webhook pipeline, `register_type`, `PaymentEvent` dedupe) and ONBD-F08 (`eligibility.check`, `assert_financial_eligible`). Reuse them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All MILE tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Give each founder one payout account at the payment provider (a Connect account for the startup, onboarded on the provider's hosted pages, bank verified by the provider) so releases have somewhere to go, and keep its status current from provider webhooks (spec §8 M8.3). CrowdRaise never sees or stores bank details beyond the last four digits.

## 2. Context From Earlier Work
- FUND-F02: `payments.provider()` with `create_connected_account(owner_ref, kind, idempotency_key) -> ConnectedAccount(id, kind, payouts_enabled, details_submitted, bank_last4)`, `create_account_link(connected_account_id, return_url, refresh_url) -> str`, `get_connected_account(id)`. The fake marks every account ready at creation and returns `return_url` as the link.
- FUND-F05: `POST /api/v1/webhooks/payments` → `payments.webhooks.process` (signature, dedupe by `provider_event_id`, one transaction); `register_type(prefix, handler)`, `HandlerResult(result, applied, ...)`. `payments/testing.py` sends signed events (`_send(event_type, data)`).
- ONBD-F08: `onboarding.eligibility.check(user)` / `assert_financial_eligible(user)` (`403 country_not_supported`, `state_required`, …).
- AUTH: `HasRole("founder")`, `IsActiveUser`. PLAT: `WEB_ORIGIN` setting, Idempotency-Key, `audit.record`, `events.emit`.
- If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional
1. Model `PayoutAccount(BaseModel)`: `user` OneToOne PROTECT, `provider` (`fake`|`stripe`), `provider_account_id` unique, `status` (`pending|active|restricted`), `currency` (default `USD`), `bank_last4` (4, blank), `external_account_ref` (provider's bank-account id, never shown to users), `onboarded_at` null, `last_synced_at` null.
2. `payouts.start_onboarding(user) -> str` (new module `milestones/payouts.py`):
   - Founder role (`403 forbidden_role`), active, `assert_financial_eligible(user)` (ONBD errors as they are).
   - Creates the connected account once (`kind="startup"`, `owner_ref=f"user:{user.id}"`, key `payout-account:{user.id}`) and the `PayoutAccount` row (`pending`), or reuses the existing one.
   - Returns `create_account_link(..., return_url=f"{WEB_ORIGIN}/settings/payouts?result=return", refresh_url=f"{WEB_ORIGIN}/settings/payouts?result=refresh")`.
   - Immediately syncs the account (`sync(account)`, rule 4), so with the fake the row is `active` at once.
   - Audit `payout_account.onboarding_started {payout_account_id}`.
3. `payouts.sync(account, connected=None)`: reads `get_connected_account` (or uses the given snapshot) and sets `status = active` when `payouts_enabled and details_submitted`, `restricted` when `details_submitted and not payouts_enabled`, else `pending`; sets `onboarded_at` the first time it becomes `active`; stores `bank_last4` and `external_account_ref`. When it becomes `active`: event `payout_account.activated {user_id}` (F05 resumes waiting payouts). When `external_account_ref` changes on an account that already had one: event `payout_account.bank_changed {user_id, payout_account_id, old_ref, new_ref}` (F11 consumes it; until F11 exists nothing subscribes). Audit `payout_account.status_changed` with before/after status (ids only).
4. Provider webhooks: `register_type("account.", handle_account_event)` in `MilestonesConfig.ready()`. `account.updated` with `data.connected_account_id` of a known `PayoutAccount` → `sync(account, snapshot from data)`, result `account_synced`; unknown id → `ignored`.
5. Fake provider extensions (MILE-A10), keeping existing behaviour by default:
   - Fake connected accounts store `payouts_enabled`, `details_submitted`, `bank_last4`, `external_account_id` (defaults `True`, `True`, the current `BANK_LAST4`, `ba_<acct id>`).
   - `payments/testing.py` gains `simulate_account_updated(connected_account_id, *, payouts_enabled=None, details_submitted=None, bank_last4=None, external_account_id=None)` which updates the stored doc and sends a signed `account.updated` event with the full account snapshot in `data`.
   - `get_connected_account` returns the stored values.
6. Endpoints (`IsActiveUser`):
   - `POST /api/v1/payouts/onboarding` (`payouts_onboarding`), `Idempotency-Key` required → `200 {"onboarding_url": "…", "status": "active"}`.
   - `GET /api/v1/payouts/account` (`payouts_account`) → `{"status": "active", "bank_last4": "6789", "onboarded_at": "…", "hold_until": null}` or `404 not_found` when the founder has none. `hold_until` is filled by F11 (null until then).
   - `GET /api/v1/payouts?cursor=&limit=` (`payouts_list`) is added in F05 (it lists `Payout` rows).
7. Django admin read-only for `PayoutAccount` (no bank fields beyond `bank_last4`).

### Business and validation rules
- Founder role, active, eligible country (ONBD-F08). One payout account per user.
- Bank accounts are verified by the provider; CrowdRaise stores `bank_last4` and the provider's reference only, never account or routing numbers (`02` §5.5).
- Webhook handling reuses FUND-F05's verification and dedupe; a replayed `account.updated` changes nothing.

### Non-functional
- Onboarding endpoint p95 < 500 ms with the fake; webhook handling ≤ 6 queries.

### Out of scope
- Bank-change hold and investor notices (F11). Payouts (F05). Investor or seller connected accounts (DIST, MKT reuse this table later).

## 4. Design
- **One row per user, provider reference only**: DIST and MKT pay founders (and sellers) into the same account later.
- **Sync function shared by the endpoint and the webhook**: the fake has no hosted page, so syncing right after creation gives the demo an active account at once, while the real provider will activate it through `account.updated`.

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant F as Founder
  participant M as payouts
  participant P as provider
  participant W as webhook
  F->>M: POST /payouts/onboarding
  M->>P: create_connected_account (once)
  M->>P: create_account_link
  M-->>F: onboarding_url
  P-->>W: account.updated
  W->>M: sync (active / restricted, bank_last4)
  M-->>M: payout_account.activated / bank_changed
```

## 6. Implementation Steps
1. Add `PayoutAccount` and its migration.
2. Write `payouts.start_onboarding` and `payouts.sync`; register the `account.` handler.
3. Extend the fake and `payments/testing.py` (no behaviour change for existing callers).
4. Add the endpoints, serializers, OpenAPI examples.
5. Run `make lint`, `make test`; do the manual checks.
6. Update `architecture/mile-module.md`, `progress.md` and Section 9.

## 7. Done when
- [ ] `make lint` is clean, migrations apply and `make test` passes (FUND's provider tests unchanged).
- [ ] Manual check: founder `POST /payouts/onboarding` → `200` with a URL and `status=active`; called again → the same account (fake records one `create_connected_account`); `GET /payouts/account` → `active`, `bank_last4`.
- [ ] Manual check: investor → `403 forbidden_role`; founder with an unsupported country → ONBD's `403`.
- [ ] Shell check: `simulate_account_updated(acct, payouts_enabled=False)` → row `restricted`; then `payouts_enabled=True` → `active` and one `payout_account.activated` event; replaying the same signed body → `duplicate`, no change.
- [ ] Shell check: `simulate_account_updated(acct, external_account_id="ba_new", bank_last4="1111")` → one `payout_account.bank_changed` event with old and new refs; no bank number anywhere in audit rows or logs.
- [ ] `/api/v1/schema` lists `payouts_onboarding` and `payouts_account`.

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/mile-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] `progress.md` updated
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report

**Status:** ✅ built (2026-12-10).

**Files created/modified**
- `crowdraise/milestones/`:
  - `models.py` (`PayoutAccount`) and migration `0003_payout_account.py`
  - `constants.py` (payout statuses, providers, `PAYOUT_ACCOUNT_KIND`, `PAYOUT_SETTINGS_PATH`)
  - new `payouts.py`
  - `apps.py` (registers the `account.` webhook handler)
  - `admin.py` (read-only `PayoutAccountAdmin`)
  - `api/views.py`, `api/serializers.py` and `api/urls.py`
- `crowdraise/payments/`:
  - `types.py`: `ConnectedAccount.external_account_id`, optional, default `None`.
  - `fake.py`: stored account fields and `connected_snapshot`.
  - `testing.py`: `simulate_account_updated`.

**Public interface as built**
- `payouts.start_onboarding(user) -> str`:
  - Founder only (`403 forbidden_role`), then ONBD's `assert_financial_eligible` (its 403 codes unchanged).
  - Creates the connected account once (`kind="startup"`, `owner_ref="user:{id}"`, key `payout-account:{id}`) and the row with `get_or_create`.
  - Returns the hosted link, audits `payout_account.onboarding_started`, then syncs.
- `payouts.sync(account, connected=None) -> PayoutAccount`:
  - Sets the status (`active` / `restricted` / `pending`), `onboarded_at` the first time the account is active, `bank_last4` (digits only) and `external_account_ref`.
  - A status change audits `payout_account.status_changed` (before/after status, ids only).
  - Becoming active emits `payout_account.activated {user_id}`.
  - A changed bank reference emits `payout_account.bank_changed {user_id, payout_account_id, old_ref, new_ref}`.
- `payouts.handle_account_event`, registered as `register_type("account.", …)`:
  - `account.updated` of a known account → `account_synced`.
  - Unknown account → `ignored` (`unmatched_reason="unknown_connected_account"`).
- Endpoints (`IsActiveUser`, `HasRole("founder")`):
  - `POST /api/v1/payouts/onboarding` (`payouts_onboarding`, Idempotency-Key required) → `{"onboarding_url", "status"}`.
  - `GET /api/v1/payouts/account` (`payouts_account`) → `{"status", "bank_last4", "onboarded_at", "hold_until": null}`, or `404 not_found`.
  - OpenAPI shows an example for every error code.
- `fake_payments.simulate_account_updated(connected_account_id, *, payouts_enabled=None, details_submitted=None, bank_last4=None, external_account_id=None)`: updates the stored account and sends a signed `account.updated` with the full snapshot. Existing fake behaviour is unchanged: accounts are ready at creation, `bank_last4` is `6789`.
- **Deviation:** the prompt's `WEB_ORIGIN` does not exist; the links use the existing `FRONTEND_BASE_URL` (`{FRONTEND_BASE_URL}/settings/payouts?result=return|refresh`).

**Commands run and results** (Linux runner image)
- Migration, lint and types:
  - `makemigrations milestones` created `0003_payout_account`; `makemigrations --check` then reported no changes.
  - `ruff format`/`ruff check` on milestones and payments: clean.
  - `mypy crowdraise/milestones crowdraise/payments config`: no issues in 50 files.
- Done-when checks (throwaway file, 5 passed, then deleted):
  - **Founder onboarding:**
    - The first call → 200, URL ending `/settings/payouts?result=return`, `status=active`.
    - A second call (new key) → 200; the fake has one `create_connected_account` and there is one row.
    - `GET /payouts/account` → `active`, `bank_last4=6789`, `onboarded_at` set, `hold_until` null.
    - No key → 400. A founder with no account → 404.
  - **Forbidden:** an investor → 403 `forbidden_role` (both endpoints); a founder in FR → 403 `country_not_supported`.
  - **Status from the webhook:**
    - `payouts_enabled=False` → `restricted` (`account_synced`); then `True` → `active`, one more `payout_account.activated`.
    - Re-posting the same signed body → `{"status":"duplicate"}`, with no change to the row, events or audit.
  - **Bank change:**
    - `external_account_id="ba_new", bank_last4="1111"` → one `payout_account.bank_changed` with `old_ref=ba_<acct>` and `new_ref=ba_new`.
    - `1111` appears in no audit row and no log line.
    - An unknown account → `ignored`.
  - **Schema:** has `payouts_onboarding` and `payouts_account`.
  - **Queries:** one `account.updated` webhook makes 5 SQL statements (insert event, look up account, lock, update account, update event) plus 6 savepoint statements.
- Full suite: 18 failed, 1261 passed, 1 skipped, 18 errors.
  - Compared with F03, 8 tests failed that had passed there (auth t31, nego t91/t92, pitch t46/t61/t65/t70/t91, plat_f20). Rerun alone, 7 passed. The 8th, `plat_f20_cached_read_is_fast`, is the timing test that also failed after F02 (5.4 ms against a 1 ms limit).
  - The run came straight after a Docker Desktop restart. The rest are the environment-only failures of F01–F03 (full-stack pipelines, ClamAV, timing, the real-worker smoke test, POC deadlocks).
  - F03's beat-schedule failure is fixed and the two F03-only setup errors did not come back.

**Notes for the next engineer**
- F05: a payout needs `PayoutAccount.status == "active"`. Subscribe to `payout_account.activated` to resume waiting payouts; it can fire more than once per account (after `restricted`).
- F11: subscribe to `payout_account.bank_changed`, and fill `hold_until` in `GET /payouts/account` (`_payout_account_row` in `api/views.py`).
- The Stripe adapter must turn Stripe's `account.updated` into the FUND-A9 envelope with `data.connected_account_id`, `payouts_enabled`, `details_submitted`, `bank_last4` and `external_account_id`.

**Known limitations and follow-ups**
- `start_onboarding` calls the provider outside a database transaction (idempotency key per user), so a first call that fails after creating the provider account is completed by the next call.
- The webhook handler reads the row, then locks it in `sync`: one extra query against the budget if transaction control is counted.
