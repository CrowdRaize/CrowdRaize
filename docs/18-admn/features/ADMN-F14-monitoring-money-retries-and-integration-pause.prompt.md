# ADMN-F14: Monitoring, money retries and integration pause

Module: ADMN (Admin Panel & Dispute Resolution)   Order: 14 of 15   Size: M
Depends on: ADMN-F01, PLAT-F09   Unlocks: ADMN-F19

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/admn-module.md` (ADMN-A42 to A46) and the Implementation Reports of PLAT-F09 (provider guard), PLAT-F11 (jobs), PLAT-F07 (outbox), FUND-F07 (`retries`), LEGAL's `signing.py` and DASH-F04. Reuse them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All ADMN tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Show Admins what is broken, let them retry safely, and let them pause an outside service during an outage without losing work (FR14.1.15, UC-A11, REL-7, module rule 11).

## 2. Context From Earlier Work
Exists as built:
- `platform/providers/__init__.py`: `get(name) -> GuardedProvider`, `_breakers`, `modes()`; `guard.py`: `ProviderUnavailable(name, retry_after)`. There is **no** pause support.
- Core provider names: `payments, llm, email, push, embeddings, mcp_jira, mcp_notion, malware_scan, identity_check, accreditation, poc_containers, oauth_*`. `web_search` exists only in the AI service. E-signature uses `legal.signing.configured(...)`, which **bypasses** `providers.get`.
- `Job` with `failed`, `jobs.retry(job)`; `OutboxEvent` and `HandlerRun` with `failed`; `PaymentEvent`; `retries.confirm(request, *, actor, reason)`, `MoneyRetryRequest` (in `funding`).
- Notification types `integration.paused`, `integration.resumed`, `job.failed`.

If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional
1. `GET /admin/monitoring` (area `monitoring`): counts and the newest 20 of failed jobs, failed event handlers, webhook problems, open money retries, failed deliveries, plus integrations `{name, mode, breaker, paused, paused_by, since}` and the last reconciliation run.
2. Lists with paging: `/admin/monitoring/jobs`, `/events`, `/webhooks`, `/money-retries`.
3. `POST /admin/monitoring/jobs/{id}/retry {reason}` → `jobs.retry`; `POST /admin/monitoring/events/{id}/retry {reason}` reruns one failed handler.
4. `POST /admin/monitoring/money-retries/{id}/confirm {reason, amount_minor}` with `Idempotency-Key`: the typed amount must match (409 `amount_mismatch`), then `coi.guard`, then `retries.confirm`. Also `/cancel {reason}` through `cancel_open`, for Super Admins, where the owning module agrees that nothing is owed.
5. Each request in the list shows a readable label per `ref_type` (`treasury_move`, `release_transfer`, `payout`, `distribution_allocation`, `distribution_refund`, `seller_payout`, `marketplace_refund`, `dispute`), its amount and a link.
6. Model `IntegrationPause`; `POST /admin/monitoring/integrations/{name}/pause|resume {reason}` for `payments, esign, mcp_jira, mcp_notion, email, push, llm, web_search`.
7. Pause support in the provider registry:
   - `IntegrationPaused(ProviderUnavailable)`, a subclass, so existing handling still works.
   - `providers.is_paused(name) -> bool`, read from the database through a 5-second cache, checked in `GuardedProvider` on **every call**, not only in `get`.
   - `esign`: route `legal.signing.configured` through the same check.
   - `llm` covers Core's AI client, and `embeddings`.
   - `web_search`: Core sends the paused names in a signed request header to the AI service; the AI service answers without search and says so in the metadata.
8. **Paused work waits** (ADMN-A44). Money tasks in FUND, MILE, DIST and MKT, notification deliveries and drafting jobs check `is_paused` before an attempt. When paused they stop without counting an attempt, stay `pending`, and run again on `integration.resumed` or the next sweep.
9. Queue `money_retries` and `failed_jobs`.

### Business and validation rules
- A money retry is confirmed once per request; a failure opens a new request (existing behaviour).
- `retries.confirm` while `payments` is paused → 409 `integration_paused`.
- Pausing `payments` doesn't stop incoming webhooks: money that arrives is still recorded.
- Pausing `email` never drops security emails: they wait like the others and are sent on resume. In-app notifications continue.
- Only one active pause per integration: 409 `already_paused`; resume without a pause → 409 `not_paused`.
- `integration.paused/resumed` go to all Admins with `monitoring`.
- Users see "temporarily unavailable" (503 `integration_paused` with `integration`), never the reason.
- Error texts are shown without payloads or secrets.

### Non-functional
- A pause takes effect in every process within 10 seconds. The check costs no database query per call.

### Out of scope
- Automatic pausing, status pages.

## 4. Design
- **Subclass of `ProviderUnavailable`.** Existing call sites already handle it. Only the money and delivery tasks need to know the difference, because there a failure counts.
- **Check per call.** Instances are cached, so checking only in `get` would miss long-running workers.

## 5. Architecture Diagrams
```mermaid
flowchart TD
  A[Admin pauses payments] --> P[(IntegrationPause)]
  P --> G[GuardedProvider check, 5 s cache]
  G -->|user request| U[503 integration_paused]
  G -->|money task| W[stays pending, no attempt counted]
  R[resume] --> E[integration.resumed] --> S[sweeps run again]
  F[second failure] --> M[(MoneyRetryRequest)] --> C[Admin confirms, amount typed] --> X[one attempt]
```

## 6. Implementation Steps
1. Write the pause model and registry support; run the PLAT suite.
2. Connect e-sign and the AI service header.
3. Add the pause check to each money and delivery task, one module at a time, running its suite each time.
4. Write the monitoring reads, retries and labels; register the queues.
5. Run the checks and update the documents, including each touched module's architecture file.

## 7. Done when
- [ ] `make lint` is clean. The full suite is green with fakes forced (your `infra/.env` may select real providers): `PROVIDER_EMAIL=fake PROVIDER_PUSH=fake PROVIDER_LLM=fake PROVIDER_OAUTH_GOOGLE=fake PROVIDER_OAUTH_LINKEDIN=fake make test`.
- [ ] `python manage.py makemigrations --check` reports no changes.
- [ ] Manual check: pause `payments`; a funding link → 503 `integration_paused`; a pending release stays `pending` with the same attempt count; resume → it goes out.
- [ ] Shell: a webhook that arrives during the pause is recorded.
- [ ] Pausing `esign` blocks sending a contract; pausing `web_search` gives an advisory answer without web sources.
- [ ] Confirming a retry with the wrong amount → 409; with the right one → one attempt; again → 409 `retry_not_open`.
- [ ] A failed job is retried and leaves the list.
- [ ] `/api/v1/schema` lists the `admin_monitoring_*` operations.

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/admn-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] `progress.md` updated
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report (left blank; the Implementer fills this in)
- Files created/modified (with one-line purpose each)
- Public interface as actually built (signatures/routes), including any deviations from Section 4 and why
- Commands run and real results (`make lint`, `make test` summary line, manual checks)
- Notes for the next engineer: how to call and extend this feature, pitfalls
- Known limitations and follow-ups
