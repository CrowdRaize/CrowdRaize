# Module: Admin Panel & Dispute Resolution (ADMN)

## 0. Instructions to the Implementer
All features of this module are implemented and tested. Do not add features. Your job: run end-to-end pipeline checks across the features, finalise the architecture file, and write the module report.
Before starting, confirm every backend feature in `progress.md` is ✅ **and** the ADMN test README row is ✅ with its gate met (ADMN-T01 … ADMN-T138 passing). One exception is allowed: ADMN-F10 may be 🟡 and T97 blocked if LEGAL-F06 isn't built; say so at the top of your report. ADMN-F16 to F20 are the frontend engineer's and are not checked. If anything else is missing, stop and report.
The module's tests live in `tests/README.md` (A-33). This file adds only the cross-feature pipeline checks in Section 4.

## 1. Module Overview
ADMN gives Admins their queues and the tools to act on them: moderation with one appeal, disputes from response to exactly-once application, holds on contracts and payouts, unmatched payments, PoC and marketplace control, monitoring with safe retries and integration pause, settings, and the audit log. Conflicted Admins are kept out, large money decisions need two people, and private negotiation or legal material never appears.

### Final public interface
- **HTTP, users (`/api/v1`)**: `POST /reports`, `GET /moderation/cases`, `POST /moderation/{id}/appeal`, `GET /disputes`, `POST /disputes/{id}/respond`, `POST /disputes/{id}/evidence`, `GET /payout-holds/mine`, `POST /payout-holds/{id}/documents`.
- **HTTP, Admins (`/api/v1/admin`)**: `overview`, `settings`, `connections`, `approvals…`, `moderation…`, `users/{id}/warn|moderation`, `disputes…` (`workspace`, `ai-summary`, `request-evidence`, `decision-preview`, `decision`, `approve`), `accreditations…`, `payments/unmatched…`, `contracts/holds`, `contracts/{id}/hold|clear|return`, `payout-holds…`, `poc-upgrades…`, `pocs/…/clear-takedown`, `marketplace/disputes|purchases|reviews…`, `monitoring…`, `audit…`.
- **Python**: `admin_queues.register`, `coi.is_connected/guard`, `approvals.register/submit/decide`, `reports.file_system_report`, `disputes.workflow.*`, `sec9.assert_clean`, `providers.is_paused`.
- **Events**: `report.created`, `moderation.decided|appealed|appeal_decided`, `account.warned`, `dispute.response_requested|response_overdue|decision_overdue|decision_pending_approval|resolved|apply_failed`, `integration.paused|resumed`.
- **AI**: task `dispute_summary`. **Command**: `verify_audit_csv`.

### How other modules consume it
MOB-F06 uses the dispute response endpoints. The frontend builds F16 to F20 on `GET /api/v1/schema`. Every provider call in the system goes through the pause check.

## 2. Feature Index

| Order | ID | Feature | Prompt file |
|---|---|---|---|
| 1 | ADMN-F01 | Admin overview and queue framework | [features/ADMN-F01-admin-overview-and-queue-framework.prompt.md](../features/ADMN-F01-admin-overview-and-queue-framework.prompt.md) |
| 2 | ADMN-F02 | Platform settings and admin management API | [features/ADMN-F02-platform-settings-and-admin-management-api.prompt.md](../features/ADMN-F02-platform-settings-and-admin-management-api.prompt.md) |
| 3 | ADMN-F03 | Conflict-of-interest guard and dual approval | [features/ADMN-F03-conflict-of-interest-guard-and-dual-approval.prompt.md](../features/ADMN-F03-conflict-of-interest-guard-and-dual-approval.prompt.md) |
| 4 | ADMN-F04 | Content reports and moderation cases | [features/ADMN-F04-content-reports-and-moderation-cases.prompt.md](../features/ADMN-F04-content-reports-and-moderation-cases.prompt.md) |
| 5 | ADMN-F05 | Moderation decisions, account actions and appeals | [features/ADMN-F05-moderation-decisions-account-actions-and-appeals.prompt.md](../features/ADMN-F05-moderation-decisions-account-actions-and-appeals.prompt.md) |
| 6 | ADMN-F06 | Dispute response, evidence and deadlines | [features/ADMN-F06-dispute-response-evidence-and-deadlines.prompt.md](../features/ADMN-F06-dispute-response-evidence-and-deadlines.prompt.md) |
| 7 | ADMN-F07 | Dispute workspace and AI summary | [features/ADMN-F07-dispute-workspace-and-ai-summary.prompt.md](../features/ADMN-F07-dispute-workspace-and-ai-summary.prompt.md) |
| 8 | ADMN-F08 | Dispute decisions and exactly-once application | [features/ADMN-F08-dispute-decisions-and-exactly-once-application.prompt.md](../features/ADMN-F08-dispute-decisions-and-exactly-once-application.prompt.md) |
| 9 | ADMN-F09 | Accreditation view and unmatched payments | [features/ADMN-F09-accreditation-view-and-unmatched-payments.prompt.md](../features/ADMN-F09-accreditation-view-and-unmatched-payments.prompt.md) |
| 10 | ADMN-F10 | Contract hold review | [features/ADMN-F10-contract-hold-review.prompt.md](../features/ADMN-F10-contract-hold-review.prompt.md) |
| 11 | ADMN-F11 | Payout hold review | [features/ADMN-F11-payout-hold-review.prompt.md](../features/ADMN-F11-payout-hold-review.prompt.md) |
| 12 | ADMN-F12 | PoC upgrade approvals and takedown control | [features/ADMN-F12-poc-upgrade-approvals-and-takedown-control.prompt.md](../features/ADMN-F12-poc-upgrade-approvals-and-takedown-control.prompt.md) |
| 13 | ADMN-F13 | Marketplace control | [features/ADMN-F13-marketplace-control.prompt.md](../features/ADMN-F13-marketplace-control.prompt.md) |
| 14 | ADMN-F14 | Monitoring, money retries and integration pause | [features/ADMN-F14-monitoring-money-retries-and-integration-pause.prompt.md](../features/ADMN-F14-monitoring-money-retries-and-integration-pause.prompt.md) |
| 15 | ADMN-F15 | Audit log viewer, export and verify | [features/ADMN-F15-audit-log-viewer-export-and-verify.prompt.md](../features/ADMN-F15-audit-log-viewer-export-and-verify.prompt.md) |
| — | ADMN-F16 | Web admin home, moderation and accounts (FE) | frontend engineer |
| — | ADMN-F17 | Web dispute queue and workspace (FE) | frontend engineer |
| — | ADMN-F18 | Web holds, unmatched payments, marketplace and PoC queues (FE) | frontend engineer |
| — | ADMN-F19 | Web monitoring, audit log and settings (FE) | frontend engineer |
| — | ADMN-F20 | Web report dialog and dispute screens for users (FE) | frontend engineer |
| — | Tests | ADMN test README | [tests/README.md](../tests/README.md) |

## 3. Final Architecture
Update `architecture/admn-module.md` so every backend node is ✅ and matches the code, then copy its component and ER diagrams here.

```mermaid
sequenceDiagram
  participant P as Party
  participant O as Other party
  participant A as Admin
  participant B as Second Admin
  participant W as dispute workflow
  P->>W: raise with evidence
  W->>O: 3 days to respond
  O->>W: response
  A->>W: workspace, AI summary, decision
  opt above the threshold
    B->>W: approve
  end
  W->>W: money once, then contract
  W-->>P: dispute.resolved
  W-->>O: dispute.resolved
```

## 4. Full-Pipeline Checks
Write as `apps/core/crowdraise/adminpanel/tests/test_admn_pipeline.py` (real Postgres, Redis, `drain()`, fake provider, scripted model, the README fixtures).

| ID | Journey | Expected |
|---|---|---|
| P01 | Full contract → rejected milestone → dispute → response → summary → partial release with second approval → remaining milestone → completion | released + refunded = investment; contract COMPLETED |
| P02 | All six milestone outcomes on six contracts | states and ledgers as in T65 to T70 |
| P03 | Provider outage while a release `refund` and a milestone `full_release` are applied: pause, resume, retry | the first follows A29, the second A48; money once; no attempt lost to the pause |
| P04 | Reported seller: listing suspended, account suspended, payouts held, appeal reversed | everything restored, payout goes out |
| P05 | Flagged distribution: hold, documents, correction by two Admins, payment | exact amounts; difference refunded |
| P06 | A connected Admin tries every step of P01 | 403 at each |
| P07 | Purchase dispute decided by a `marketplace` Admin | refund, access, hold and rating correct |
| P08 | SEC-9 walk over every admin GET after P01 to P07 | clean |
| P09 | Audit after P01 to P07 | every action present; CSV export verifies; chain valid |
| P10 | Reconciliation, OpenAPI and regression | `ok`; schema validates; the whole suite passes |

## 5. Implementation Steps
1. Write the pipeline checks, reusing the README fixtures.
2. Run them. For each failure find the real defect, fix it in the owning feature in the smallest way, and add a regression test beside the README tests (next free `ADMN-T` number).
3. Re-run until the pipeline checks and the full suite are green; `manage.py ledger_check` and `manage.py reconcile` exit 0.
4. Update `architecture/admn-module.md`, `progress.md` (module row ✅) and fill the report below.

## 6. Definition of Done
- [ ] P01–P10 written and passing; full backend suite green apart from listed environment-only failures
- [ ] `architecture/admn-module.md` matches the code; changes to PLAT, CNTR, FUND, MILE, DIST, MKT and LEGAL recorded in their architecture files
- [ ] `progress.md`: every backend row, the test row and the module row ✅, or ADMN-F10 🟡 with the reason
- [ ] ADMN-A1 … ADMN-A49 reviewed; ADMN-Q1 … ADMN-Q5 answered or raised with the project owner
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 7. Module Report (left blank; the Implementer fills this in)
- Final architecture and ER diagrams as built
- Commands run and real results
- Defects found and how they were fixed
- Deviations and open questions; notes for MOB and the frontend engineer
- Known limitations and follow-ups
