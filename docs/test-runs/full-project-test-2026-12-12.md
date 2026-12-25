# Full-project test run, 2026-12-12

**Verdict:** 11 modules PASS (PLAT, AUTH, ONBD*, PITCH*, MATCH*, NEGO, CNTR, FUND+ledger, MILE, DASH, plus the four services below), 1 PARTIAL (POC: public renderer missing), 0 FAIL, 8 NOT BUILT (ADVS, MENT, LEGAL, DIST, ASST, MKT, ADMN, MOB). The end-to-end money flow passed except the e-signature step, which is BLOCKED because LEGAL is not built (shortcut used).

`*` ONBD, PITCH and MATCH were covered by the automated suites only (no live smoke walk this run); the live walks covered AUTH, POC, NEGO, CNTR, FUND, MILE and DASH.

Environment: `PROVIDER_MODE=fake` confirmed (count 1), no `PROVIDER_*=real` lines (count 0). Commit under test: `f543cc7` plus the working-tree fixes listed below.

## Table 1: result by module

| Module | Status | Automated | Smoke | Evidence | Notes |
|---|---|---|---|---|---|
| PLAT | PASS | in core 1469/0/0 | health, config, schema 200 | `make test-core` | Not walked in detail: idempotency replay, 429 on public route (auth burst gave 429). |
| AUTH | PASS | in core | register, verify via Mailpit, login, refresh, me, sessions, password change/reset, logout, throttle (all as designed) | live API walk | Admin MFA login and refresh-reuse detection covered by unit tests only. |
| ONBD | PASS (tests only) | in core | not walked | `make test-core` | |
| PITCH | PASS (tests only) | in core | HandyLoop pitch exists from earlier walk | `make test-core` | |
| POC | PARTIAL | in core, poc-runtime 14/0/0, poc-spec 1/0/0 | generate, versions, visual and chat edit, undo, publish, unpublish, runtime spec and sandbox | live API walk | **Gap:** public page `GET /{poc_id}` on the runtime returns 503 "PoC web app not built" (POC-F07, frontend renderer). |
| MATCH | PASS (tests only) | in core | not walked | `make test-core` | |
| NEGO | PASS | in core | messages, terms propose/agree, summary, confirm, deal agreed (lump_sum and phased) | live API walk | WebSocket push not walked (gateway was stopped); covered by realtime suite 44/0/0. |
| CNTR | PASS | in core | contract created on agreement, history, transitions to COMPLETED/TERMINATED | live walk + shell | Illegal transition / dispute freeze covered by tests only. |
| FUND + ledger + payments | PASS | in core | instructions, fake payment via dev simulate, phased and lump sum, refund, bad-signature webhook 400 | live walk | Same-event replay processed once: covered by tests only. |
| MILE | PASS | in core | payout onboarding (fake), submit, role guards 403, approve, release, payout `sent`, completion, statement | live walk | Reject/escalate, reminders, token reuse: tests only. |
| DASH | PASS | in core | founder and investor dashboards reflect the deal (earlier walk) | live API | Jira/Notion MCP live sync not run. |
| ADVS, MENT, LEGAL, DIST, ASST, MKT, ADMN, MOB | NOT BUILT | | | | LEGAL absence is the blocker for signing. |
| Web | PASS | vitest 187/0/0 | UI sign-in and demo studio checked | tsc, eslint src, vite build clean | `eslint .` reports errors only in built `dist/`. The working tree has uncommitted landing-page changes in `apps/web` that are not mine; the suite results above were from `f543cc7`. |
| AI service | PASS | 85/0/0 (18 deselected) | | `make test-ai` | |
| Realtime | PASS | 44/0/0 | | `make test-rt` | |
| PoC runtime | PASS | 14/0/0 | spec, sandbox | | |

## Table 2: cross-cutting

| Check | Result |
|---|---|
| `make test-core` (after changes) | 1469 passed, 344s |
| `make lint` | clean (ruff, mypy, env-example, schema sync) |
| `make qa-poc` | PASS, 12 of 12 |
| `make qa-docs` | **FAIL, environmental:** 11 of 12 sample startups lack stored documents ("missing_stored: feasibility, deck, proposal, summary"); the fix named by the tool is `make qa-live` (costs money, not run). Only `greenbrick` passes. |
| `make security` | Initially FAIL: Django 5.2.19 had 7 fixable CVEs, and bandit flagged 3 medium findings. Fixed (below); now passes for all four services. |
| OpenAPI | Before: 55 errors, 20 unique (baseline reproduced). After: **0 errors**, 17 warnings (see Needs a decision). `GET /api/v1/schema` returns 200. Paths present for auth, config, onboarding, startups, pocs, deals, contracts, milestones, dashboards. Not found as separate prefixes in my grep: matches, funding (funding paths live under `/contracts/{id}/...`). |
| `ledger_check` | baseline: no entries, ok. After lump-sum flow: 2 entries, 7 postings, sum 0, ok. After phased + refund: 4 entries, 14 postings, sum 0, ok. |
| Ledger triggers | UPDATE and DELETE rejected ("ledger rows are append-only") on `journalentry`, `ledgeraccount` and `posting` (rolled back). |

### End-to-end flow (HandyLoop lump_sum; VerifyFlow AI phased)

| Step | Result |
|---|---|
| 1-2 Seed, pitch, discover, start deal | PASS (earlier walk) |
| 3-4 Terms agreed, summary confirmed, deal agreed | PASS for both lump_sum and phased (2 funding phases, 2 milestones) |
| 5 Contract created, e-signature | **BLOCKED (LEGAL not built).** No dev path exists past DRAFT. Shortcut: called `contracts.services.transition` as a system actor with `send_for_signature` (payload `both_approved`, `numeric_verification_passed`) then `envelope_completed`. This skipped real signing. |
| 6 Funding | PASS. Lump sum: fake payment succeeded, contract AWAITING_FUNDING to COOLING_OFF, held balance 5,000,000. Phased: phase 1 paid, contract PARTIALLY_FUNDED. |
| 7 Cooling-off | PASS after moving `cooling_off_ends_at` into the past in the database (the service guard uses the real clock; `fire_elapsed(now=...)` only selects candidates) then ACTIVE. |
| 8 Milestone | PASS: submit, approve, release, payout `sent`, held balance 0, ledger balanced. |
| 9 Completion | PASS after moving `term_end_date` into the past in the database: contract COMPLETED, statement available. |
| 10 `ledger_check` after each money step | PASS, zero discrepancies. |
| Negative branch | PASS: `funding_defaulted` during PARTIALLY_FUNDED gave TERMINATED, refund succeeded (3,030,000 including 30,000 fee), phase 2 cancelled, held payment closed, ledger balanced. |

## 1. Failures found and fixed

| What | Where | Proof |
|---|---|---|
| Django 5.2.19 had 7 CVEs (fixed in 5.2.20) | `apps/core/uv.lock` (patch bump; pyproject pin `5.2.*` unchanged) | `make security` core: "No known vulnerabilities found"; `make test-core` 1469 passed |
| Bandit flagged 3 false positives (container bind address, `/tmp` path check) | `apps/core/crowdraise/poc/apps.py:38`, `poc/upgrades.py:197,618` (added `# nosec`) | `make security`: no medium findings |
| OpenAPI: 21 errors (views without serializers, one decorator on a class) | `startups/views.py` (13 views, `responses=OpenApiTypes.OBJECT`), `poc/api/views.py` (4 views, `request=None`), `deals/api/internal.py` (2 views), `disputes/api/views.py:153` (decorator moved from class to `get`) | `spectacular --validate`: 0 errors; operation `contracts_disputes_list` identical before and after; test-core and lint green |

All schema changes are annotations only; no runtime behaviour or response shape changed. `OBJECT` marks free-form responses honestly but gives the frontend no typed shape for those 15 endpoints.

## 2. Failures found and not fixed

- `make qa-docs` fails (environmental): needs stored documents generated by `make qa-live`. Not run (costs money).

## 3. Missing tests

Not assessed: I did not map the module test READMEs (AUTH-T, MILE-T01..T73, MATCH-T01..T68 and so on) to pytest names this run. The earlier gap list (ONBD/PITCH pipeline checks, NEGO/DASH/LEGAL test READMEs, CNTR T01..T120 inventory) still stands.

## 4. README or progress mismatches

- The README is modified and uncommitted in the working tree (not by me); not reviewed line by line.
- My own earlier claim that PoC had no web screens was wrong: `PocStudioPage` exists.
- The earlier note that `GET /contracts/{id}/funding` returned 404 was a wrong path; the funding routes are `held-payment`, `phases`, `fees`, `refunds` and `phases/{seq}/funding-instructions`.

## 5. Needs a decision

- A contract with no `term_end_date` can never complete: CNTR treats `None` as "term not ended". The deals I created had no term end date. Should the deal require one, or should completion ignore it?
- Remaining 17 OpenAPI warnings: two components named `Message` (deals vs auth) collide; `deal_agent_output_action` operationId collision (use/dismiss); 10 enum-name collisions and duplicate names (fix with `ENUM_NAME_OVERRIDES`); `ServiceJWTAuthentication` has no schema extension; `AuditExportView` has no response type. Fixing the `Message` collision renames a schema component, which may affect generated frontend types.
- The 15 free-form `OBJECT` responses should get real serializers if the frontend wants typed clients.
- `PoC` `public_url` uses the production domain `https://poc.crowdraise.app`; locally it is unreachable.

## 6. Not run

- `make qa-live`, `make test-ai-live`, any real provider.
- Web suite after the final changes (no web files changed by me; the working tree has someone else's uncommitted web edits).
- Live walks of ONBD, PITCH, MATCH, WebSocket delivery (gateway stopped), reminders and overdue flags, token reuse, reject/escalate, Jira/Notion sync, admin MFA, same-webhook replay.
- Worker `deals.benchmark_failed` (ProviderError) warnings were seen under the fake provider and not investigated.

## Working-tree changes from this run

`apps/core/uv.lock`, `poc/apps.py`, `poc/upgrades.py`, `poc/api/views.py`, `startups/views.py`, `deals/api/internal.py`, `disputes/api/views.py`. Nothing committed or pushed. Other uncommitted changes (README, `apps/web/*`, `.agents/`, `Design.md`, `GEMINI.md`, `celerybeat-schedule.db`) are not mine.

Stopped: the Django server, Celery worker and beat that I started. The gateway, Vite and poc-runtime I started earlier had already exited. Docker infrastructure is still running.
