# Module: Milestones, Releases & Founder Payouts (MILE)

## 0. Instructions to the Implementer
All features of this module are implemented and tested. Do not add features. Your job: run end-to-end pipeline checks across the features, finalise the architecture file, and write the module report.
Before starting, confirm every backend feature in `progress.md` is ✅ **and** the MILE test README row is ✅ with its gate met (MILE-T01 … MILE-T73 passing). MILE-F09 is the frontend engineer's and is not checked. If anything is missing, stop and report.
The module's tests live in `tests/README.md` (A-33). This file adds only the cross-feature pipeline checks in Section 4.

## 1. Module Overview
MILE turns the signed contract's milestone schedule into deliverables the founder submits and the investor (or, after 7 days, an Admin) approves, and pays the founder for each approved milestone: a single-use CNTR release authorization consumed in the same transaction as the ledger release, the 1% founder fee, a transfer from the contract's financial account to the startup's connected account and a manual payout, each provider step retried once before an Admin confirms. It also keeps founders on schedule (reminders, overdue flags), completes contracts, gives both parties a ledger-derived statement, settles milestone and release disputes for ADMN, and holds payouts for 72 hours after a payout bank-account change.

### Final public interface
- **HTTP (`/api/v1`)**: `GET /contracts/{id}/milestones`, `POST /milestones/{id}/submit|approve|reject`, `GET /admin/milestones/escalated`, `POST /admin/milestones/{id}/decision`, `POST /payouts/onboarding`, `GET /payouts/account`, `GET /payouts`, `GET /admin/payouts`, `GET /contracts/{id}/statement`; contract detail field `has_overdue_milestone`.
- **Python**: `milestones.apply_outcome(...)`, `releases.request_release`, `payouts.blockers/register_blocker`, `statements.build`, `completion.evaluate`, `holds.active_hold_until`.
- **Beat**: `milestones.escalate_reviews` (15 min), `milestones.process_pending_releases` (15 min), `milestones.process_reminders` (hourly), `milestones.evaluate_completions` (daily 00:30 UTC). **Commands**: `escalate_milestone_reviews`, `process_pending_releases`, `process_milestone_reminders`, `evaluate_completions`.
- **Events**: `milestones.created`, `milestone.submitted|approved|rejected|escalated|due|overdue`, `release.completed`, `payout.sent|failed`, `payout_account.activated|bank_changed`.
- **Provider webhooks handled**: `account.*`, `payout.*`.

### How other modules consume it
DIST pays investors and reads the statement and payout accounts (`PayoutAccount`, `statements.build`); DASH and ASST read milestones, releases and statements; MKT reuses payout accounts for sellers; ADMN lists escalated milestones, confirms `MoneyRetryRequest(payout|dispute_apply)` and calls `milestones.apply_outcome` when a dispute decision is applied; MOB uses the same endpoints.

## 2. Feature Index

| Order | ID | Feature | Prompt file |
|---|---|---|---|
| 1 | MILE-F01 | Milestones from the signed contract | [features/MILE-F01-milestones-from-the-signed-contract.prompt.md](../features/MILE-F01-milestones-from-the-signed-contract.prompt.md) |
| 2 | MILE-F02 | Milestone evidence submission | [features/MILE-F02-milestone-evidence-submission.prompt.md](../features/MILE-F02-milestone-evidence-submission.prompt.md) |
| 3 | MILE-F03 | Approval, rejection and escalation | [features/MILE-F03-approval-rejection-and-escalation.prompt.md](../features/MILE-F03-approval-rejection-and-escalation.prompt.md) |
| 4 | MILE-F04 | Founder payout onboarding | [features/MILE-F04-founder-payout-onboarding.prompt.md](../features/MILE-F04-founder-payout-onboarding.prompt.md) |
| 5 | MILE-F05 | Release execution with authorization | [features/MILE-F05-release-execution-with-authorization.prompt.md](../features/MILE-F05-release-execution-with-authorization.prompt.md) |
| 6 | MILE-F06 | Milestone reminders and overdue flags | [features/MILE-F06-milestone-reminders-and-overdue-flags.prompt.md](../features/MILE-F06-milestone-reminders-and-overdue-flags.prompt.md) |
| 7 | MILE-F07 | Contract completion | [features/MILE-F07-contract-completion.prompt.md](../features/MILE-F07-contract-completion.prompt.md) |
| 8 | MILE-F08 | Contract statement | [features/MILE-F08-contract-statement.prompt.md](../features/MILE-F08-contract-statement.prompt.md) |
| — | MILE-F09 | Web milestones panel and statement (FE) | frontend engineer |
| 9 | MILE-F10 | Milestone and release dispute subjects and outcomes | [features/MILE-F10-milestone-and-release-dispute-subjects-and-outcomes.prompt.md](../features/MILE-F10-milestone-and-release-dispute-subjects-and-outcomes.prompt.md) |
| 10 | MILE-F11 | Payout account changes and release hold | [features/MILE-F11-payout-account-changes-and-release-hold.prompt.md](../features/MILE-F11-payout-account-changes-and-release-hold.prompt.md) |
| — | Tests | MILE test README | [tests/README.md](../tests/README.md) |

## 3. Final Architecture
Update `architecture/mile-module.md` so every backend node is ✅ and matches the code, then copy its component, ER and release-flow diagrams here.

Copied from `architecture/mile-module.md` on 2026-12-11; every backend node is ✅ and matches the code.

### Component diagram (as built)

```mermaid
flowchart TB
  subgraph EARLIER["Built earlier"]
    PLAT[PLAT events, audit, files, notify, settings]
    AUTH[AUTH permissions]
    ONBD[ONBD eligibility]
    CNTR[CNTR state machine, release authorizations, disputes registry]
    FUND[FUND ledger, held payment, fees, retries, provider]
  end
  subgraph MILE["crowdraise.milestones"]
    F01[F01 milestones from snapshot ✅]
    F02[F02 evidence submission ✅]
    F03[F03 approve, reject, escalate ✅]
    F04[F04 payout onboarding ✅]
    F05[F05 release execution ✅]
    F06[F06 reminders + overdue ✅]
    F07[F07 contract completion ✅]
    F08[F08 contract statement ✅]
    F10[F10 dispute subjects + apply_outcome ✅]
    F11[F11 payout account change hold ✅]
  end
  WEB[F09 web panel - frontend engineer]
  ADMN[ADMN dispute decisions, money retries]
  DIST[DIST distributions]
  CNTR -- contract.state_changed AWAITING_FUNDING --> F01
  F01 --> F02
  PLAT -- files --> F02
  F02 --> F03
  F03 -- milestone.approved --> F05
  FUND --> F04
  ONBD --> F04
  F04 --> F05
  F05 -- issue/consume authorization, milestone_approved --> CNTR
  F05 -- ledger.post, provider transfer/payout --> FUND
  F05 --> F06
  F05 --> F07
  F07 -- completed --> CNTR
  F07 --> F08
  F05 --> F10
  F10 -- register_subject --> CNTR
  F10 --> F11
  F11 -- payout blocker --> F05
  ADMN -. apply_outcome .-> F10
  F04 --> DIST
  F08 --> DIST
  WEB -.REST.-> F03
  WEB -.REST.-> F08
```

### Data model (as built)

```mermaid
erDiagram
  CONTRACT ||--o{ MILESTONE : schedules
  MILESTONE ||--o{ MILESTONE_EXTENSION : "due date moved by"
  MILESTONE ||--o{ RELEASE : "released by (one normal, more by disputes)"
  RELEASE ||--o| PAYOUT : "paid out"
  USER ||--o| PAYOUT_ACCOUNT : "receives into"
  USER ||--o{ PAYOUT_ACCOUNT_CHANGE : "bank changes"
  RELEASE }o--|| RELEASE_AUTHORIZATION : consumes
  RELEASE }o--o| JOURNAL_ENTRY : "posted as"
  PAYOUT }o--o| JOURNAL_ENTRY : "posted as"
  CONTRACT ||--o| STATEMENT_SNAPSHOT : "final statement"
  DISPUTE ||--o| OUTCOME_APPLICATION : "applied once"
  MILESTONE {
    uuid id PK
    int seq
    string title
    bigint release_amount_minor
    bigint released_amount_minor
    bigint refunded_amount_minor
    string currency
    datetime due_at
    string status "pending|submitted|approved|rejected|escalated|released|partially_released|refunded"
    json evidence
    datetime review_deadline_at
    datetime decided_at
    string decision_reason
    datetime due_reminded_at
    datetime overdue_flagged_at
  }
  RELEASE {
    uuid id PK
    bigint gross_minor
    bigint fee_minor
    bigint net_minor
    string status "pending|posted|transferred|paid_out|failed|reversed"
    string waiting_reason
    uuid authorization_id
    uuid dispute_id
    string transfer_ref
    string fee_move_ref
  }
  PAYOUT {
    uuid id PK
    bigint amount_minor
    string status "pending|sent|paid|failed|reversed"
    string waiting_reason
    string provider_ref
    string idempotency_key UK
  }
  PAYOUT_ACCOUNT {
    uuid id PK
    string provider_account_id UK
    string status "pending|active|restricted"
    string bank_last4
    string external_account_ref
    datetime last_link_at
  }
  PAYOUT_ACCOUNT_CHANGE {
    uuid id PK
    string old_account_ref
    string new_account_ref
    datetime release_hold_until
    json notified_investors
    string source
    datetime released_notified_at
  }
```

### Release flow (as built)

```mermaid
sequenceDiagram
  participant I as Investor / Admin
  participant M as milestones
  participant C as CNTR
  participant L as ledger
  participant P as provider
  I->>M: approve (Idempotency-Key)
  M-->>M: milestone approved, event milestone.approved
  M-->>M: release blockers (funds moved, hold after a bank change) or wait pending
  M->>C: issue_release_authorization(contract, milestone, gross)
  Note over M,L: one DB transaction
  M->>C: consume_release_authorization(token)
  M->>L: release entry (held −gross, founder_payable +net, platform_fees +fee)
  M->>C: transition milestone_approved (ACTIVE→ACTIVE)
  M->>P: transfer net to connected account
  M->>P: move fee to platform balance
  M->>P: create_payout(net) unless blocked (no active account, suspended, release dispute, change hold)
  P-->>M: payout.paid webhook
  M->>L: payout entry (founder_payable −net, provider_clearing +net)
```

## 4. Full-Pipeline Checks
Write as `apps/core/crowdraise/milestones/tests/test_mile_pipeline.py` (real Postgres, Redis, `drain()`, fake provider, the README fixtures).

| ID | Journey | Expected |
|---|---|---|
| P01 | $100,000.00 contract, two milestones: sign → fund → ACTIVE → onboard → submit → approve → release → payout paid, twice → term end → COMPLETED | investor charged 101,000.00 + cost; founder receives 99,000.00 in payouts; founder fees 1,000.00; held balance 0; financial account 0; statement final and equal to ledger sums; every notification once |
| P02 | Reject, resubmit, silent investor → escalation → Admin approves | one release; admin audit with reason |
| P03 | Release blocked three ways in a row: funds not moved, no payout account, bank change hold | each clears by its own event or the sweep; one release and one payout in the end |
| P04 | Duplicate clicks, replayed `milestone.approved` events, concurrent sweeps | one release per milestone, one payout, ledger balanced |
| P05 | Milestone dispute → partial release → resubmission → approval → completion | Σ released + Σ refunded = investment; held 0; COMPLETED |
| P06 | Release dispute before payout → refund outcome; contract continues; remaining milestone released | reversal entries, refund row, held never negative; completion afterwards |
| P07 | Provider failures: transfer once, payout twice, Admin confirms | one `MoneyRetryRequest`, no third automatic attempt, money moved once |
| P08 | Wording and privacy sweep | no "escrow"/"custody" in responses, notifications, OpenAPI; no names, emails, bank numbers or `bank_last4` in audit rows, outbox payloads or logs; investor notices never show bank data |
| P09 | OpenAPI contract | schema validates; MILE operations match the frontend spec's milestones/payouts/statement API (differences reported) |
| P10 | Regression | `make test` passes for PLAT, AUTH, ONBD, PITCH, POC, MATCH, CNTR, FUND and MILE |

## 5. Implementation Steps
1. Write the pipeline checks, reusing the README fixtures.
2. Run them. For each failure find the real defect, fix it in the owning feature in the smallest way, and add a regression test beside the README tests (ID `MILE-T7x`).
3. Re-run until the pipeline checks and the full suite are green; `manage.py ledger_check` exits 0.
4. Update `architecture/mile-module.md` (everything ✅), `progress.md` (module row ✅) and fill the report below.

## 6. Definition of Done
- [x] P01–P10 written and passing; full backend suite green apart from environment-only failures
- [x] `architecture/mile-module.md` all ✅ and matching the code
- [x] `progress.md`: every backend row, the test row and the module row ✅
- [x] MILE-A1 … MILE-A16 reviewed and still accurate; the ones marked (owner) confirmed or flagged to the project owner (A2, A5, A12 flagged below)
- [x] No TODOs, hard-coded secrets or skipped tests left behind

## 7. Module Report (left blank; the Implementer fills this in)
- Final architecture and ER diagrams as built
- Commands run and real results (`make test`, `make lint`, `ledger_check`, pipeline file)
- Defects found and how they were fixed
- Deviations and open assumptions; notes for DIST, DASH, ASST, MKT, ADMN, MOB and the frontend engineer
- Known limitations and follow-ups

### Filled in after the run (2026-12-11)

**Final architecture and ER diagrams as built:** Section 3 above, copied from `architecture/mile-module.md`. Every backend node there is ✅ and matches the code. The ER diagram now also shows `refunded_amount_minor` (F10), `PayoutAccount.last_link_at` and `PayoutAccountChange.source` / `released_notified_at` (F11).

**Commands run and real results**
- Pipeline file `milestones/tests/test_mile_pipeline.py`: `9 passed` (P01–P09), three runs in a row.
- MILE test README (MILE-T01 … T73): `80 passed`.
- Whole backend suite (P10, `make test` equivalent in the Linux test runner): `11 failed, 1357 passed, 1 skipped, 18 errors in 1559.84s`.
  - 10 failed and all 18 errors are on the known environment-only list (ClamAV not reachable, argon2/timing limits, AI-service and real-time setup errors, CNTR pipeline p01_p05_t40 / p03_p08). PLAT, AUTH, ONBD, PITCH, POC, MATCH, CNTR and FUND have no new failures.
  - The 11th was P08 itself: its "no bank digits" check matched `4321` inside a log timestamp. The check now ignores digits embedded in timestamps, durations, uuids and task ids, and P08 passed three times after the change.
  - Two earlier attempts at this run were cut short when Docker Desktop crashed (Postgres was still recovering on the second); they are not counted.
- `make lint` equivalent on `crowdraise/milestones`: ruff check and ruff format clean; mypy `Success: no issues found in 47 source files`.
- `ledger_check`: every MILE test and pipeline check ends with it through `fund_env` ("ok: every entry balances"). The curl smoke run (tests README §10) ended with `USD: entries=5 postings=14 sum_minor=0 / ok: every entry balances`, exit 0.

**Pipeline checks as built**
- P01: a $100,000.00 contract with two $50,000.00 milestones, each released and paid out, then COMPLETED. The investor was charged 10,100,000 + 500 cost; the founder's payouts total 9,900,000; founder fees 100,000; held balance 0; the fake financial account 0. The final statement equals raw SQL sums over postings, and each notification arrives once.
- P02: reject → resubmit → 7 days of silence → escalation → admin approves. One release; the audit row carries the admin and the reason.
- P03: the same release waits three ways in a row. Block 1 is `funds_not_moved`, cleared by the Admin confirm plus the sweep. Block 2 is `no_active_payout_account` (the account is restricted), cleared by the account coming back. Block 3 is the change hold: the account came back with a new bank account, so the payout waits on `payout_account_change_hold` and is sent by the sweep after the hold. One release and one payout, one payout key.
- P04 (`transaction=True`): duplicate approve clicks (same key replays; another key gets 409), three replayed `milestone.approved` events, and six concurrent `process_pending` sweeps after a hold is cleared. Result: one release and one payout per milestone, held 0, financial account 0.
- P05: milestone dispute → partial release of 2,000,000 → resubmission → approval → milestone 2 → COMPLETED. Σ released + Σ refunded = 10,000,000; held 0.
- P06: release dispute before the payout → refund outcome. Transfer reversed, ledger reversal, refund row, held never negative. The contract goes on; milestone 2 released and paid; COMPLETED.
- P07: transfer fails once (the automatic retry succeeds with the same key); payout creation fails twice, giving one `MoneyRetryRequest(payout)` and no third automatic attempt. The Admin confirm sends it; the money moved once.
- P08: no "escrow"/"custody" in responses, notifications or the OpenAPI schema. No emails, names, bank digits, `bank_last4`, routing or account numbers in MILE audit rows, outbox payloads or logs. Investor notices never show bank data.
- P09: the schema validates; every MILE operation in §1 is present. `Idempotency-Key` is required on submit/approve/reject/onboarding/admin decision; list responses are `{results, next_cursor}`; the approve error codes are documented; `has_overdue_milestone`, `payout_hold_until` and `hold_until` are in the schemas. The frontend spec is not in this repository; per A-31 the OpenAPI schema is the frontend's contract, so no differences could be compared beyond it.

**Defects found and how they were fixed**
- From the test README run (details in `tests/README.md` §10): F03 admin 403 code in OpenAPI; F03 admin reason missing from the audit row; F05 payout resend count reset after a bank refusal; F06 due reminder dropped after an F10 extension.
- From the pipeline checks: none in MILE code. Three assertions in my first draft of the file were wrong and were corrected: P02 counted two real submissions as a duplicate; P07 read a fake collection that doesn't exist; P04 expected one provider call per release where the spec asks for money moved once.

**Deviations and open assumptions**
- Owner assumptions still open: **MILE-A2** (milestones created at AWAITING_FUNDING), **MILE-A5** (three provider steps per release: net transfer, fee move, manual payout) and **MILE-A12** (a release dispute can refund only before the payout is sent). Flagged to the project owner.
- A1 … A16 were reviewed against the code and are still accurate.
- The test deviations are listed in `tests/README.md` §10 (ADMN stand-ins, the CNTR suspension hold in T35, FUND helper limits).

**Notes for other modules**
- DIST: reuse `PayoutAccount` and `payouts.blockers`; `statements.build(contract)` already reports `distributions_minor` from `distribution_clearing`.
- DASH / ASST: read milestones, releases and statements through the endpoints or `statements.build`. `has_overdue_milestone` is on the contract detail.
- MKT: reuse `payouts.start_onboarding` / `PayoutAccount` for sellers; the change hold (F11) applies per user.
- ADMN: list escalated milestones and decide through `POST /admin/milestones/{id}/decision`. Confirm `MoneyRetryRequest(payout|dispute_apply)` through FUND's `retries.confirm`. To apply a dispute decision, set the dispute to `applying` with its outcome, then call `milestones.apply_outcome(...)`. It is idempotent and raises `OutcomePending` (503) while a provider step waits.
- MOB and the frontend engineer: same endpoints; watch `payout_hold_until` on milestone rows and `hold_until` on the payout account.

**Known limitations and follow-ups**
- When sweeps race on the same posted release, each may call the provider. Every call carries the release's own idempotency key, so the processor moves the money once (P04), but provider call counts can exceed one.
- The Docker Desktop VM's clock can step backwards on this machine; a test that compares a server time with a later test time may then fail once (seen in MILE-T05 / T55 runs). Tests compare stored times with each other where they can.
