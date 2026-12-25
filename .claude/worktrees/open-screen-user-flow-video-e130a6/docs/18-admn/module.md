# Module 18 ADMN: Admin Panel & Dispute Resolution

Build order: **18** of 19  ·  Code: `ADMN`  ·  Features: 20  ·  Spec source: M15 (addendum "Module 14": FE-1–FE-6 (Admin); FR14.1.1–14.1.17; BO-10; UC-A1–A12; REL-6, REL-7; USE-7, USE-8; SEC-7–SEC-11; UI-8; LI-8; [ST] pilot settings; [US] accreditation view, ≥3 unconnected Admins; [QA] quality metrics)

Status: Phase 1 (decomposition, rebuilt from spec v1.5). Feature prompt files are written on `Generate module: ADMN`. 5 feature(s) marked (FE) are built by the frontend engineer from the frontend spec and get no Implementer prompt file; the backend features provide every API they need.

## 1. Purpose

Put a named human with authority, and a log of the decision, at every point where automation cannot be certain: queues for KYC, moderation, contract holds, payout holds, disputes, unmatched or returned payments and PoC upgrades; the full dispute workflow with evidence, an advisory AI summary, dual approval and exactly-once application; content moderation with appeals; monitoring with retry and pause; the audit log viewer; and the Super Admin settings that hold the pilot operating switches and the AI budget.

## 2. Scope

- Admin Panel home with queue counts, deadlines and platform metrics (USE-7, FR14.1.15).
- Super Admin: admin management screens and platform settings including the §1.3 operating switches and `AI_MONTHLY_BUDGET` (FR14.1.2).
- Conflict-of-interest guard (SEC-11) and dual approval above `dual_approval_amount_minor` (SEC-10, D-14).
- Content reports and moderation cases on pitches, PoCs, shared deal messages, listings and reviews; keep/hide/remove, warn/suspend, one appeal to a different Admin (FR14.1.4–14.1.6).
- Dispute workflow on top of CNTR's Dispute record: response window, evidence requests, deadlines, workspace, AI summary, decision, second approval, exactly-once apply (FR14.1.7–14.1.11, D-15, D-16, REL-7).
- Contract hold review, payout hold review, PoC upgrade approvals and takedown, marketplace control (FR14.1.12–14.1.14).
- Monitoring: failed jobs, failed webhooks, money movements awaiting retry confirmation, integration pause/resume (FR14.1.15).
- Audit log viewer, export and chain verification (FR14.1.16, REL-6).
- User-facing report-content dialog and raise/respond-to-dispute screens.
- Accreditation view (read-only) for admins with `kyc` (§8 M15.17).
- Unmatched and returned payments and failed treasury moves in monitoring.
- Pilot staffing check: at least 3 active Admins unconnected to any pilot party (§1.3).
- AI budget page with flagged-document rate and last regression score (§8 M15.15).

### Not in scope

- Admin login, 2FA and roles (AUTH-F10–F12) and the KYC console (ONBD-F07, ONBD-F11).
- Raising and freezing disputes (CNTR-F05 and the subject registrations in FUND, MILE, DIST, MKT).
- Contract template library screens are listed under Admins & Settings but the API is LEGAL-F02.
- Court or legal arbitration (LI-8): every decision screen says dispute decisions are platform decisions.

## 3. Dependencies

| Module | What this module uses from it |
|---|---|
| 01 PLAT (Platform Foundation) | settings, AI budget, audit, jobs, provider registry, notifications, LLM gateway |
| 02 AUTH (Authentication & Authorization) | admin roles, permissions, 2FA, Admin Panel shell, account status |
| 03 ONBD (Profile Onboarding & User Verification) | KYC queue counts |
| 04 PITCH (Startup Pitch & Documents) | pitch moderation service |
| 05 POC (PoC Runtime & Studio) | takedown and upgrade decisions |
| 09 NEGO (Assisted Chat Mode / Negotiation) | deal message moderation service |
| 10 CNTR (Contract Core & State Machine) | Dispute record, holds, transitions, release authorizations |
| 11 LEGAL (Legal Context Agent & E-Signature) | AI-review holds, return to parties, template library API |
| 12 FUND (Ledger, Held Payments & Contract Funding) | ledger, refunds, OffPlatformPayment, payment disputes |
| 13 MILE (Milestones, Releases & Founder Payouts) | milestone outcomes, release execution, payouts |
| 14 DIST (P&L Reporting & Investor Distributions) | payout holds, allocation correction |
| 15 DASH (Founder & Investor Dashboards and Workspace Sync) | progress snapshots for the dispute workspace |
| 17 MKT (Agentic Marketplace) | listing and review moderation, purchase refunds and payables |

Used by: MOB

## 4. User stories

- As an Admin, I open the panel and see every queue with counts and the oldest deadline.
- As an Admin, I review a reported shared message and hide it, warn the sender, and the sender can appeal once to another Admin.
- As a party, I raise a dispute on a milestone decision with evidence; the other party has 3 days to respond; an Admin decides within 7 days.
- As an Admin, I see one workspace with the contract, milestone, summary, progress data, ledger history, both sides' evidence and a neutral AI summary, but never anyone's private agent or legal data.
- As an Admin, I decide a partial release above the threshold and a second Admin approves it before any money moves.
- As an Admin, I retry a failed payout once with confirmation, or pause the e-sign integration during an outage.
- As a Super Admin, I change the pilot switches and the AI budget with a reason, and every change is in the audit log.

## 5. Features

Ordered so each feature depends only on earlier features (in this module or in earlier modules).

| # | ID | Feature | Size | Depends on | Spec |
|---|---|---|---|---|---|
| 1 | ADMN-F01 | Admin overview and queue framework | M | AUTH-F11, PLAT-F21, ONBD-F07 | FR14.1.15, USE-7, USE-8 |
| 2 | ADMN-F02 | Platform settings and admin management API | S | ADMN-F01, PLAT-F20 | FR14.1.2, §1.3, §1.4 |
| 3 | ADMN-F03 | Conflict-of-interest guard and dual approval | M | ADMN-F01, CNTR-F05 | SEC-10, SEC-11, D-14 |
| 4 | ADMN-F04 | Content reports and moderation cases | M | ADMN-F03, PITCH-F08, NEGO-F02, MKT-F08, POC-F10 | FR14.1.4, UC-A4 |
| 5 | ADMN-F05 | Moderation decisions, account actions and appeals | M | ADMN-F04, AUTH-F07 | FR14.1.5, FR14.1.6, UC-A5 |
| 6 | ADMN-F06 | Dispute response, evidence and deadlines | M | ADMN-F03, MKT-F13 | FR14.1.7, FR14.1.8, USE-8, D-15 |
| 7 | ADMN-F07 | Dispute workspace and AI summary | M | ADMN-F06, DASH-F04, PLAT-F14 | FR14.1.9, FR14.1.10, SEC-9 |
| 8 | ADMN-F08 | Dispute decisions and exactly-once application | L | ADMN-F07, MILE-F10, DIST-F04 | FR14.1.11, REL-7, D-16, D-17 |
| 9 | ADMN-F09 | Accreditation view and unmatched payments | S | ADMN-F08, FUND-F07, ONBD-F13 | §8 M15.17, M7.3 unmatched payments, §8 M8.2 |
| 10 | ADMN-F10 | Contract hold review | S | ADMN-F03, LEGAL-F06 | FR14.1.12, UC-A8 |
| 11 | ADMN-F11 | Payout hold review | S | ADMN-F03, DIST-F04 | FR14.1.13, UC-A9 |
| 12 | ADMN-F12 | PoC upgrade approvals and takedown control | S | ADMN-F05, POC-F12 | §8 M15.9, D-22 |
| 13 | ADMN-F13 | Marketplace control | S | ADMN-F06, MKT-F10 | FR14.1.14, UC-A10 |
| 14 | ADMN-F14 | Monitoring, money retries and integration pause | M | ADMN-F01, PLAT-F09 | FR14.1.15, UC-A11, REL-7 |
| 15 | ADMN-F15 | Audit log viewer, export and verify | S | ADMN-F01, PLAT-F06 | FR14.1.16, UC-A12, REL-6 |
| 16 | ADMN-F16 | Web admin home, moderation and accounts (FE) | M | ADMN-F05, ONBD-F11 | UI-8, §12 Admin Panel |
| 17 | ADMN-F17 | Web dispute queue and workspace (FE) | M | ADMN-F16, ADMN-F09 | §12 Admin Panel, FR14.1.9 |
| 18 | ADMN-F18 | Web holds, unmatched payments, marketplace and PoC queues (FE) | M | ADMN-F17, ADMN-F10, ADMN-F11, ADMN-F12, ADMN-F13 | §12 Admin Panel |
| 19 | ADMN-F19 | Web monitoring, audit log and settings (FE) | M | ADMN-F18, ADMN-F14, ADMN-F15, ADMN-F02, LEGAL-F02 | §12 Admin Panel |
| 20 | ADMN-F20 | Web report dialog and dispute screens for users (FE) | M | ADMN-F06, ADMN-F04, POC-F14, CNTR-F08 | §12 Report content, Raise / respond to dispute |

### ADMN-F01: Admin overview and queue framework  (M)

- **Description:** A queue registry (`admin_queues.register(name, permission, count_fn, oldest_deadline_fn)`), the overview endpoint with counts, oldest deadlines and platform metrics, and the AI budget level.
- **Inputs:** `GET /admin/overview`.
- **Outputs:** `{queues[{name, count, oldest_due_at}], metrics{active_users, open_deals, contracts_by_state, held_balance, platform_fees}, ai_budget{level, spent, budget, flagged_doc_rate, last_regression_score}, staffing{unconnected_admins, warning}}`.
- **Key rules:**
  - Only queues the admin has permission for are returned.
  - KYC registers its queue here; later features register theirs.
- **Depends on:** AUTH-F11, PLAT-F21, ONBD-F07  ·  **Unlocks:** ADMN-F02, ADMN-F03, ADMN-F14, ADMN-F15
- **Spec:** FR14.1.15, USE-7, USE-8
- **Prompt file (Phase 2):** `features/ADMN-F01-admin-overview-and-queue-framework.prompt.md`

### ADMN-F02: Platform settings and admin management API  (S)

- **Description:** Super Admin endpoints to read and change platform settings and the AI budget, with the held-payments gate validator (Stripe approval + counsel opinion) and the platform fee rates, plus the admin list used by the screens.
- **Inputs:** `GET/PUT /admin/settings`, `GET /admin/admins`.
- **Outputs:** Updated settings; `settings.changed` notifications.
- **Key rules:**
  - Settings rules per module rules; every change audited with before/after and reason.
- **Depends on:** ADMN-F01, PLAT-F20  ·  **Unlocks:** ADMN-F19
- **Spec:** FR14.1.2, §1.3, §1.4
- **Prompt file (Phase 2):** `features/ADMN-F02-platform-settings-and-admin-management-api.prompt.md`

### ADMN-F03: Conflict-of-interest guard and dual approval  (M)

- **Description:** `coi.is_connected(admin, users)` over deals, contracts, purchases and startup membership, enforced on every case action; the dual-approval service and `DisputeApproval` records.
- **Inputs:** Admin, case parties, decision amount.
- **Outputs:** `403 conflict_of_interest`; `needs_second_approval(amount, currency) -> bool`.
- **Key rules:**
  - Second approver must differ from the decider and pass the COI check.
  - Threshold from `dual_approval_amount_minor` per currency.
- **Depends on:** ADMN-F01, CNTR-F05  ·  **Unlocks:** ADMN-F04, ADMN-F06, ADMN-F10, ADMN-F11
- **Spec:** SEC-10, SEC-11, D-14
- **Prompt file (Phase 2):** `features/ADMN-F03-conflict-of-interest-guard-and-dual-approval.prompt.md`

### ADMN-F04: Content reports and moderation cases  (M)

- **Description:** Report endpoint for users and `system`, grouping into cases, the moderation queue and case view with the content, reasons and owner history, and the target adapters (pitch, poc_site, deal_message, listing, review).
- **Inputs:** `POST /reports`; `reports.file_system_report(...)`.
- **Outputs:** `ContentReport`, `ModerationCase`; queue `moderation`.
- **Key rules:**
  - Private agent panels, private positions and legal briefings cannot be reported (no target type exists for them).
  - One report per (reporter, target) per 24 h (`429`).
- **Depends on:** ADMN-F03, PITCH-F08, NEGO-F02, MKT-F08, POC-F10  ·  **Unlocks:** ADMN-F05, ADMN-F20
- **Spec:** FR14.1.4, UC-A4
- **Prompt file (Phase 2):** `features/ADMN-F04-content-reports-and-moderation-cases.prompt.md`

### ADMN-F05: Moderation decisions, account actions and appeals  (M)

- **Description:** Keep/hide/remove decisions through each target's service, warn/suspend/reinstate with `AccountWarning`, owner notification, one appeal within 14 days decided by a different Admin.
- **Inputs:** Decision, appeal and warn endpoints.
- **Outputs:** Case status; target hidden or removed; events `moderation.*`, `account.warned`.
- **Key rules:**
  - Rules per module rules; reporters are told only the outcome.
- **Depends on:** ADMN-F04, AUTH-F07  ·  **Unlocks:** ADMN-F12, ADMN-F16
- **Spec:** FR14.1.5, FR14.1.6, UC-A5
- **Prompt file (Phase 2):** `features/ADMN-F05-moderation-decisions-account-actions-and-appeals.prompt.md`

### ADMN-F06: Dispute response, evidence and deadlines  (M)

- **Description:** Workflow states on top of CNTR's Dispute: notify the other party, accept a response with evidence, Admin evidence requests, deadline beat tasks, the disputes queue and party-side dispute list/detail.
- **Inputs:** `dispute.raised`; respond and request-evidence endpoints.
- **Outputs:** Statuses `awaiting_response → under_review`; events `dispute.response_requested`, `dispute.response_overdue`, `dispute.decision_overdue`.
- **Key rules:**
  - Deadline rules per module rules; times from PlatformSetting.
  - Parties see each other's evidence only after the response window closes (A).
- **Depends on:** ADMN-F03, MKT-F13  ·  **Unlocks:** ADMN-F07, ADMN-F13, ADMN-F20, MOB-F06
- **Spec:** FR14.1.7, FR14.1.8, USE-8, D-15
- **Prompt file (Phase 2):** `features/ADMN-F06-dispute-response-evidence-and-deadlines.prompt.md`

### ADMN-F07: Dispute workspace and AI summary  (M)

- **Description:** One workspace payload with contract, milestone, confirmed deal summary, progress snapshots, payment and ledger history (held payment, transfers, fees), both parties' evidence and the AI summary; the summary job.
- **Inputs:** `GET /admin/disputes/{id}/workspace`, `POST /admin/disputes/{id}/ai-summary`.
- **Outputs:** Workspace JSON; stored advisory summary.
- **Key rules:**
  - SEC-9 exclusion test per module rules.
  - Summary task is budget class `essential`.
- **Depends on:** ADMN-F06, DASH-F04, PLAT-F14  ·  **Unlocks:** ADMN-F08
- **Spec:** FR14.1.9, FR14.1.10, SEC-9
- **Prompt file (Phase 2):** `features/ADMN-F07-dispute-workspace-and-ai-summary.prompt.md`

### ADMN-F08: Dispute decisions and exactly-once application  (L)

- **Description:** Decision endpoint with outcome validation, second approval, and the apply step that drives CNTR, MILE and FUND exactly once, with failure handling and `MilestoneExtension`.
- **Inputs:** `POST /admin/disputes/{id}/decision`, `.../approve`.
- **Outputs:** Resolved dispute; transitions; ledger postings; events `dispute.resolved`, `dispute.apply_failed`.
- **Key rules:**
  - Outcome, approval, apply and contract-effect rules per module rules.
  - Tests cover every outcome and a forced provider failure.
- **Depends on:** ADMN-F07, MILE-F10, DIST-F04  ·  **Unlocks:** ADMN-F09
- **Spec:** FR14.1.11, REL-7, D-16, D-17
- **Prompt file (Phase 2):** `features/ADMN-F08-dispute-decisions-and-exactly-once-application.prompt.md`

### ADMN-F09: Accreditation view and unmatched payments  (S)

- **Description:** Read-only accreditation list and detail for admins with `kyc`, and the queue of unmatched or returned payments with apply-to-phase or refund actions.
- **Inputs:** Accreditation and unmatched-payment endpoints.
- **Outputs:** Queues `accreditations` (info) and `unmatched_payments`; refunds through FUND.
- **Key rules:**
  - Apply or refund needs a reason and dual approval above the threshold.
  - No endpoint changes an accreditation status.
- **Depends on:** ADMN-F08, FUND-F07, ONBD-F13  ·  **Unlocks:** ADMN-F17
- **Spec:** §8 M15.17, M7.3 unmatched payments, §8 M8.2
- **Prompt file (Phase 2):** `features/ADMN-F09-accreditation-view-and-unmatched-payments.prompt.md`

### ADMN-F10: Contract hold review  (S)

- **Description:** Queue of contracts on hold (AI review, admin, suspension, payout challenge); clear, return to parties (LEGAL request-changes path) or place a hold.
- **Inputs:** Hold endpoints.
- **Outputs:** `contracts.clear_hold`, `legal.return_to_parties`; events `contract.cleared`, `contract.returned`, `contract.held`.
- **Key rules:**
  - Admin sees the contract and the review report, never briefings or risk reports.
  - Clearing a suspension hold requires the user to be reinstated first (`409 user_suspended`).
- **Depends on:** ADMN-F03, LEGAL-F06  ·  **Unlocks:** ADMN-F18
- **Spec:** FR14.1.12, UC-A8
- **Prompt file (Phase 2):** `features/ADMN-F10-contract-hold-review.prompt.md`

### ADMN-F11: Payout hold review  (S)

- **Description:** Queue of `PayoutHold`s; request documents from the founder, approve (paid in the next run) or correct the amount with the DIST calculator.
- **Inputs:** Payout-hold endpoints.
- **Outputs:** Hold `released` or `corrected`; events `payout.released`, `payout.corrected`.
- **Key rules:**
  - Correction requires a reason and dual approval above the threshold.
  - Holding one allocation never delays the rest of the batch.
- **Depends on:** ADMN-F03, DIST-F04  ·  **Unlocks:** ADMN-F18
- **Spec:** FR14.1.13, UC-A9
- **Prompt file (Phase 2):** `features/ADMN-F11-payout-hold-review.prompt.md`

### ADMN-F12: PoC upgrade approvals and takedown control  (S)

- **Description:** Queue of upgrade requests (only when the flag is on) with approve/reject, and clearing a PoC takedown after a moderation decision is reversed on appeal.
- **Inputs:** `GET /admin/poc-upgrades`, decision and clear-takedown endpoints.
- **Outputs:** `poc.decide_upgrade`, `poc.clear_takedown`.
- **Key rules:**
  - Permission `poc`; reason required.
- **Depends on:** ADMN-F05, POC-F12  ·  **Unlocks:** ADMN-F18
- **Spec:** §8 M15.9, D-22
- **Prompt file (Phase 2):** `features/ADMN-F12-poc-upgrade-approvals-and-takedown-control.prompt.md`

### ADMN-F13: Marketplace control  (S)

- **Description:** Review removal, purchase-dispute queue and decisions (refund or release of the seller payable), linking to MKT's listing review.
- **Inputs:** Marketplace admin endpoints.
- **Outputs:** Review removed; purchase refunded or payable released.
- **Key rules:**
  - With charging off there is nothing to refund; purchase disputes can still remove access or the listing.
- **Depends on:** ADMN-F06, MKT-F10  ·  **Unlocks:** ADMN-F18
- **Spec:** FR14.1.14, UC-A10
- **Prompt file (Phase 2):** `features/ADMN-F13-marketplace-control.prompt.md`

### ADMN-F14: Monitoring, money retries and integration pause  (M)

- **Description:** Monitoring endpoint (failed jobs, failed webhooks, circuit breakers, `MoneyRetryRequest`s), job retry, confirmed money retry, and integration pause/resume wired into the provider registry.
- **Inputs:** Monitoring endpoints.
- **Outputs:** Retries; `IntegrationPause`; events `integration.paused/resumed`, `job.failed`.
- **Key rules:**
  - Monitoring rules per module rules; FUND, MILE, DIST and MKT create `MoneyRetryRequest` on the second failure.
- **Depends on:** ADMN-F01, PLAT-F09  ·  **Unlocks:** ADMN-F19
- **Spec:** FR14.1.15, UC-A11, REL-7
- **Prompt file (Phase 2):** `features/ADMN-F14-monitoring-money-retries-and-integration-pause.prompt.md`

### ADMN-F15: Audit log viewer, export and verify  (S)

- **Description:** Filtered read-only audit list, CSV export with chain hashes, and on-demand chain verification.
- **Inputs:** Audit endpoints.
- **Outputs:** Pages of audit entries; export file; `{ok, first_bad_id?}`.
- **Key rules:**
  - Permission `audit`; export is itself audited.
- **Depends on:** ADMN-F01, PLAT-F06  ·  **Unlocks:** ADMN-F19
- **Spec:** FR14.1.16, UC-A12, REL-6
- **Prompt file (Phase 2):** `features/ADMN-F15-audit-log-viewer-export-and-verify.prompt.md`

### ADMN-F16: Web admin home, moderation and accounts (FE)  (M)

- **Description:** Admin Panel home with queue cards and metrics, moderation queue and case view with decision and appeal dialogs, account actions page, and the KYC queue link.
- **Inputs:** Overview, moderation and account APIs.
- **Outputs:** Routes `/admin`, `/admin/moderation`, `/admin/moderation/:id`, `/admin/accounts/:id`.
- **Key rules:**
  - Every decision dialog requires a reason and shows the audit notice.
- **Depends on:** ADMN-F05, ONBD-F11  ·  **Unlocks:** ADMN-F17
- **Spec:** UI-8, §12 Admin Panel
- **Owner:** frontend engineer (frontend spec). No Implementer prompt file.

### ADMN-F17: Web dispute queue and workspace (FE)  (M)

- **Description:** Dispute queue with filters and deadlines, dispute workspace (evidence, progress data, ledger, held-payment and fee history, AI summary, decision form, second-approval view).
- **Inputs:** Dispute admin APIs.
- **Outputs:** Routes `/admin/disputes`, `/admin/disputes/:id`.
- **Key rules:**
  - AI summary panel is labelled AI-generated and has no apply button.
  - Shows the founder fee on any release outcome before confirming.
- **Depends on:** ADMN-F16, ADMN-F09  ·  **Unlocks:** ADMN-F18
- **Spec:** §12 Admin Panel, FR14.1.9
- **Owner:** frontend engineer (frontend spec). No Implementer prompt file.

### ADMN-F18: Web holds, unmatched payments, marketplace and PoC queues (FE)  (M)

- **Description:** Screens for contract holds, payout holds, unmatched payments, accreditation view, marketplace disputes and review removal, and PoC upgrade approvals.
- **Inputs:** Related admin APIs.
- **Outputs:** Routes `/admin/contracts`, `/admin/payouts`, `/admin/payments/unmatched`, `/admin/accreditations`, `/admin/marketplace`, `/admin/poc-upgrades`.
- **Key rules:**
  - Queues show age and amount; sorting by oldest deadline by default.
- **Depends on:** ADMN-F17, ADMN-F10, ADMN-F11, ADMN-F12, ADMN-F13  ·  **Unlocks:** ADMN-F19
- **Spec:** §12 Admin Panel
- **Owner:** frontend engineer (frontend spec). No Implementer prompt file.

### ADMN-F19: Web monitoring, audit log and settings (FE)  (M)

- **Description:** Monitoring page (jobs, webhooks, integrations, money retries), audit log viewer with export, Admins & Settings (Super Admin) with the pilot switches, AI budget meter and spend by feature, and the contract template library screens.
- **Inputs:** Monitoring, audit, settings and template APIs.
- **Outputs:** Routes `/admin/monitoring`, `/admin/audit`, `/admin/settings`, `/admin/templates`.
- **Key rules:**
  - Switch changes need a typed confirmation and a reason.
  - Template versions show the counsel approval record.
- **Depends on:** ADMN-F18, ADMN-F14, ADMN-F15, ADMN-F02, LEGAL-F02  ·  **Unlocks:** —
- **Spec:** §12 Admin Panel
- **Owner:** frontend engineer (frontend spec). No Implementer prompt file.

### ADMN-F20: Web report dialog and dispute screens for users (FE)  (M)

- **Description:** Report-content dialog on the pitch page, PoC viewer, deal message menu, listing and review; raise-dispute flow from contract, milestone, release, payout, or purchase with evidence upload; respond screen with deadline; dispute status page.
- **Inputs:** Report and dispute APIs.
- **Outputs:** Dialog component; routes `/disputes`, `/disputes/:id`.
- **Key rules:**
  - Shows the dispute window and deadline; out-of-window raises show `422 dispute_window_closed` text.
  - LI-8 notice on every dispute screen.
- **Depends on:** ADMN-F06, ADMN-F04, POC-F14, CNTR-F08  ·  **Unlocks:** —
- **Spec:** §12 Report content, Raise / respond to dispute
- **Owner:** frontend engineer (frontend spec). No Implementer prompt file.

## 6. Data entities

| Entity | Fields | Notes |
|---|---|---|
| ContentReport | id, reporter (user or `system`), target_type {pitch, poc_site, deal_message, listing, review}, target_id, reason {fraud, spam, harassment, off_platform_payment, prohibited_content, copyright, other}, details (≤2,000), status {open, actioned, dismissed}, case | §7 |
| ModerationCase | id, target_type, target_id, owner, status {open, decided, appealed, closed}, decision {keep, hide, remove}, owner_action {none, warn, suspend}, reason, decided_by, decided_at, appeal_text, appeal_due_at, appeal_decided_by (≠ decided_by), appeal_outcome | One open case per target. |
| AccountWarning | id, user, reason, moderation_case nullable, issued_by, created_at | §7 |
| DisputeApproval | id, dispute, admin, decision {approve, reject}, reason, created_at | Second approver ≠ deciding Admin. |
| DisputeEvidenceRequest | id, dispute, party, message, due_at, answered_at | Case waits while open (A). |
| MilestoneExtension | id, milestone, dispute, old_due_at, new_due_at, reason, decided_by | The signed terms snapshot is never edited. |
| IntegrationPause | id, integration {payments, esign, mcp_jira, mcp_notion, email, push, llm, web_search}, paused_by, reason, paused_at, resumed_at | §7 |
| MoneyRetryRequest | id, kind {refund, payout, transfer, dispute_apply}, ref_id, error, auto_retried:bool, status {awaiting_confirmation, retried, cancelled}, confirmed_by | Second failure lands here (D-17, REL-7). |

### Relationships

```mermaid
erDiagram
  CONTENT_REPORT }o--|| MODERATION_CASE : "grouped into"
  MODERATION_CASE ||--o| ACCOUNT_WARNING : "issues"
  DISPUTE ||--o{ DISPUTE_APPROVAL : "second approval"
  DISPUTE ||--o{ DISPUTE_EVIDENCE_REQUEST : "requests"
  DISPUTE ||--o| MILESTONE_EXTENSION : "extends"
  INTEGRATION_PAUSE }o--|| PROVIDER : "pauses"
```

## 7. Business rules

1. Every `/admin/*` endpoint requires an active admin with a 2FA-verified session (AUTH-F11) and the named permission (`HasAdminPermission`): kyc, moderation, accounts, disputes, contracts, payouts, marketplace, poc, monitoring, audit; Super Admin implies all. Every action needs a reason (10–2,000 chars) and writes an audit entry with before/after state.
2. Admins never see private negotiation agent output, private positions or private legal reports and briefings (SEC-9): no admin serializer may include those models; a test walks every admin endpoint response and fails on any field from them.
3. Conflict of interest (SEC-11): an Admin connected to either party (any deal, contract, purchase or startup membership with them, or the Admin's own account) cannot be assigned, decide or approve (`403 conflict_of_interest`).
4. Dispute deadlines (D-15): the other party responds within `dispute_response_days` (3); no response → `under_review` with one side's evidence and `dispute.response_overdue`; decision due `dispute_decision_days` (7) after evidence closes; overdue cases highlighted and Super Admins notified (`dispute.decision_overdue`).
5. AI summary: task `dispute_summary` (Sonnet) gets only workspace data, returns `{summary, suggested_outcome, reasons[]}`, is stored as advisory and labelled AI-generated; it can never be applied directly (§5.2 rule 1).
6. Decisions: `full_release`, `partial_release` (≤ frozen amount), `refund` (≤ frozen amount), `extension` (new due date), `continue`, `terminate`. Money-moving decisions above `dual_approval_amount_minor` (default 1,000.00 in the contract currency) wait in `awaiting_second_approval` until a different Admin approves; a rejection returns the case to `under_review`.
7. Apply exactly once (REL-7): the decision is applied in `applying` through CNTR (transition `dispute_resolved_continue` or `dispute_resolved_terminate`), MILE (`milestones.apply_outcome`) and FUND (release with a dispute-bound authorization, refunds) under an idempotency key `dispute:{id}:apply`. A provider failure returns the case to `under_review` with the error, raises `dispute.apply_failed`, and the move is retried only on Admin confirmation (one automatic retry at most, D-17).
8. Effect on the contract (D-16): after full_release, partial_release, refund or extension the contract returns to ACTIVE (or COOLING_OFF if raised there and the timer has not elapsed); only terminate or a confirmed cooling-off cancellation ends it.
9. Moderation: reports on the same target group into one open case; decisions keep, hide (invisible to others, kept in the record) or remove (taken down; a PoC is unpublished through `poc.takedown`), optionally warn or suspend the owner; the owner may appeal once within 14 days; the appeal goes to a different Admin whose decision is final.
10. Account actions: warn, suspend and reinstate (via `accounts.set_status`) with a reason; suspension puts every non-terminal contract of the user on hold (CNTR) and holds their payouts until an Admin decides.
11. Monitoring: lists failed jobs, failed webhooks, `MoneyRetryRequest`s and circuit-breaker states; retry of a money movement requires confirmation and is allowed once per request; pausing an integration makes `providers.get(name)` raise `IntegrationPaused` so dependent features show "temporarily unavailable" and queued work waits.
12. Settings: Super Admin only; switches from §1.3 and thresholds; `HELD_PAYMENTS_ENABLED=true` additionally requires `stripe_approval_ref` (Stripe written approval) and `counsel_opinion_ref` (`422 launch_gate_not_met`); each change emits `settings.changed` to Super Admins.
13. Audit log viewer is read-only for every role including Super Admin (REL-6); export is CSV with the chain hashes; `GET /admin/audit/verify` runs the chain check on demand.
14. Admins with `kyc` see each investor's accreditation status, method, expiry and letter; nobody can mark an investor accredited by hand.
15. Staffing: the overview warns when fewer than 3 active Admins are unconnected to every pilot party (COI check over all non-terminal contracts).
16. Admin-directed releases deduct the founder fee like normal releases; refunds refund the investor fee (FUND).

## 8. Draft public interface

Routes are under `/api/v1` unless they start with `/health`, `/internal`, `/ws` or `/v1` (AI service). Conventions are in `02-implementer-instructions.md`.

- `GET /admin/overview` (queue counts, oldest deadlines, metrics, AI budget level, staffing warning)
- `GET /admin/admins`, `GET/PUT /admin/settings` (Super Admin; admin create/deactivate/permissions endpoints are AUTH-F10)
- `POST /reports {target_type, target_id, reason, details}`; `GET /admin/moderation?status=`, `GET /admin/moderation/{id}`, `POST /admin/moderation/{id}/decision {decision, owner_action, reason}`, `POST /moderation/{id}/appeal {text}`, `POST /admin/moderation/{id}/appeal-decision {outcome, reason}`
- `POST /admin/users/{id}/warn {reason}`; suspend/reinstate per AUTH
- `GET /disputes?role=`, `GET /disputes/{id}`, `POST /disputes/{id}/respond {response, evidence[]}` (raise is `POST /disputes` from CNTR)
- `GET /admin/disputes?status=&type=&min_amount=&age=`, `GET /admin/disputes/{id}/workspace`, `POST /admin/disputes/{id}/request-evidence {party, message}`, `POST /admin/disputes/{id}/ai-summary`, `POST /admin/disputes/{id}/decision {outcome, amounts, new_due_at?, reason}`, `POST /admin/disputes/{id}/approve {decision, reason}`
- `GET /admin/contracts/holds`, `POST /admin/contracts/{id}/clear`, `POST /admin/contracts/{id}/return {reason}`, `POST /admin/contracts/{id}/hold {reason}`
- `GET /admin/payout-holds`, `POST /admin/payout-holds/{id}/request-documents`, `POST /admin/payout-holds/{id}/approve`, `POST /admin/payout-holds/{id}/correct {amount_minor, reason}`
- `GET /admin/poc-upgrades`, `POST /admin/poc-upgrades/{id}/decision`, `POST /admin/pocs/{poc_id}/clear-takedown`
- `GET /admin/marketplace/disputes`, `DELETE /admin/marketplace/reviews/{id}` (listing decisions stay in MKT)
- `GET /admin/monitoring`, `POST /admin/monitoring/jobs/{id}/retry`, `POST /admin/monitoring/money-retries/{id}/confirm`, `POST /admin/monitoring/integrations/{name}/pause|resume {reason}`
- `GET /admin/audit?actor=&action=&target=&from=&to=`, `GET /admin/audit/export`, `GET /admin/audit/verify`
- Python: `reports.file_system_report(target_type, target_id, reason, details)`, `disputes.workflow.decide(...)`, `disputes.workflow.apply(dispute)`
- Events: `account.warned`, `report.created`, `moderation.decided`, `moderation.appealed`, `moderation.appeal_decided`, `dispute.response_requested`, `dispute.response_overdue`, `dispute.decision_overdue`, `dispute.decision_pending_approval`, `dispute.resolved`, `dispute.apply_failed`, `payout.released`, `payout.corrected`, `integration.paused`, `integration.resumed`, `job.failed`, `settings.changed`
- `GET /admin/accreditations?status=`, `GET /admin/accreditations/{id}` (read-only)
- `GET /admin/payments/unmatched`, `POST /admin/payments/unmatched/{id}/resolve {action: apply|refund, phase_id?, reason}`

## 9. Acceptance criteria

- [ ] A non-admin, or an admin without a verified second factor or the needed permission, cannot reach any admin endpoint.
- [ ] A reported shared message can be hidden; a PoC can be unpublished through takedown; an appeal goes to a different Admin.
- [ ] A milestone dispute freezes release, collects both sides' evidence, shows an AI summary with no private data, and each outcome (full release, partial release, refund, extension, continue, terminate) gives the right ledger postings and contract state.
- [ ] A decision above the threshold is not applied until a second, different Admin approves; a connected Admin cannot act.
- [ ] A provider failure while applying returns the case to review; no money moves twice (duplicate-apply test).
- [ ] `HELD_PAYMENTS_ENABLED` cannot be switched on without the partner and SECP references.
- [ ] Every admin action appears in the audit log with before/after state and reason; no role can edit or delete it.
- [ ] `HELD_PAYMENTS_ENABLED` cannot be switched on without the Stripe approval and counsel references.
- [ ] An admin can view but not change an investor's accreditation.

## 10. Assumptions that apply

See `00-overview.md` §3: A-20, A-21, A-22, A-23, A-27, A-28. Rules in this file marked "(A)" are module-level assumptions filling a gap in the spec.
