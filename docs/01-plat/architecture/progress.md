# PLAT progress

The Implementer updates this table after every feature (🟡 while working, ✅ only when fully green). Rows marked FE are built by the frontend engineer and are not tracked here.

| Order | Feature ID | Name | Status | Tests passed |
|---|---|---|---|---|
| 1 | PLAT-F01 | Monorepo scaffold and dev stack | ✅ | 7/7 plan tests (3 pytest) |
| 2 | PLAT-F02 | Core API skeleton, config, health, errors, logging | ✅ | 28 F02 tests (16 plan + 12 extra); Core 29, suite 31 |
| 3 | PLAT-F03 | CI pipeline and Docker images | ✅ | 9/9 plan tests; CI green; suite 33 (Core 29, AI 2, RT 2) |
| 4 | PLAT-F04 | Base models, User fields, pagination, money, concurrency | ✅ | 34 F04 tests (15 plan IDs + extras); Core 63, suite 67 |
| 5 | PLAT-F05 | Idempotency-Key handling | ✅ | 24 F05 tests (15 plan IDs + extras); Core 87, suite 91 |
| 6 | PLAT-F06 | Hash-chained audit log | ✅ | 37 F06 tests (20 plan IDs + extras); Core 124, suite 128 |
| 7 | PLAT-F07 | Outbox, domain events and Celery | ✅ | 26 F07 tests (17 plan IDs + extras); Core 150, suite 154 |
| 8 | PLAT-F08 | Background job framework | ✅ | 18 F08 tests (T01-T15 + extras); Core 168, suite 172 |
| 9 | PLAT-F09 | Provider registry and circuit breakers | ✅ | 21 F09 tests; Core 189, suite 193 |
| 10 | PLAT-F10 | Rate limiting and AI quotas | ✅ | 20 F10 tests; Core 209, suite 213 |
| 11 | PLAT-F11 | Encryption helper and encrypted fields | ✅ | 18 F11 tests; Core 227, suite 231 |
| 12 | PLAT-F12 | File storage and malware scanning | ✅ | 30 F12 tests; Core 279, AI 64, suite 345 (resumed after F13/F14) |
| 13 | PLAT-F13 | AI service skeleton and service-to-service auth | ✅ | 35 AI + 12 Core F13 tests; Core 239, AI 37, suite 278 (done before F12 at the user's request) |
| 14 | PLAT-F14 | LLM gateway and structured outputs | ✅ | 27 AI + 10 Core F14 tests; Core 249, AI 64 (+18 live, not run), suite 315; live LI-11 not run (no API key) |
| 15 | PLAT-F15 | Real-time gateway skeleton | ✅ | 29 gateway + 17 Core F15 tests; Core 296, AI 64, RT 29, suite 389; p95 0.7 ms (local) |
| 16 | PLAT-F16 | Notification framework | ✅ | 39 F16 tests; Core 335, AI 64, RT 29, suite 428; 82 event types, email + push providers (fake by default) |
| — | PLAT-F17 | Web app shell and design system | FE | — |
| — | PLAT-F18 | Notifications web UI | FE | — |
| 17 | PLAT-F19 | Seed data framework | ✅ | 21 F19 tests; Core 356, AI 64, RT 29, suite 449; `seed` and `createadmin` commands |
| 18 | PLAT-F20 | Platform settings and operating switches | ✅ | 46 F20 tests; Core 402, AI 64, RT 29, suite 495; 19 keys, launch gate, audited `set`/`set_many` |
| 19 | PLAT-F21 | AI budget metering and degradation | ✅ | 42 F21 tests; Core 444, AI 64, RT 29, suite 537; levels 70/85/95/100 %, `AiPaused`, model downgrade |
| — | PLAT-DELTA-01 | Frontend contract additions | ✅ | D1 to D5 built, D6 waits for AUTH-F07; 22 new tests; see the report in the delta file |
| — | Module | `plat.module.prompt.md` pipeline tests | ✅ | 22 pipeline tests (P01 to P20, P07 on real ClamAV and MinIO); suite Core 491, AI 64, RT 29; one defect fixed (invalid AI output) |
