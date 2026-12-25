# Docker, pitch, WebSocket and review fixes — 15 December 2026

## Changes

- Core and Celery images now include the complete runtime schemas directory. The old image omitted pitch and deal-review schemas, causing pitch requests to fail and reviews to remain pending.
- Compose allows the internal `core` hostname, so the realtime gateway can authorize subscribers. It also forwards the existing opt-in fake pitch completion setting to Core.
- Unexpected advisory review errors finish as `llm_unavailable`, retain deterministic blocking findings, and log the exception type without private exception text. Polling expires abandoned pending reviews after 120 seconds. Conditional updates prevent expiry and late workers from overwriting each other's terminal results.
- `make up-app` builds images, waits for infrastructure, initializes object storage, migrates the database and seeds PoC templates before starting application services.
- `make smoke-core-docker` and a CI workflow exercise a disposable backend installation with generated credentials and fake providers. The smoke does not read `infra/.env`, and removes only its own project and volumes.

## Verification

The initial review regression tests reproduced four failures before the fixes. All six review-recovery tests pass with the fixes, including missing schemas, unexpected errors, stale polling and competing worker/expiry results.

The final `make smoke-core-docker` run passed:

1. Fresh database migrations and healthy container startup through the actual Make target.
2. Validation of all nine packaged pitch schemas, review schema and document templates.
3. Creation of a startup and completion of all nine pitch steps through HTTP in explicitly enabled fake demo mode.
4. An investor's HTTP message delivered to the founder's WebSocket through Core, Redis and the gateway; an unrelated founder rejected with 4403.
5. Agreement on required deal terms, an actual Celery review reaching a terminal state within 30 seconds, and both parties confirming the deal.

The negotiation startup is a separately seeded published fixture; this test does not validate real pitch publication, live AI quality, email delivery, payments or signing providers.

Additional checks:

- AI offline tests: **111 passed, 31 deselected**.
- Realtime tests: **44 passed**.
- Review recovery plus onboarding MFA rerun: **7 passed**.
- Changed Python files: Ruff passed. Review implementation/tests: mypy passed.
- Compose environment documentation: all 82 referenced variables documented. `git diff --check` passed.

## Existing local stack

Rebuilt Core and realtime, applied available migrations, and restarted Core, worker, beat and realtime without removing application volumes or editing credentials/provider configuration. All four services reported healthy. Runtime asset validation passed inside the running Core container, and `http://core:8000/health/live` returned 200 from the gateway container. A normal demo-account login and authenticated WebSocket received a probe published by Core through Redis. No paid model invocation was needed for these probes.

## Full Core regression result

The full run returned **1,473 passed, 6 failed**. The checkout contains concurrent legal integration changes; five failures concern those changes:

- `test_plat_f07_t15_beat_schedule`: new `legal.reconcile_envelopes` task absent from the expected schedule.
- `test_plat_f12_t17d_policy_table`: three new legal document policies absent from the expected table.
- `test_auth_t22_the_public_routes_are_exactly_the_expected_ones`: new legal e-sign webhook absent from expected public routes.
- `test_cntr_p09_openapi_contract`: new legal draft/signing endpoints change the expected contracts API surface.
- `test_two_approvals_and_verified_completion_gate_funding`: legal test fixture violates unique `Document.s3_key` constraint.

The sixth failure, `test_onbd_t55_two_admins_at_once`, returned `mfa_token_invalid` during the full run and passed when rerun. Its intermittent behavior remains uninvestigated. These failures were not suppressed or rewritten as part of the four requested fixes; the full suite is not green.

## Repeating the check on another machine

With Docker Compose v2, Make and uv installed, run `make smoke-core-docker` from the repository root. It generates its own temporary configuration and exercises a fresh backend without service keys. For the normal stack, configure `infra/.env` from the example and run `make up-app`. This verification covers the backend services above; frontend installation and live external integrations still require their own validation.
