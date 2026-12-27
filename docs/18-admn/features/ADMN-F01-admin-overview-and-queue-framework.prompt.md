# ADMN-F01: Admin overview and queue framework

Module: ADMN (Admin Panel & Dispute Resolution)   Order: 1 of 15   Size: M
Depends on: AUTH-F11, PLAT-F21, ONBD-F07   Unlocks: ADMN-F02, ADMN-F03, ADMN-F14, ADMN-F15

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/admn-module.md` (ADMN-A1 to A4) and the Implementation Reports of AUTH-F10 and F11 (admin areas, 2FA), PLAT-F21 (AI budget), PLAT-F20 (settings) and ONBD-F07. Reuse them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All ADMN tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Give every Admin one start page: which queues have work, how old the oldest case is, how the platform is doing, and whether enough independent Admins are available (FR14.1.15, USE-7, USE-8).

## 2. Context From Earlier Work
Exists as built:
- `ADMIN_BASE_PERMISSIONS = (IsActiveUser, IsAdmin, RequiresMfa)`, `HasAdminPermission(area)`, `IsSuperAdmin`, `effective_permissions`, areas `kyc, moderation, accounts, disputes, contracts, payouts, marketplace, poc, monitoring, audit`.
- `onboarding.kyc.open_queue_count()`; `ai_budget.status()`; `platform.settings.get(key)`; `ledger.balance/balances`.
- MKT-F02 `services.counts()` (from its prompt), MILE escalated milestones, FUND `held.unmatched(...)`.

Not built yet: no `crowdraise.adminpanel` app.

If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional
1. Create the app `crowdraise.adminpanel` (label `adminpanel`) and register it.
2. `admin_queues.register(name, area, count_fn, oldest_deadline_fn, path)`, called from each app's `ready()`. Registering the same name twice replaces it.
3. Register now: `kyc` (area `kyc`), `escalated_milestones` (`contracts`), `listings` (`marketplace`). Later features add their own.
4. `GET /admin/overview` returns `{queues, metrics, ai_budget, staffing}` as in `module.md`.
5. Metrics: active users by role, open deals, contracts by state, held balance and platform fees per currency (from the ledger).
6. AI budget: level, spent, budget, percentage, flagged-document rate over 30 days and last regression score. A value with no source yet is `null` with `source: "not_available"`.
7. Staffing: `{unconnected_admins, required: 3, warning}`. Until F03 provides the connection check, count active Admins and set `basis: "active_only"`.

### Business and validation rules
- Only queues of the Admin's own areas are returned; a Super Admin sees all.
- Metrics about money need `payouts` or `monitoring`; the AI budget needs `monitoring`; staffing is Super Admin only. A missing right leaves the block out; it does not cause a 403.
- A failing count function returns `count: null, error: true` for that queue, and the rest still loads.

### Non-functional
- p95 under 500 ms; cache the metrics block for 60 seconds; at most two queries per queue.

### Out of scope
- Any decision. The web page (F16).

## 4. Design
- **Registry instead of a fixed list.** Each module owns its queue, and the overview never imports other apps.

## 5. Architecture Diagrams
```mermaid
flowchart LR
  K[kyc] --> R[admin_queues registry]
  M[milestones] --> R
  X[later features] --> R
  R --> O[GET /admin/overview]
  L[ledger, settings, AI budget] --> O
  O --> A[Admin, own areas only]
```

## 6. Implementation Steps
1. Create the app and registry; register the first three queues.
2. Write the metrics, budget and staffing readers, then the view.
3. Run the checks; update the architecture file, `progress.md` and Section 9.

## 7. Done when
- [ ] `make lint` is clean. The full suite is green with fakes forced (your `infra/.env` may select real providers): `PROVIDER_EMAIL=fake PROVIDER_PUSH=fake PROVIDER_LLM=fake PROVIDER_OAUTH_GOOGLE=fake PROVIDER_OAUTH_LINKEDIN=fake make test`.
- [ ] `python manage.py makemigrations --check` reports no changes.
- [ ] Manual check: an Admin with only `kyc` sees one queue and no money block; a Super Admin sees everything.
- [ ] An Admin without a verified second factor gets 403; a founder gets 403.
- [ ] Shell: a queue whose function raises shows `error: true` beside the others.
- [ ] Fees and held balance equal `ledger` sums.
- [ ] `/api/v1/schema` lists `admin_overview`.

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
