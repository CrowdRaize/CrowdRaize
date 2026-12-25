# FUND-F02: Payment provider interface and fake

Module: FUND (Ledger, Held Payments & Contract Funding)   Order: 2 of 9   Size: M
Depends on: PLAT-F09   Unlocks: FUND-F04, MILE-F04

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/fund-module.md` (FUND-A1, A3, A9, A10) and the Implementation Reports of PLAT-F09 (provider registry, `GuardedProvider`), PLAT-F02 (`DomainError`) and PLAT-F07 (events). Reuse `providers.register/get`, `ProviderError` and the money helpers. Do not duplicate them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All FUND tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Put every payment-processor call behind one interface so the rest of CrowdRaise never imports Stripe, and give development, tests and the FYP demo a complete fake that behaves like Stripe Connect plus a Stripe Treasury financial account per contract: it can hold money per contract, create ACH payment requests, succeed, fail or be returned later, move funds, refund, transfer to connected accounts, run manual payouts and send signed webhooks (spec §4 Payments, SI-3, A-03, AD-4, A-28). The real Stripe adapter is an empty slot; it must be possible to add it later without changing any caller.

## 2. Context From Earlier Work
- PLAT-F09: `providers.register(name, *, interface, real, fake, timeout_s)`, `providers.get(name)` (returns `GuardedProvider`), `ProviderError`, `ProviderNotConfigured`. `PROVIDER_PAYMENTS` / `PROVIDER_MODE` choose `fake` or `real`. PLAT-F09's registry file may already contain `providers.register("payments", interface=PaymentProvider, real=None, fake=FakePaymentProvider)` as a placeholder; this feature supplies the real classes.
- PLAT-F02/F04: `DomainError`, `BaseModel`, money helpers. PLAT-F07: `events.emit`.
- If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional
1. New Django app `crowdraise.payments` (FUND-A1; add to `INSTALLED_APPS`) with `interface.py`, `types.py`, `fake.py`, `testing.py`, `api/` (dev endpoint only), `services.py` exporting `provider()`.
2. `types.py`: frozen dataclasses, all money in integer minor units with `currency`:
   - `HeldPaymentRef(financial_account_id: str, transfer_group: str)`
   - `PaymentRequest(id: str, url: str, status: str, amount_minor: int, currency: str, method: str, expires_at: datetime, metadata: dict)`; `status` ∈ `requires_payment_method, processing, succeeded, failed, returned, expired`
   - `MoveResult(id: str, status: str)` (`succeeded|failed`), `TransferResult(id, status, destination: str)`, `PayoutResult(id, status)` (`pending|paid|failed`), `RefundResult(id, status, amount_minor)` (`succeeded|failed`)
   - `ConnectedAccount(id: str, kind: str, payouts_enabled: bool, details_submitted: bool, bank_last4: str | None)`
   - `ProviderEvent(id: str, type: str, created: datetime, data: dict)`
3. `interface.py` `PaymentProvider` (abstract base class; every method that changes state takes `idempotency_key: str` as a **required keyword argument** and must return the same result for a repeated key):
   - `create_held_payment(*, contract_id: str, currency: str, idempotency_key: str) -> HeldPaymentRef`
   - `estimate_processing_cost(*, amount_minor: int, currency: str, method: str) -> int`
   - `create_payment_request(*, amount_minor: int, currency: str, method: str, metadata: dict, success_url: str, cancel_url: str, idempotency_key: str) -> PaymentRequest` (`method` must be `"ach_debit"` for investments; the fake and the interface also accept `"card"` only when `metadata["kind"] != "funding"`, for MKT purchases; funding with another method raises `DomainError("method_not_allowed", "Investments can only be paid by ACH bank debit.", status=422)`)
   - `get_payment_request(payment_request_id: str) -> PaymentRequest`
   - `move_to_financial_account(*, financial_account_id: str, amount_minor: int, currency: str, transfer_group: str, source_ref: str, idempotency_key: str) -> MoveResult`
   - `move_from_financial_account(*, financial_account_id, amount_minor, currency, transfer_group, destination: str = "platform", idempotency_key) -> MoveResult` (used to reverse a move after an ACH return)
   - `transfer_to_connected_account(*, from_financial_account_id: str, connected_account_id: str, amount_minor: int, currency: str, transfer_group: str, idempotency_key: str) -> TransferResult`
   - `create_payout(*, connected_account_id: str, amount_minor: int, currency: str, idempotency_key: str) -> PayoutResult` (manual payout; timing is controlled by CrowdRaise)
   - `refund(*, payment_request_id: str, amount_minor: int, currency: str, source_financial_account_id: str | None, transfer_group: str, reason: str, idempotency_key: str) -> RefundResult` (`source_financial_account_id=None` funds the refund from the platform balance; amount ≤ the unrefunded charge, else `DomainError("refund_exceeds_charge", ..., 422)`)
   - `financial_account_balance(financial_account_id: str) -> int` (used by DIST-F07 reconciliation)
   - `create_connected_account(*, owner_ref: str, kind: str, idempotency_key: str) -> ConnectedAccount` (`kind` ∈ `startup, investor, seller`), `create_account_link(*, connected_account_id: str, return_url: str, refresh_url: str) -> str`, `get_connected_account(connected_account_id: str) -> ConnectedAccount`
   - `verify_webhook(*, payload: bytes, headers: Mapping[str, str]) -> ProviderEvent` raising `InvalidSignature` or `StaleEvent` (both `DomainError` subclasses, `400 invalid_signature`, `400 stale_webhook`; the same code names as ONBD-F13)
   - Document every method's contract in docstrings (what the Stripe adapter must do), so the adapter can be added later without changing callers.
4. `services.py`: `provider() -> PaymentProvider` = `providers.get("payments")`; registration in `payments/apps.py` `ready()`: `providers.register("payments", interface=PaymentProvider, real=None, fake=FakePaymentProvider, timeout_s=15)`. Mode `real` raises `ProviderNotConfigured` until the Stripe adapter exists.
5. `FakePaymentProvider` in `fake.py` behaves like the interface above with deterministic ids (`fa_<n>`, `pr_<n>`, `mv_<n>`, `tr_<n>`, `po_<n>`, `re_<n>`, `acct_<n>`, `evt_<n>`, `chg_<n>`, counters per run) and a state store `FakeState`: Redis hash namespace `fakepay:` in dev, an in-memory dict in tests (switched by `FAKE_PAYMENTS_STORE=memory|redis`, default `memory` under pytest). It stores: financial accounts and their balances, payment requests and status, charges, refunds, transfers, payouts, connected accounts, every call (for assertions: `fake.calls` list of `(method, kwargs)`), and every idempotency key with its result.
   - `create_held_payment` → `financial_account_id="fa_<n>"`, `transfer_group=f"contract_{contract_id}"`.
   - `estimate_processing_cost`: ACH `min(round_half_up(amount × ACH_FEE_PCT), ACH_FEE_CAP_MINOR)` with `FAKE_ACH_FEE_PCT=0.80` and `FAKE_ACH_FEE_CAP_MINOR=500` (Stripe's published ACH Direct Debit price; confirm before launch); card `2.9% + 30`; other methods `ValueError`.
   - `create_payment_request` → status `requires_payment_method`, `url = f"{API_ORIGIN}/dev/fake-pay/{id}"` is **not** a page (the frontend never renders it); the dev simulate endpoint below is the contract; `expires_at = now + PAYMENT_REQUEST_TTL_HOURS` (env, default 24); `success_url` and `cancel_url` are stored and echoed; `metadata` is stored verbatim (must contain string values only; reject non-strings with `ValueError`).
   - `move_to_financial_account` credits the account balance, `refund` debits the financial account when given (insufficient balance → `RefundResult(status="failed")` with `failure_code="insufficient_funds"`), `transfer_to_connected_account` debits the account, `create_payout` finishes `pending` then `paid` after `simulate_payout_paid`.
   - Failure injection: `fake_payments.fail_next(method, *, times=1, error="provider_error")` makes the next N calls of that method raise `ProviderError` (used for the retry rules in F07 and F09).
6. Simulation helpers in `crowdraise/payments/testing.py` (importable in tests **and** in dev): `fake_payments.simulate_processing(payment_request_id)`, `simulate_success(payment_request_id)`, `simulate_failure(payment_request_id, failure_code="insufficient_funds")`, `simulate_ach_return(payment_request_id, return_code="R01")`, `simulate_payout_paid(payout_id)`, `signed_webhook(event: dict) -> tuple[bytes, dict]` (body and headers), `fail_next(...)`, `reset()`.
   - Each `simulate_*` updates the fake state **and delivers a webhook** to `/api/v1/webhooks/payments`: in tests through Django's test `Client` (synchronously, so `drain()` sees the result); in dev through `httpx` to `API_ORIGIN`, as a Celery task `payments.deliver_fake_webhook`. Delivery can be switched off with `FAKE_PAYMENTS_DELIVER=false` so a test can post the same signed body itself (duplicates, replays).
   - Webhook envelope (FUND-A9): `{"id": "evt_<n>", "type": "payment_request.processing|succeeded|failed|returned", "created": <unix seconds>, "data": {"payment_request_id", "charge_id", "amount_minor", "currency", "method", "metadata": {...}, "failure_code": null, "return_code": null, "fee_minor": <processing cost actually charged>}}`. Other event types for later modules: `refund.succeeded|failed`, `transfer.succeeded|failed`, `payout.paid|failed`, `account.updated` (data shape as each module needs; the fake only emits those it has helpers for).
   - Signature header `CR-Signature: t=<unix>,v1=<hex>` where `hex = HMAC-SHA256(PAYMENT_WEBHOOK_SECRET, f"{t}.{body}")`. `verify_webhook` rejects: missing/garbled header → `invalid_signature`; wrong digest (use `hmac.compare_digest`) → `invalid_signature`; `|now − t| > 300 s` → `stale_webhook`. `PAYMENT_WEBHOOK_SECRET` is an environment value (required when `PROVIDER_PAYMENTS=real`, defaults to a dev constant for fake mode), documented in `infra/.env.example`.
7. Dev endpoint `POST /api/v1/dev/fake-payments/{payment_request_id}/simulate` (OQ-FE-22): body `{"outcome": "processing"|"success"|"failure"|"ach_return"}`; returns `200 {"payment_request_id", "status"}`. Exists **only** when the payments provider mode is `fake` **and** `settings.DEBUG or settings.ENV != "production"`; otherwise the URL is not registered (`404`). Permissions: authenticated and either an admin or the investor named in the request's `metadata["investor_id"]`; anyone else gets `404 not_found`. Throttle `GlobalUserThrottle`. OpenAPI marks it `x-internal: dev only`. Unknown request id → `404 not_found`.
8. Security: the fake never reads or stores real card or bank numbers; `bank_last4` is the constant `"6789"`. Logging: the `provider.call` structured log from `GuardedProvider` is enough; add no payloads. Webhook secret and signature headers are never logged.

### Business and validation rules
- ACH only for investments (module rule 14); cards only for marketplace purchases (D-37).
- Every state-changing call is idempotent by key; a repeated key with different arguments raises `DomainError("idempotency_conflict", ..., 409)` in the fake (the real adapter maps Stripe's idempotency error the same way).
- Amounts are positive integers in minor units; zero or negative → `ValueError`. Currency must be `"USD"` for now (`DomainError("currency_not_supported", ..., 422)` otherwise, A-05).
- A `succeeded` payment request can never later become `failed`; it can become `returned` (an ACH return after success). A `failed` or `expired` request cannot succeed.

### Non-functional
- Every fake call < 5 ms in memory mode. The module imports no HTTP client at import time in production code paths (only the Stripe adapter will).

### Out of scope
- The real Stripe adapter; the webhook endpoint and processing (F05); held payments in the database (F03); payouts logic (MILE-F04).

## 4. Design
- **Interface shaped around Stripe's real model** (Connect separate charges and transfers, Treasury financial accounts, manual payouts): the fake mirrors those concepts, so later adapter work is mapping, not redesign. Rejected: a generic "pay(amount)" interface (would hide the financial-account and transfer-group concepts that spec M8 requires).
- **Fake delivers real signed webhooks**: the same verification code path runs in tests, dev and the FYP demo. Rejected: calling the handler directly from the fake (would skip signature, dedupe and replay logic).
- **Simulate endpoint instead of a fake hosted page** (OQ-FE-22 default asked for hosted pages; a dev endpoint is simpler and testable): the frontend renders its own "Simulate" buttons when `/config` says `payment_provider=fake`.

## 5. Architecture Diagrams

```mermaid
flowchart LR
  FUND[funding services] --> P[payments.provider]
  MILE[MILE] --> P
  DIST[DIST] --> P
  MKT[MKT] --> P
  P --> G[GuardedProvider + circuit breaker]
  G --> F[FakePaymentProvider]
  G -.later.-> S[Stripe adapter empty slot]
  F --> ST[(FakeState memory or Redis)]
  F -- signed webhook --> W[POST /webhooks/payments]
```

```mermaid
sequenceDiagram
  participant T as Test or dev UI
  participant H as simulate_success
  participant F as FakeState
  participant W as /webhooks/payments
  T->>H: payment_request_id
  H->>F: status succeeded, charge id
  H->>W: signed envelope (CR-Signature)
  W->>W: verify, dedupe, apply (F05)
```

## 6. Implementation Steps
1. Create the `payments` app, types and the abstract interface with full docstrings.
2. Implement `FakeState` (memory and Redis) and `FakePaymentProvider` with idempotency and failure injection.
3. Implement signing, `verify_webhook` and the simulation helpers with webhook delivery.
4. Register the provider; add the dev simulate endpoint and OpenAPI entry; add env values to `infra/.env.example`.
5. Run `make lint`, `make test`; do the manual checks.
6. Update `architecture/fund-module.md`, `progress.md` and Section 9.

## 7. Done when
- [ ] `make lint` is clean and `make test` passes (no new tests are required for this feature).
- [ ] Shell check (`PROVIDER_MODE=fake`): `payments.provider().create_held_payment(contract_id="c1", currency="USD", idempotency_key="k")` twice returns the same `financial_account_id` and the fake's call log shows one effective creation.
- [ ] Shell check: `create_payment_request(method="card", metadata={"kind": "funding", ...})` raises `422 method_not_allowed`; `method="ach_debit"` works; `estimate_processing_cost(amount_minor=10_000_000, ...)` returns `500` and `estimate_processing_cost(amount_minor=100_000, ...)` returns `800`.
- [ ] Shell check: `simulate_success`, `simulate_failure` and `simulate_ach_return` each produce one signed webhook body; `verify_webhook` accepts it, rejects a body changed by one byte (`invalid_signature`) and a header older than 5 minutes (`stale_webhook`).
- [ ] Shell check: moving 1,000 into a financial account then refunding 400 leaves `financial_account_balance == 600`; refunding 700 more returns `status="failed"`; `fail_next("refund")` makes the next refund raise `ProviderError`.
- [ ] `PROVIDER_PAYMENTS=real` raises `provider_not_configured` (503) on first use.
- [ ] `curl -X POST /api/v1/dev/fake-payments/<id>/simulate` as an unrelated investor returns `404`; with `ENV=production` and fake mode the URL is not registered.
- [ ] `/api/v1/schema` lists the dev endpoint marked internal.

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/fund-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] `progress.md` updated
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report

**Files created/modified**
- `apps/core/crowdraise/payments/__init__.py`: lazy exports `provider`, `PaymentProvider`, `InvalidSignature`, `StaleEvent`.
- `payments/apps.py`: `PaymentsConfig.ready()` registers the `payments` provider (fake only, `timeout_s=15`).
- `payments/types.py`: result dataclasses and the status/method/kind constants.
- `payments/errors.py`: `InvalidSignature` (400 `invalid_signature`), `StaleEvent` (400 `stale_webhook`).
- `payments/interface.py`: `PaymentProvider` ABC with the adapter contract in docstrings.
- `payments/signing.py`: `CR-Signature` signing and verification.
- `payments/state.py`: `FakeState` over an in-memory store or Redis (`fakepay:` keys).
- `payments/fake.py`: `FakePaymentProvider`, plus `processing_cost`, `payment_request_from`, `check_amount`, `check_currency`, `not_found`.
- `payments/testing.py`: `fake_payments` simulation helpers and webhook delivery.
- `payments/tasks.py`: Celery task `payments.deliver_fake_webhook` (dev delivery over `httpx`, imported inside the task).
- `payments/services.py`: `provider()`.
- `payments/api/{serializers,views,urls}.py`: the dev simulate endpoint; `urls.build_urlpatterns()` decides registration.
- `apps/core/config/settings.py`: app registered; `ENV`, `PAYMENT_WEBHOOK_SECRET`, `PAYMENT_REQUEST_TTL_HOURS`, `FAKE_PAYMENTS_STORE`, `FAKE_PAYMENTS_DELIVER`, `FAKE_PAYMENTS_DELIVERY`, `FAKE_ACH_FEE_PCT`, `FAKE_ACH_FEE_CAP_MINOR`, card fee constants. `config/urls.py`: dev URLs included. `infra/.env.example`: the new values documented.
- `crowdraise/platform/tests/test_core_api.py`, `crowdraise/platform/tests/test_providers.py`: provider inventory now includes `"payments": "fake"`.
- `docs/12-fund/architecture/fund-module.md`, `docs/12-fund/architecture/progress.md`.

**Public interface as built**
- `payments.provider() -> PaymentProvider` and every method of Section 3 with the listed signatures.
- `fake_payments.simulate_processing(pr_id)`, `simulate_success(pr_id)`, `simulate_failure(pr_id, failure_code="insufficient_funds")`, `simulate_ach_return(pr_id, return_code="R01")`, `simulate_payout_paid(payout_id)` → `SentWebhook(body, headers, delivered_status)`; `signed_webhook(event, *, timestamp=None) -> (bytes, headers)`; `fail_next(method, *, times=1, error="provider_error")`; `payment_request(pr_id) -> dict`; `reset()`.
- `POST /api/v1/dev/fake-payments/{payment_request_id}/simulate` `{"outcome": "processing"|"success"|"failure"|"ach_return"}` → `200 {"payment_request_id", "status"}`; 404 for unknown ids and for users who are neither admin nor `metadata["investor_id"]`; 409 `invalid_payment_state` for an illegal transition.
- Deviations and their reasons:
  - The spec's `API_ORIGIN` does not exist in settings; the existing `API_BASE_URL` (ONBD-F13) is used. `settings.ENV` did not exist; it is added (default `development`).
  - Result types carry an optional `failure_code` (Section 3 asks for `failure_code="insufficient_funds"` on a failed refund but the listed dataclasses had no such field). `PaymentRequest` also carries `charge_id`, `failure_code`, `return_code`, `success_url`, `cancel_url` (all defaulted).
  - New error codes: `invalid_payment_state` / `invalid_payout_state` (409) for illegal simulations; `payment_not_refundable` (422) when refunding a request that has not succeeded; `invalid_webhook_payload` (400) for a correctly signed body that is not an event envelope; `not_found` (404) for unknown fake objects.
  - `fake.calls` records every call (including idempotent repeats, failure-injected calls and reads); `fake.replays` lists the repeats that changed nothing, so "one effective creation" is visible.
  - The fake has no hosted Connect onboarding: connected accounts are payout-ready at creation and `create_account_link` returns `return_url`.
  - The simulate endpoint is not `@idempotent` (dev-only tool, simulations are naturally guarded by the state rules).
  - Section 7's expected `estimate_processing_cost(amount_minor=100_000) == 800` contradicts the formula in Section 3 (`min(0.8 %, cap 500)` gives 500; 800 would need no cap). The formula (Stripe's real price) is implemented: 10,000,000 → 500, 100,000 → 500, 50,000 → 400, 10,000 → 80.

**Commands run and results**
- `ruff format` and `ruff check crowdraise config`: clean except one pre-existing error in `dashboards/tests/test_push.py:25` (base branch, not touched). `mypy crowdraise/payments config`: `Success: no issues found in 22 source files`. `makemigrations --check`: no changes.
- Section 7 checks (throwaway pytest file, deleted afterwards), `6 passed`:
  - `create_held_payment(contract_id="c1", currency="USD", idempotency_key="k")` twice → same `fa_1`, `transfer_group="contract_c1"`; `calls` shows 2 calls, `replays == [("create_held_payment", "k")]`; the same key with `c2` → 409 `idempotency_conflict`; EUR → 422 `currency_not_supported`.
  - Card + `kind=funding` → 422 `method_not_allowed`; ACH works; card allowed for `kind=purchase`; non-string metadata and amount 0 → `ValueError`. ACH costs as listed above; card 10,000 → 320.
  - `simulate_success`, `simulate_failure`, `simulate_ach_return` each produced one signed body; `verify_webhook` accepted each, rejected a one-byte change and a missing header (`invalid_signature`) and a 301-second-old header (`stale_webhook`). A failed request cannot succeed and a succeeded one cannot fail (409). Delivery reached `/api/v1/webhooks/payments` and got 404, as expected until FUND-F05.
  - Move 1,000 in, refund 400 → balance 600; refund 700 more → `status="failed"`, `failure_code="insufficient_funds"`, balance still 600; refund beyond the charge → 422 `refund_exceeds_charge`; after `fail_next("refund")` the next refund raised `ProviderError` and the retry with the same key succeeded. Transfer, payout (`pending`, then `payout.paid` webhook verified) and a failing `move_from_financial_account` also checked.
  - `PROVIDER_PAYMENTS=real` → 503 `provider_not_configured`.
  - Dev endpoint: unrelated investor → 404, unknown id → 404, the request's investor → 200 `processing`, admin → 200 `succeeded`, then `failure` → 409, bad outcome → 400. `build_urlpatterns()` is empty with `ENV=production` and `DEBUG=False`, and has the route otherwise.
  - `/api/v1/schema` lists `dev_fake_payments_simulate` with `x-internal: dev only`.
  - `provider.call` log lines showed 0.03–0.43 ms per fake call (target < 5 ms).
- Full suite: run in 5 batches (Docker Desktop stalled on single 30-minute runs on this machine): `crowdraise/platform` 3 failed, 317 passed, 10 errors; `crowdraise/onboarding` 141 passed; `auth, accounts, audit, advisory` 2 failed, 306 passed, 2 errors; `startups, matching, jobs, files, notifications` 203 passed, 1 skipped; everything else (`tests/`, contracts, dashboards, events, integrations, ledger, payments, ...) 64 passed. Total 1,049 collected, the same as earlier full runs. New failures were the two provider inventory tests `test_plat_f02_t05_config_shape` and `test_plat_f09_t12_config_reflects_modes`, which pin the registered providers; `"payments": "fake"` was added to both (inventory update, as DASH-F06 and CNTR-F06 did for theirs), and they pass. `test_auth_t14_login_timing...` failed once under load and passed on re-run. Remaining: the known environment-only `test_p07` (ClamAV), `auth_t51` (500 ms argon2) and the 12 AI-service / real-time venv setup errors.

**Notes for the next engineer**
- Call money operations only through `payments.provider()`. Derive idempotency keys from your own row ids (`phase:{id}:request`, `refund:{id}`) so retries are safe.
- Tests: `fake_payments.reset()` clears the in-memory world (counters restart at 1). Set `FAKE_PAYMENTS_DELIVER=False` (override_settings) to post a signed body yourself for duplicate and replay tests.
- Dev: run with `FAKE_PAYMENTS_STORE=redis` and a Celery worker so simulations from the endpoint reach the webhook. Redis updates are not atomic across processes; fine for a demo, never for production.
- `ProviderError` from `fail_next` counts towards the circuit breaker (5 failures open it for 30 s): keep `times` small in tests.
- The future Stripe adapter registers as `real=` in `apps.py`; callers do not change. It must map Stripe's idempotency error to `idempotency_conflict` and its webhook verification errors to `InvalidSignature` / `StaleEvent`.

**Known limitations and follow-ups**
- No real Stripe adapter (out of scope). The webhook endpoint is FUND-F05.
- No refund/transfer/account webhooks are emitted by the fake (no helpers for them yet; later modules add what they need).

