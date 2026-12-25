# Legal integration and intermittent MFA — 15 December 2026

## Findings and changes

The current checkout reproduced four legal failures: the exact expected Celery schedule, file policies, public routes and contracts OpenAPI surface omitted the newly integrated legal module. Updated those explicit expectations to include the legal reconciliation task (every 900 seconds), the three legal document types, the provider-authenticated e-sign webhook, and the nine additional contract operations. Exact comparisons and anonymous-access checks remain in place.

The previously failing legal signing fixture already had a nonempty, kind-specific `s3_key` in the current checkout. Its complete flow passed: both parties must approve, unsigned webhooks are rejected, duplicate completion events are idempotent, and funding waits for the signed document's verified completion. No additional fixture correction was needed in this change.

The intermittent `mfa_token_invalid` was reproducible as a cache-cleanup race. Tests and the running app shared Redis database 3. Django's `RedisCache.clear()` uses `FLUSHDB`, even with `KEY_PREFIX`, so one test process could erase another login's five-minute MFA challenge between password and code submission.

Core pytest processes now use a unique Redis namespace and a test-only backend whose `clear()` deletes only that namespace, across all cache versions. Tests still use real Redis. Production authentication, challenge lifetime, single-use consumption and lockout rules are unchanged. Separate PostgreSQL databases are still required for concurrent test runs.

## Verification

- Before fixes: four legal failures reproduced; legal signing and the onboarding concurrency test passed in the current checkout.
- New cache regression failed against the original Redis clear behavior on a disposable Redis instance: the other login's challenge became `None` immediately after cleanup.
- Focused legal, webhook, authorization, MFA, onboarding, throttling and cache-isolation tests: **102 passed**.
- A second MFA/onboarding run overlapped the full suite using a separate PostgreSQL database and the same Redis server. **50 passed, 1 failed**: `test_auth_t51_step_two_with_the_worst_case_recovery_code_stays_under_500_ms` exceeded its performance threshold under concurrent load (p95 695 ms versus 500 ms). No MFA-challenge timeout occurred in that run. The timing threshold was not relaxed.
- Ruff and formatting checks passed for changed Python files; `git diff --check` passed.
- Focused mypy with imported modules silenced passed for all four new/changed cache helper, fixture and regression files. An earlier ordinary mypy invocation also reported five existing errors involving the `Owner` type alias in `crowdraise/ledger/services.py`; those imported-module errors are outside this change.

Final verification:

- Full Core suite: **1,480 passed, zero failures, zero skipped**, in 450.38 seconds. Includes all previously failing legal checks, MFA checks, the onboarding concurrency test and the new cleanup regression. [JUnit results](legal-mfa-core-2026-12-15.xml).
- Standalone recovery-code performance test: **1 passed** in 5.90 seconds; its unchanged p95 < 500 ms assertion passed. [JUnit result](legal-mfa-timing-2026-12-15.xml).

The earlier concurrent performance failure shows that the latency gate is sensitive to competing local load; passing the serial gate does not establish latency under production load. The reproduced cache-deletion race is fixed without extending MFA timeouts or bypassing authentication. These changes affect test isolation and legal test expectations, so no application rebuild or credential changes are required.
