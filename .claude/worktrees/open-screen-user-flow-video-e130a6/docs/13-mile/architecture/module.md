# Module 13 MILE: Milestones, Releases & Founder Payouts

Build order: **13** of 19  ·  Code: `MILE`  ·  Features: 11  ·  Spec source: M7 part 2 + M8 releases (BO-7; §8 M7.6, M7.8; §8 M8.3; FR8.1.1; SEC-4; §9 ACTIVE rows); §8 M8.3 milestone release, payout-account changes [US] [PAY]; D-16, D-17 [ADM]

Status: prompts generated 2026-12-10 (10 backend feature prompt files, architecture, progress, test README, module prompt). MILE-F09 is built by the frontend engineer from the frontend spec and has no Implementer prompt file; the backend features provide every API it needs. Module-local assumptions are MILE-A1 … MILE-A16 in `architecture/mile-module.md` (they refine this file where they differ).

## 1. Purpose

Turn the contract's milestone schedule into deliverables the founder submits and the investor approves, and make a milestone release of the matching amount — only with a state-machine authorization — from the contract's financial account to the startup's Stripe connected account followed by a manual payout, deducting the founder's 1% platform fee; hold releases after a payout-account change; complete contracts and provide statements.

## 2. Scope

- Milestone rows from the signed terms snapshot.
- Founder evidence submission (text + files) in ACTIVE.
- Investor approve/reject with reason within a 7-day review window; auto-escalation to admin; admin decision.
- Founder payout onboarding through the provider's connected accounts.
- Release execution: authorization token → held payment → transfer to the startup connected account minus the 1% founder fee (to platform_fees) → manual payout (§8 M8.3).
- Milestone due/overdue reminders.
- Contract completion (§8 M7.8).
- Per-contract statement (§8 M8.10).
- Web milestones panel and statement view.
- Dispute subjects `milestone` and `release` and the `milestones.apply_outcome` service used by ADMN.

### Not in scope

- Distributions (DIST).
- Real Stripe Connect (fake now, AD-4).

## 3. Dependencies

| Module | What this module uses from it |
|---|---|
| 01 PLAT (Platform Foundation) | files, outbox, notifications |
| 02 AUTH (Authentication & Authorization) | permissions |
| 03 ONBD (Profile Onboarding & User Verification) | eligibility |
| 10 CNTR (Contract Core & State Machine) | transitions, release authorization |
| 12 FUND (Ledger, Held Payments & Contract Funding) | ledger, held payment, payment provider |

Used by: DIST, DASH, ASST, MKT, ADMN, MOB

## 4. User stories

- As a founder, I submit evidence for a milestone and get paid the release amount minus the platform fee once the investor approves.
- As an investor, I approve or reject milestone evidence with a reason; if I don't respond in 7 days an admin decides.
- As a founder, I set up my payout account once to receive releases.
- As both parties, the contract completes when every milestone is released and the term has ended.
- As both parties, we view a statement of funded, held payment, released, fees and refunded amounts.

## 5. Features

Ordered so each feature depends only on earlier features (in this module or in earlier modules).

| # | ID | Feature | Size | Depends on | Spec |
|---|---|---|---|---|---|
| 1 | MILE-F01 | Milestones from the signed contract | S | FUND-F03 | §8 M7.6, §7 Milestone |
| 2 | MILE-F02 | Milestone evidence submission | S | MILE-F01, CNTR-F07, PLAT-F12 | §8 M7.6 |
| 3 | MILE-F03 | Approval, rejection and escalation | M | MILE-F02 | §8 M7.6 |
| 4 | MILE-F04 | Founder payout onboarding | S | FUND-F02, ONBD-F08 | §8 M8.3 |
| 5 | MILE-F05 | Release execution with authorization | M | MILE-F03, MILE-F04, FUND-F06 | FR8.1.1, §8 M8.3, SEC-4 |
| 6 | MILE-F06 | Milestone reminders and overdue flags | S | MILE-F05 | §8 M7.6 |
| 7 | MILE-F07 | Contract completion | S | MILE-F05 | §8 M7.8, §9 |
| 8 | MILE-F08 | Contract statement | S | MILE-F07 | §8 M8.10 |
| 9 | MILE-F09 | Web milestones panel and statement (FE) | M | MILE-F08, FUND-F10 | §12 Contract detail |
| 10 | MILE-F10 | Milestone and release dispute subjects and outcomes | M | MILE-F05, CNTR-F05 | FR14.1.7–14.1.11 (subjects), D-16 |
| 11 | MILE-F11 | Payout account changes and release hold | S | MILE-F10 | §8 M8.3 payout account changes, §7 PayoutAccountChange |

### MILE-F01: Milestones from the signed contract  (S)

- **Description:** Create milestone rows from the terms snapshot on AWAITING_FUNDING, validate sums, list endpoint for participants.
- **Inputs:** `contract.state_changed` → AWAITING_FUNDING.
- **Outputs:** Milestones `pending`; `GET /contracts/{id}/milestones`.
- **Key rules:**
  - Idempotent creation; rules per module rules.
- **Depends on:** FUND-F03  ·  **Unlocks:** MILE-F02
- **Spec:** §8 M7.6, §7 Milestone
- **Prompt file (Phase 2):** `features/MILE-F01-milestones-from-the-signed-contract.prompt.md`

### MILE-F02: Milestone evidence submission  (S)

- **Description:** Founder submits evidence text and documents for a pending or rejected milestone in an ACTIVE contract.
- **Inputs:** `POST /milestones/{id}/submit`.
- **Outputs:** Milestone `submitted`; notification to investor.
- **Key rules:**
  - Rules per module rules; registers storage access rule so the investor and admins can view evidence.
- **Depends on:** MILE-F01, CNTR-F07, PLAT-F12  ·  **Unlocks:** MILE-F03
- **Spec:** §8 M7.6
- **Prompt file (Phase 2):** `features/MILE-F02-milestone-evidence-submission.prompt.md`

### MILE-F03: Approval, rejection and escalation  (M)

- **Description:** Investor decision endpoints, review-window escalation task and admin decision endpoint.
- **Inputs:** Approve/reject requests; beat task.
- **Outputs:** Milestone status changes; approval emits `milestone.approved` (MILE-F05 subscribes and performs the release).
- **Key rules:**
  - Rules per module rules; approve/reject require Idempotency-Key.
  - Mandatory notifications `milestone.approved/rejected`.
- **Depends on:** MILE-F02  ·  **Unlocks:** MILE-F05
- **Spec:** §8 M7.6
- **Prompt file (Phase 2):** `features/MILE-F03-approval-rejection-and-escalation.prompt.md`

### MILE-F04: Founder payout onboarding  (S)

- **Description:** Create/refresh a connected payout account for founders via the provider and track its status from provider webhooks. Bank accounts are verified by Stripe; account changes are reported to MILE-F11.
- **Inputs:** `POST /payouts/onboarding`.
- **Outputs:** `{onboarding_url}`; `PayoutAccount` status updates from `account.updated` webhooks.
- **Key rules:**
  - Founder role, active, eligible country.
  - Webhook handling reuses FUND-F05's verification and dedupe.
- **Depends on:** FUND-F02, ONBD-F08  ·  **Unlocks:** MILE-F05, DIST-F06, MKT-F09
- **Spec:** §8 M8.3
- **Prompt file (Phase 2):** `features/MILE-F04-founder-payout-onboarding.prompt.md`

### MILE-F05: Release execution with authorization  (M)

- **Description:** On `milestone.approved`, obtain and consume a release authorization, post the release with the pro-rata fee, transition `milestone_approved`, then pay out the net amount.
- **Inputs:** `milestone.approved` event.
- **Outputs:** `Release`, journal entries, `Payout`; notifications `release.completed`, `payout.sent`.
- **Key rules:**
  - Fee and posting rules per module rules (founder 1% fee, FUND-F06).
  - Exactly-once under concurrent duplicate events (unique `Release.milestone`).
- **Depends on:** MILE-F03, MILE-F04, FUND-F06  ·  **Unlocks:** MILE-F06, MILE-F07, MILE-F10, MOB-F06
- **Spec:** FR8.1.1, §8 M8.3, SEC-4
- **Prompt file (Phase 2):** `features/MILE-F05-release-execution-with-authorization.prompt.md`

### MILE-F06: Milestone reminders and overdue flags  (S)

- **Description:** Beat tasks for due −3 d reminders and overdue notifications, and the contract `has_overdue_milestone` flag.
- **Inputs:** Time.
- **Outputs:** Notifications `milestone.due`, `milestone.overdue`.
- **Key rules:**
  - Each notification once per milestone (dedupe key).
- **Depends on:** MILE-F05  ·  **Unlocks:** —
- **Spec:** §8 M7.6
- **Prompt file (Phase 2):** `features/MILE-F06-milestone-reminders-and-overdue-flags.prompt.md`

### MILE-F07: Contract completion  (S)

- **Description:** Evaluate completion after each release and daily; transition `completed` when the guard holds.
- **Inputs:** Release events, daily task.
- **Outputs:** Transition to COMPLETED; final statement snapshot stored.
- **Key rules:**
  - Guard per CNTR rules; held payment must be 0, else admin alert and no transition.
- **Depends on:** MILE-F05  ·  **Unlocks:** MILE-F08
- **Spec:** §8 M7.8, §9
- **Prompt file (Phase 2):** `features/MILE-F07-contract-completion.prompt.md`

### MILE-F08: Contract statement  (S)

- **Description:** Per-contract statement derived from postings.
- **Inputs:** `GET /contracts/{id}/statement`.
- **Outputs:** `{currency, funded, held_balance, released_gross, fees, paid_out, refunded, distributions, entries[]}`.
- **Key rules:**
  - Participants and admins only; distributions = 0 until DIST.
- **Depends on:** MILE-F07  ·  **Unlocks:** MILE-F09, DIST-F01, ASST-F01
- **Spec:** §8 M8.10
- **Prompt file (Phase 2):** `features/MILE-F08-contract-statement.prompt.md`

### MILE-F09: Web milestones panel and statement (FE)  (M)

- **Description:** Milestone timeline with statuses, founder evidence form with uploads, investor approve/reject dialog, payout onboarding prompt, statement tab, admin escalated-milestones page inside the Admin Panel shell; release amounts shown with the 1% founder fee and payout-account hold banner.
- **Inputs:** Milestone, payout, statement APIs.
- **Outputs:** Sections in `/contracts/:id`; `/admin/milestones`.
- **Key rules:**
  - Approve/reject buttons send Idempotency-Key.
  - Shows net amount and fee before approval.
- **Depends on:** MILE-F08, FUND-F10  ·  **Unlocks:** DIST-F08, DASH-F07
- **Spec:** §12 Contract detail
- **Owner:** frontend engineer (frontend spec). No Implementer prompt file.

### MILE-F10: Milestone and release dispute subjects and outcomes  (M)

- **Description:** Register the `milestone` and `release` dispute subjects with windows and freeze functions, and implement `milestones.apply_outcome` for every outcome in both payment modes.
- **Inputs:** `disputes.raise_` calls; ADMN apply calls.
- **Outputs:** Milestone statuses, extensions, released amounts; postings.
- **Key rules:**
  - Rules per module rules; outcomes are idempotent by `dispute_id`.
  - Tests call `apply_outcome` directly (ADMN does not exist yet).
- **Depends on:** MILE-F05, CNTR-F05  ·  **Unlocks:** MILE-F11, ADMN-F08
- **Spec:** FR14.1.7–14.1.11 (subjects), D-16
- **Prompt file (Phase 2):** `features/MILE-F10-milestone-and-release-dispute-subjects-and-outcomes.prompt.md`

### MILE-F11: Payout account changes and release hold  (S)

- **Description:** Detect payout bank-account changes from provider events, record `PayoutAccountChange`, hold releases and payouts for 72 hours, notify investors, and show the hold on the milestones panel.
- **Inputs:** `account.updated` webhooks; founder edits.
- **Outputs:** Hold until; notifications `payout_account.changed` (mandatory) to investors; audit.
- **Key rules:**
  - Rules per module rules; a release requested during the hold is queued and executes when it ends.
  - Investor notification never shows bank details.
- **Depends on:** MILE-F10  ·  **Unlocks:** —
- **Spec:** §8 M8.3 payout account changes, §7 PayoutAccountChange
- **Prompt file (Phase 2):** `features/MILE-F11-payout-account-changes-and-release-hold.prompt.md`

## 6. Data entities

| Entity | Fields | Notes |
|---|---|---|
| Milestone | id, contract, seq, title, description, release_amount_minor, currency, due_at, released_amount_minor, status {pending, submitted, approved, rejected, released, partially_released, refunded, escalated}, evidence{text, documents[]}, submitted_at, decided_by, decided_at, decision_reason, review_deadline_at, overdue_flagged_at | §7 |
| PayoutAccount | id, user, provider_account_id, status {pending, active, restricted}, currency, onboarded_at | Founder connected account. |
| Release | id, contract, milestone, gross_minor, fee_minor, net_minor, currency, authorization_id, journal_entry, status {pending, posted, paid_out, failed} | One per milestone. |
| Payout | id, recipient, release nullable, amount_minor, currency, provider_ref, status {pending, sent, failed, reversed}, idempotency_key | §7 Payout/Transfer. |
| PayoutAccountChange | id, user, old_account_ref, new_account_ref, changed_at, release_hold_until, notified_investors[] | §7 [US] |

### Relationships

```mermaid
erDiagram
  CONTRACT ||--o{ MILESTONE : "schedules"
  MILESTONE ||--o| RELEASE : "released by"
  RELEASE ||--o| PAYOUT : "paid out"
  USER ||--o| PAYOUT_ACCOUNT : "receives into"
  RELEASE }o--|| RELEASE_AUTHORIZATION : "consumes"
```

## 7. Business rules

1. Submission: founder only, contract ACTIVE, no open dispute, milestone `pending|rejected`; evidence text 20–5000 chars and 0–10 clean documents (kind `milestone_evidence`); sets `review_deadline_at = now + 7 d`; notifies investor (`milestone.submitted`).
2. Decision: investor only, milestone `submitted`; reject requires reason 10–1000 chars → `rejected` (founder may resubmit); approve → `approved` then release.
3. Escalation: `submitted` past `review_deadline_at` → `escalated` and admins notified; admin approves or rejects with the same rules.
4. Payout: create provider transfer from platform to founder's `PayoutAccount` for `net`, idempotency key `payout:{release_id}`; post `founder_payable −net / provider_clearing +net` on success; failure → `failed`, one automatic retry after 5 minutes, then a `MoneyRetryRequest` for Admin confirmation (D-17). Payouts wait while a `PayoutHold(scope=release_payout)` is active, the founder is suspended, or a release dispute is open. Founder without an active payout account: release posts to founder_payable and payout waits until onboarding completes.
5. Reminders: milestone due −3 d to founder; overdue (now > due_at and not released) → `milestone.overdue` to founder and investor, and the contract is flagged `has_overdue_milestone=true` in detail responses.
6. Statement: funded (Σ payments in), held payment balance, released gross, fees, net paid out, refunded, distributions (DIST adds), all derived from postings.
7. Dispute subjects: `milestone` (window 14 days from the decision) and `release` (14 days from the release); both freeze through CNTR (`dispute_raised`) and hold a not-yet-sent payout of that release.
8. `milestones.apply_outcome(milestone, outcome, amounts, dispute, actor)`: full_release / partial_release (sets `released_amount`, status `partially_released`, rest stays attached and resubmittable) / refund (`refunded`) / extension (new `due_at` through `MilestoneExtension`); money moves use a dispute-bound authorization.
9. Milestones are created from `terms_snapshot.milestones` when the contract enters AWAITING_FUNDING; Σ release_amount = investment_amount (gross) is re-validated (mismatch → admin alert).
10. Release (one DB transaction, idempotent by milestone): issue and consume the release authorization; post `held_payments −release_amount`, `founder_payable +(release_amount − founder_fee)`, `platform_fees +founder_fee` (`fees.founder_fee`, rate from `terms_snapshot.fees`, half up); then `transfer_to_connected_account` with the contract's `transfer_group` and a manual payout. Held balance is exactly 0 after the last release. Transition `milestone_approved` (ACTIVE self).
11. Payout-account change: when a founder changes the payout bank account, `PayoutAccountChange` is recorded, releases and payouts to that founder are held `payout_change_hold_hours` (72), investors on the founder's active contracts are notified, and the change is audited (ids only).

## 8. Draft public interface

Routes are under `/api/v1` unless they start with `/health`, `/internal`, `/ws` or `/v1` (AI service). Conventions are in `02-implementer-instructions.md`.

- `GET /contracts/{id}/milestones`, `POST /milestones/{id}/submit {text, document_ids[]}`, `POST /milestones/{id}/approve`, `POST /milestones/{id}/reject {reason}`
- `GET /admin/milestones/escalated`, `POST /admin/milestones/{id}/decision {decision, reason?}`
- `POST /payouts/onboarding` → `{onboarding_url}`, `GET /payouts/account`, `GET /payouts?cursor=`
- `GET /contracts/{id}/statement`
- Events: `milestone.submitted`, `milestone.approved`, `milestone.rejected`, `milestone.escalated`, `milestone.due`, `milestone.overdue`, `release.completed`, `payout.sent`, `payout.failed`
- Python: `milestones.apply_outcome(...)`

## 9. Acceptance criteria

- [ ] Double approval clicks or duplicate tasks never release twice (concurrency test).
- [ ] A dispute or non-ACTIVE state blocks release.
- [ ] Statement numbers equal sums over postings.
- [ ] A second payout failure creates exactly one `MoneyRetryRequest` and no third automatic attempt.
- [ ] After all releases the held balance is exactly 0 and the founder fees total exactly 1% of the investment (rounded per release).
- [ ] A payout-account change holds that founder's releases for 72 hours and notifies the investors.

## 10. Assumptions that apply

See `00-overview.md` §3: A-23, A-09, A-28. Rules in this file marked "(A)" are module-level assumptions filling a gap in the spec.
