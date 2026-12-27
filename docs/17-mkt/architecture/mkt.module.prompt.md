# Module: Agentic Marketplace (MKT)

## 0. Instructions to the Implementer
All features of this module are implemented and tested. Do not add features. Your job: run end-to-end pipeline checks across the features, finalise the architecture file, and write the module report.
Before starting, confirm every backend feature in `progress.md` is ✅ **and** the MKT test README row is ✅ with its gate met (MKT-T01 … MKT-T98 passing). MKT-F11 and MKT-F12 are the frontend engineer's and are not checked. If anything is missing, stop and report.
The module's tests live in `tests/README.md` (A-33). This file adds only the cross-feature pipeline checks in Section 4.

## 1. Module Overview
MKT lets verified engineers sell AI agents. An Admin reviews each version. Buyers pay through the payment provider, then download a package or run a hosted agent in a closed runner. Prepaid credits pay for successful runs. Sellers receive 90% in weekly payouts. Unused purchases can be refunded within 14 days, and a buyer can dispute a purchase. During the pilot everything is free, with quotas.

### Final public interface
- **HTTP (`/api/v1/marketplace`)**: `listings`, `listings/{id}`, `listings/{id}/buy`, `listings/{id}/reviews`, `reviews/{id}`, `seller/listings…`, `seller/earnings`, `purchases`, `purchases/{id}/download|runs|refund`, `runs/{id}`, `credits`, `credits/history`, `credits/top-up`.
- **Admin**: `GET /admin/marketplace/listings`, `GET /admin/marketplace/listings/{id}`, `POST /admin/marketplace/listings/{id}/decision`.
- **Python**: `services.decide`, `services.counts`, `credits.available/reserve/capture/cancel`, `refunds.refund_purchase`, `marketplace.decide_purchase_dispute`, `marketplace.hide_review/restore_review/review_for_report`.
- **AI service**: `POST /v1/graphs/marketplace-agent`, task `marketplace_agent_run`.
- **Events**: `marketplace.listing_decision`, `purchase.completed`, `purchase.refunded`, `run.completed`, `run.failed`.
- **Beat**: `marketplace.expire_pending`, `marketplace.pay_sellers`.

### How other modules consume it
POC spends credits through the registered spender. ADMN-F04 and F05 report and hide reviews, ADMN-F06 to F08 handle purchase disputes, ADMN-F13 lists purchases, refunds and listings, ADMN-F14 confirms retries for `seller_payout` and `marketplace_refund`.

## 2. Feature Index

| Order | ID | Feature | Prompt file |
|---|---|---|---|
| 1 | MKT-F01 | Seller listings and agent definitions | [features/MKT-F01-seller-listings-and-agent-definitions.prompt.md](../features/MKT-F01-seller-listings-and-agent-definitions.prompt.md) |
| 2 | MKT-F02 | Admin listing review and moderation | [features/MKT-F02-admin-listing-review-and-moderation.prompt.md](../features/MKT-F02-admin-listing-review-and-moderation.prompt.md) |
| 3 | MKT-F03 | Browse, search, filter and detail | [features/MKT-F03-browse-search-filter-and-detail.prompt.md](../features/MKT-F03-browse-search-filter-and-detail.prompt.md) |
| 4 | MKT-F04 | Purchase and My agents | [features/MKT-F04-purchase-and-my-agents.prompt.md](../features/MKT-F04-purchase-and-my-agents.prompt.md) |
| 5 | MKT-F05 | Portable delivery | [features/MKT-F05-portable-delivery.prompt.md](../features/MKT-F05-portable-delivery.prompt.md) |
| 6 | MKT-F06 | Prepaid credits | [features/MKT-F06-prepaid-credits.prompt.md](../features/MKT-F06-prepaid-credits.prompt.md) |
| 7 | MKT-F07 | Hosted agent runs and per-run fees | [features/MKT-F07-hosted-agent-runs-and-per-run-fees.prompt.md](../features/MKT-F07-hosted-agent-runs-and-per-run-fees.prompt.md) |
| 8 | MKT-F08 | Reviews | [features/MKT-F08-reviews.prompt.md](../features/MKT-F08-reviews.prompt.md) |
| 9 | MKT-F09 | Seller earnings and payouts | [features/MKT-F09-seller-earnings-and-payouts.prompt.md](../features/MKT-F09-seller-earnings-and-payouts.prompt.md) |
| 10 | MKT-F10 | Marketplace refunds | [features/MKT-F10-marketplace-refunds.prompt.md](../features/MKT-F10-marketplace-refunds.prompt.md) |
| — | MKT-F11 | Web marketplace and buyer screens (FE) | frontend engineer |
| — | MKT-F12 | Web seller console and admin review (FE) | frontend engineer |
| 11 | MKT-F13 | Purchase disputes and review moderation hooks | [features/MKT-F13-purchase-disputes-and-review-moderation-hooks.prompt.md](../features/MKT-F13-purchase-disputes-and-review-moderation-hooks.prompt.md) |
| — | Tests | MKT test README | [tests/README.md](../tests/README.md) |

## 3. Final Architecture
Update `architecture/mkt-module.md` so every backend node is ✅ and matches the code, then copy its component and ER diagrams here.

```mermaid
sequenceDiagram
  participant S as Seller
  participant A as Admin
  participant B as Buyer
  participant M as marketplace
  participant L as ledger
  S->>M: listing, submit
  A->>M: approve version
  B->>M: buy
  M->>L: payable + fee (after webhook)
  B->>M: run
  M->>M: reserve credits, run in the closed runner
  M->>L: charge on success
  M->>L: weekly seller payout
```

## 4. Full-Pipeline Checks
Write as `apps/core/crowdraise/marketplace/tests/test_mkt_pipeline.py` (real Postgres, Redis, `drain()`, fake provider, scripted model, the README fixtures).

| ID | Journey | Expected |
|---|---|---|
| P01 | List → review → buy → top up → run → review → weekly payout | every balance equals its postings; seller gets 90% |
| P02 | Portable: buy → download → refund refused → dispute → Admin refund | refunded once; access ended; hold gone |
| P03 | Pilot: buy, run to the monthly limit, switch charging on, run again | free, then 429, then a charged run |
| P04 | Seller edits a published listing while buyers run it | old buyers keep the old version; new buyers get the approved one |
| P05 | Refund after the seller was paid, then new sales | debt covered before the next payout |
| P06 | Failures of model, provider and worker in one journey | no wrong charge, no lost reservation, one request per failed money step |
| P07 | Hostile listing and hostile input | catalogue and limits hold; seller prompt private |
| P08 | PoC AI edit paid by credits beside a marketplace run | one balance, never overspent |
| P09 | Nightly reconciliation after P01 to P06 | `ok` |
| P10 | Privacy, OpenAPI and regression | clean logs; schema validates; the whole suite passes |

## 5. Implementation Steps
1. Write the pipeline checks, reusing the README fixtures.
2. Run them. For each failure find the real defect, fix it in the owning feature in the smallest way, and add a regression test beside the README tests (next free `MKT-T` number).
3. Re-run until the pipeline checks and the full suite are green; `manage.py ledger_check` and `manage.py reconcile` exit 0.
4. Update `architecture/mkt-module.md`, `progress.md` (module row ✅) and fill the report below.

## 6. Definition of Done
- [ ] P01–P10 written and passing; full backend suite green apart from listed environment-only failures
- [ ] `architecture/mkt-module.md` all ✅ and matching the code; changes to MILE, CNTR and the ledger recorded in their architecture files
- [ ] `progress.md`: every backend row, the test row and the module row ✅
- [ ] MKT-A1 … MKT-A32 reviewed; MKT-Q1 … MKT-Q5 answered or raised with the project owner
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 7. Module Report (left blank; the Implementer fills this in)
- Final architecture and ER diagrams as built
- Commands run and real results
- Defects found and how they were fixed
- Deviations and open questions; notes for ADMN and the frontend engineer
- Known limitations and follow-ups
