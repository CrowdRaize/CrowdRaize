# Module: P&L Reporting & Investor Distributions (DIST)

## 0. Instructions to the Implementer
All features of this module are implemented and tested. Do not add features. Your job: run end-to-end pipeline checks across the features, finalise the architecture file, and write the module report.
Before starting, confirm every backend feature in `progress.md` is ✅ **and** the DIST test README row is ✅ with its gate met (DIST-T01 … DIST-T78 passing). DIST-F08 is the frontend engineer's and is not checked. If anything is missing, stop and report.
The module's tests live in `tests/README.md` (A-33). This file adds only the cross-feature pipeline checks in Section 4.

## 1. Module Overview
DIST takes a founder's P&L report, works out exactly what each investor is owed under their signed contract, collects the total from the founder by ACH and pays every investor once. Suspicious or challenged amounts wait for an Admin while the rest is paid. A nightly job checks the ledger against the payment provider.

### Final public interface
- **HTTP (`/api/v1`)**: `POST|GET /startups/{id}/pnl`, `GET /pnl/{id}`, `POST /admin/pnl/{id}/decision`, `GET /distributions`, `GET /distributions/{id}`, `POST /distributions/{id}/approve`, `POST /distributions/{id}/funding-link`, `POST /distributions/{id}/allocations/{aid}/challenge`, `POST /ledger/equity/{mode}`, `GET /admin/reconciliation`; investors may use `/payouts/onboarding` and `/payouts/account`.
- **Python**: `calculator.allocate/split_exact`, `entitlements.for_startup`, `services.compute`, `payout_holds.create/release/correct/active_for/list_holds`, `reconcile.run`.
- **Shared extensions**: `retries.register_executor(..., ref_types=)`, `refunds.register_refund_owner`, provider `transfer_from_platform` and `platform_balance`, `payouts.ensure_for_source`.
- **Events**: `pnl.submitted|accepted`, `distribution.computed|funded|completed`, `payout.held|released|corrected`, `reconciliation.mismatch`.
- **Beat**: `distributions.process_pnl_reminders`, `distributions.funding_reminders`, `distributions.run_pending`, `distributions.reconcile`. **Command**: `reconcile`.

### How other modules consume it
DASH reads `Distribution` and `DistributionAllocation`. ASST-F01 reads accepted P&L reports. MKT-F09 pays sellers with `transfer_from_platform`, `Payout.source` and ref-type retries. ADMN-F08 applies `payout` dispute decisions and ADMN-F11 reviews holds through `payout_holds`. MOB shows distributions.

## 2. Feature Index

| Order | ID | Feature | Prompt file |
|---|---|---|---|
| 1 | DIST-F01 | P&L report submission and reminders | [features/DIST-F01-p-l-report-submission-and-reminders.prompt.md](../features/DIST-F01-p-l-report-submission-and-reminders.prompt.md) |
| 2 | DIST-F02 | Equity and distribution calculator | [features/DIST-F02-equity-and-distribution-calculator.prompt.md](../features/DIST-F02-equity-and-distribution-calculator.prompt.md) |
| 3 | DIST-F03 | Distribution computation | [features/DIST-F03-distribution-computation.prompt.md](../features/DIST-F03-distribution-computation.prompt.md) |
| 4 | DIST-F04 | P&L consistency checks, challenges and payout holds | [features/DIST-F04-p-l-consistency-checks-challenges-and-payout-holds.prompt.md](../features/DIST-F04-p-l-consistency-checks-challenges-and-payout-holds.prompt.md) |
| 5 | DIST-F05 | Distribution approval and founder funding | [features/DIST-F05-distribution-approval-and-founder-funding.prompt.md](../features/DIST-F05-distribution-approval-and-founder-funding.prompt.md) |
| 6 | DIST-F06 | Batch transfers and completion | [features/DIST-F06-batch-transfers-and-completion.prompt.md](../features/DIST-F06-batch-transfers-and-completion.prompt.md) |
| 7 | DIST-F07 | Daily reconciliation | [features/DIST-F07-daily-reconciliation.prompt.md](../features/DIST-F07-daily-reconciliation.prompt.md) |
| — | DIST-F08 | Web P&L, distributions and equity calculator (FE) | frontend engineer |
| — | Tests | DIST test README | [tests/README.md](../tests/README.md) |

## 3. Final Architecture
Update `architecture/dist-module.md` so every backend node is ✅ and matches the code, then copy its component and ER diagrams here. The money path to confirm:

```mermaid
sequenceDiagram
  participant F as Founder
  participant D as distributions
  participant P as provider
  participant L as ledger
  participant C as CNTR
  F->>D: P&L report
  D->>D: checks, compute, holds
  F->>D: approve
  D->>P: ACH payment request
  P-->>D: payment verified
  D->>L: distribution_in per allocation
  loop each allocation that is not held
    D->>P: transfer_from_platform
    D->>L: transfer_out
    D->>P: bank payout
  end
  D->>C: distribution_completed
  D-->>F: distribution.completed
```

## 4. Full-Pipeline Checks
Write as `apps/core/crowdraise/distributions/tests/test_dist_pipeline.py` (real Postgres, Redis, `drain()`, fake provider, the README fixtures).

| ID | Journey | Expected |
|---|---|---|
| P01 | Negotiate, sign and fund a revenue-share contract → report → compute → approve → pay → batch → bank payouts paid | investor receives exactly revenue × share; contract statement shows it; clearing 0 |
| P02 | Three equity investors, a loss quarter, then two profit quarters | carry used once; every total exact |
| P03 | Flagged report; Admin releases one hold, corrects another, leaves the third | first two paid (the second at the corrected amount), third held; distribution completed; difference refunded |
| P04 | One provider failure, one double failure, one lost response | each investor paid once; one admin request |
| P05 | Duplicate clicks, replayed webhooks and events, concurrent batches | no second entry or transfer |
| P06 | A contract disputed between compute and send | the investor's allocation follows A20; others unaffected |
| P07 | FUND and MILE retry kinds still work beside DIST's | each executor gets its own ref types |
| P08 | Nightly reconciliation after P01 to P06 | `ok` |
| P09 | Wording and privacy sweep | no "escrow" or "custody"; no figures, names or bank data in logs, audit or outbox |
| P10 | OpenAPI and regression | schema validates; the whole suite passes |

## 5. Implementation Steps
1. Write the pipeline checks, reusing the README fixtures.
2. Run them. For each failure find the real defect, fix it in the owning feature in the smallest way, and add a regression test beside the README tests (next free `DIST-T` number).
3. Re-run until the pipeline checks and the full suite are green; `manage.py ledger_check` and `manage.py reconcile` exit 0.
4. Update `architecture/dist-module.md`, `progress.md` (module row ✅) and fill the report below.

## 6. Definition of Done
- [ ] P01–P10 written and passing; full backend suite green apart from listed environment-only failures
- [ ] `architecture/dist-module.md` all ✅ and matching the code; changes to FUND and MILE recorded in their architecture files
- [ ] `progress.md`: every backend row, the test row and the module row ✅
- [ ] DIST-A1 … DIST-A25 reviewed; DIST-Q1 … DIST-Q5 answered or raised with the project owner
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 7. Module Report (left blank; the Implementer fills this in)
- Final architecture and ER diagrams as built
- Commands run and real results
- Defects found and how they were fixed
- Deviations and open questions; notes for DASH, ASST, MKT, ADMN, MOB and the frontend engineer
- Known limitations and follow-ups
