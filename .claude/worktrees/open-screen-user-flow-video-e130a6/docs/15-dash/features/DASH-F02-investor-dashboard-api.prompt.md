# DASH-F02: Investor dashboard API

Module: DASH (Founder & Investor Dashboards and Workspace Sync)   Order: 2 of 6   Size: M
Depends on: DASH-F01   Unlocks: DASH-F05

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/dash-module.md` (DASH-A2 to A5, A18, metric definitions) and the Implementation Report of DASH-F01 (`money.contract_money`, `readers`, `deadlines`, `hooks`, `cache`). Reuse them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All DASH tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Give an investor one endpoint that shows what they have put in, what is held, what has been released to founders, what they paid in platform fees, what has come back as distributions and the resulting ROI, plus how many deals are open and how healthy their startups look (spec M9 item 3, FR9.2.2, UIFR8.1; module rules 3, 4, 11). Each investment card shows the investor's own money breakdown, so the web app can show the amount invested per startup without arithmetic.

## 2. Context From Earlier Work
- DASH-F01: `money.contract_money(contract_ids) -> {contract_id: ContractMoney}`, `readers.*`, `deadlines.current_milestone/next_deadline`, `hooks` (this feature adds the indicator hook), `cache.get_or_build(role, user_id, builder)`, `constants`, the `dashboards` app and URL module.
- DIST: `DistributionAllocation(distribution, contract, investor, amount_minor, status)`, `Distribution(currency, completed_at, status)`; only allocations with status `sent` count as returns.
- NEGO: `Deal.status`; `DealSummary(version, status, founder_confirmed_at, investor_confirmed_at)`; a deal in `summary_pending` has one `draft` summary (the latest version).
- CNTR: `Contract.status`, `terms_snapshot.investment_amount`. MILE: `Milestone`.
- DASH-F05 (later) registers the real Jira indicator; until then every indicator is `unknown`.

## 3. Requirements

### Functional
1. **Readers** (add to `dashboards/readers.py`): `investor_contracts(user)`, `investor_deals(user)` (counts by status plus the `summary_pending` deals whose latest `draft` summary has `investor_confirmed_at is null`), `allocations_sent_for_investor(user)` (all `sent` allocations of the investor with the distribution's `currency`, `completed_at` and the allocation `updated_at`), `startups_by_ids(ids)`.
2. **Indicator hook** in `dashboards/hooks.py`: `register_indicator_provider(fn)`, `indicator_for(startup_ids) -> dict[UUID, str]` returning `unknown` for every id when no provider is registered or when it fails (logged `dashboards.hook_failed`). Allowed values `on_track, at_risk, off_track, unknown`; anything else is replaced by `unknown`.
3. **Endpoint** `GET /api/v1/dashboards/investor` (`IsActiveUser` + `HasRole("investor")`; founders, engineers and admins `403 forbidden_role`; throttle `GlobalUserThrottle`), cached 30 s as `dash:investor:{user_id}`. Response:
   ```json
   {
    "as_of": "2026-12-03T10:00:00Z",
    "metrics": {
      "deployed": {"USD": 18000000}, "released": {"USD": 6000000}, "held_balance": {"USD": 12000000},
      "fees_paid": {"USD": 180000}, "refunded": {"USD": 0}, "total_returns": {"USD": 1245000},
      "roi_pct": {"USD": "6.92"}, "committed": {"USD": 24500000},
      "startups_count": 4, "active_contracts": 3,
      "deals": {"open": 1, "summary_pending": 1, "agreed": 0, "contracting": 1}, "active_deals": 3,
      "awaiting_my_review": 1
    },
    "portfolio_health": {"worst": "at_risk", "counts": {"on_track": 2, "at_risk": 1, "off_track": 0, "unknown": 1}},
    "investments": [{
      "contract_id": "…", "startup": {"id": "…", "name": "Northstar Health", "slug": "northstar-health", "industry": "healthtech", "stage": "mvp"},
      "status": "ACTIVE", "on_hold": false, "currency": "USD", "amount_minor": 10000000,
      "deployed_minor": 10000000, "held_minor": 6000000, "released_minor": 4000000, "fees_paid_minor": 100000,
      "refunded_minor": 0, "returns_minor": 245000,
      "next_milestone": {"id": "…", "seq": 2, "title": "Pilot live", "status": "pending", "due_at": "…", "overdue": false},
      "next_deadline": {"kind": "milestone", "ref_id": "…", "seq": 2, "due_at": "…", "overdue": false},
      "last_distribution": {"distribution_id": "…", "amount_minor": 245000, "at": "…"},
      "indicator": "on_track"
    }]
   }
   ```
   - `deployed` = Σ `funded_minor` over the investor's contracts (phase amounts paid, net of ACH returns, **excluding** the platform fee and processing cost, **not** reduced by refunds). `released`, `held_balance`, `refunded` from `contract_money`. `fees_paid` = Σ `investor_fees_minor` (fee paid net of fee refunds). `total_returns` = Σ `amount_minor` of the investor's `sent` allocations, grouped by currency. `committed` = Σ `terms_snapshot.investment_amount` of committed contracts (`AWAITING_FUNDING, PARTIALLY_FUNDED, COOLING_OFF, ACTIVE, DISPUTED`). `active_contracts` = their count. `startups_count` = distinct startups among the investments.
   - `roi_pct` per currency = `total_returns / (deployed − refunded) × 100` with `Decimal`, half up to 2 dp, returned as a string; `"0.00"` when `deployed − refunded ≤ 0`. A currency with no deployed money gets no key.
   - `deals` = the investor's deals by status for `open, summary_pending, agreed, contracting`; `active_deals` = their sum; `awaiting_my_review` as defined in the readers.
   - `investments[]`: contracts in committed states plus `COMPLETED`, newest `created_at` first, max 100. Money fields per contract from `contract_money`; `returns_minor` = the investor's `sent` allocations on that contract; `next_milestone` = `deadlines.current_milestone` (`null` when none, for example before the contract is signed or after the last release); `next_deadline` = `deadlines.next_deadline`; `last_distribution` = the newest `sent` allocation on the contract with `at = distribution.completed_at or allocation.updated_at` (`null` when none); `indicator` from `hooks.indicator_for` for the startup. No logo field exists; none is returned.
   - `portfolio_health.counts` counts **startups** (not contracts) by indicator; `worst` = `off_track` if any, else `at_risk` if any, else `on_track` if any, else `unknown`.
4. Not built (DASH-Q1): a portfolio value or per-startup value. No field with that meaning is returned.
5. OpenAPI serializers and the example above; logging: ids and counts only.

### Business and validation rules
- ROI uses refunds in the denominator only (module rule 3). Rounding is half up on the final percentage, never on intermediate values.
- The investor sees only their own contracts and deals.
- Platform fees shown are exactly the fees that the ledger holds for the investor's payments (rule 11); the investor fee is never part of `deployed`.
- Indicator values come only from the registered provider; this feature never computes health itself.

### Non-functional
- At most 30 SQL queries for an investor with 50 contracts, independent of the number; p95 < 400 ms uncached.

### Out of scope
- Health computation and the progress API (F05), pushes (F06), the web page (F08).

## 4. Design
- **Counts per startup, not per contract** for portfolio health: an investor with two contracts on the same startup should not count it twice.
- **Per-card money breakdown** answers the frontend's question "is the invested amount per card in the response": yes, as `deployed_minor` (and `held`, `released`, `returns`).
- **Indicator by hook** keeps F02 independent of the sync features (F03–F05) while the order of building stays F01 → F02 → F03.

## 5. Architecture Diagrams

```mermaid
flowchart LR
  API[GET /dashboards/investor] --> S[build_investor_dashboard]
  S --> M[money.contract_money]
  S --> R[readers: contracts, deals, allocations]
  S --> I[hooks.indicator_for]
  I -.registered by F05.-> P[progress.health]
  S --> ROI[ROI per currency]
```

## 6. Implementation Steps
1. Add the readers and the indicator hook.
2. Write `services.build_investor_dashboard` (metrics, ROI, deals, health, investments).
3. Add the view, URL and OpenAPI serializers.
4. Run `make lint`, `make test`; do the manual checks.
5. Update `architecture/dash-module.md`, `progress.md` and Section 9.

## 7. Done when
- [ ] `make lint` is clean and `make test` passes (no new tests are required for this feature).
- [ ] Shell scenario: investor with contract A (100,000.00 paid, 40,000.00 released, 5,000.00 distributed) and contract B (25,000.00 phase paid). `deployed` = 125,000.00, `released`, `held_balance` and `refunded` match `GET /contracts/{id}/statement` summed, `fees_paid` equals `fees.collected(...).investor_minor − investor_refunded_minor` summed, `total_returns` = 5,000.00 and `roi_pct["USD"]` = `"4.00"`.
- [ ] ROI edge cases in a shell: returns 1 / deployed 20,000 → `"0.01"` (0.005 rounds half up); deployed 0 → `"0.00"`; deployed 10,000, refunded 10,000 → `"0.00"`.
- [ ] After a partial refund `refunded` shows it, `deployed` is unchanged and ROI uses `deployed − refunded`.
- [ ] A deal in `summary_pending` where only the founder confirmed counts in `awaiting_my_review`; after the investor confirms it does not.
- [ ] A founder, an engineer and an admin token get `403 forbidden_role`; another investor never sees these contracts.
- [ ] Without an indicator provider every card has `indicator: "unknown"` and `portfolio_health.worst` is `unknown`; a fake provider returning `at_risk` and `on_track` for two startups gives `worst: "at_risk"` and the right counts; two contracts on one startup count once.
- [ ] Query count ≤ 30 with `CaptureQueriesContext`, unchanged when the fixture doubles.
- [ ] `/api/v1/schema` lists the endpoint; the response has no field named `portfolio_value` or `value`.

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/dash-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] `progress.md` updated
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report (left blank; the Implementer fills this in)
- Files created/modified (with one-line purpose each)
- Public interface as actually built (signatures/routes), including any deviations from Section 4 and why
- Commands run and real results (`make lint`, `make test` summary line, manual checks)
- Notes for the next engineer: how to call and extend this feature, pitfalls
- Known limitations and follow-ups
