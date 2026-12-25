# DASH-F01: Founder dashboard API

Module: DASH (Founder & Investor Dashboards and Workspace Sync)   Order: 1 of 6   Size: M
Depends on: DIST-F06, MILE-F08   Unlocks: DASH-F02

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/dash-module.md` (DASH-A1 to A5, A14 to A18, the hooks table and the metric definitions) and the Implementation Reports of FUND-F01 (`ledger`), FUND-F03 (`held`), FUND-F06 (`fees.collected`), MILE-F01 and MILE-F08 (`Milestone`, statement), DIST-F03 and DIST-F06 (`Distribution`, `DistributionAllocation`), CNTR-F01/F02 and NEGO-F01/F12. Reuse them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All DASH tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Give a founder one endpoint that shows how their fundraising stands: money raised, held and released, platform fees taken, committed amount and investors, deals in progress, a card per startup (funding progress, round details, pitch views, offers), a panel of contracts with the next deadline, a milestone timeline, a funding chart series and recent activity. Every number comes from ledger postings and contract records at request time (spec M9 item 1, FR9.2.1, UIFR4.1–4.4; module rules 1, 2, 4, 6, 11–13). This feature also builds the shared money aggregator that the investor dashboard (F02) reuses, and the hook registry for data that other modules must still provide.

## 2. Context From Earlier Work
- FUND-F01: models `LedgerAccount(kind, owner_type, owner_id, currency)`, `JournalEntry(kind, contract_id, reverses, created_at, currency)`, `Posting(entry, account, amount_minor)`; sign convention + debit / − credit; account kinds `held_payments` (owner `("contract", id)`) and `platform_fees` (platform). Entry kinds `payment_in, return_reversal, fee, release, refund, payout, distribution_in, transfer_out, reversal, adjustment`.
- FUND-F03/F06: `held.balance(contract)`; `fees.collected(contract) -> CollectedFees(investor_minor, founder_minor, investor_refunded_minor)`.
- FUND-F04: `FundingPhase(contract, seq, amount_minor, status, due_at, paid_at)` with status `scheduled, instructions_sent, paid, overdue, failed, cancelled, refunded`.
- MILE module.md §6 (MILE prompts may not exist yet): `Milestone(contract, seq, title, release_amount_minor, released_amount_minor, due_at, status, submitted_at, decided_at)`; status `pending, submitted, approved, rejected, released, partially_released, refunded, escalated`; `Release(milestone, gross_minor, fee_minor, created_at)`.
- DIST: `Distribution(startup, status, completed_at)`, `DistributionAllocation(distribution, contract, investor, amount_minor, status)` with status `pending, held, sent, failed`.
- CNTR: `Contract` (`founder`, `investor`, `startup`, `status`, `on_hold`, `terms_snapshot.investment_amount`, `created_at`, `updated_at`), `ContractTransition(contract, to_status, event, status_version, created_at)`. NEGO: `Deal(startup, founder, investor, status)`; statuses `open, summary_pending, agreed, contracting, contracted, abandoned`.
- PITCH-F01: `Startup` and its JSON fields. There is no logo field, no round fields and no view counter (see the hooks in the architecture file).
- If any of these is missing or named differently, adapt in `readers.py` only and report; if something does not exist at all, stop and report.

## 3. Requirements

### Functional
1. **App and layout.** Create Django app `crowdraise.dashboards` (add to `INSTALLED_APPS`): `readers.py` (the only file that imports other apps' models), `money.py`, `hooks.py`, `cache.py`, `deadlines.py`, `activity.py`, `services.py` (`build_founder_dashboard(user) -> dict`), `api/` (`views.py`, `serializers.py` for OpenAPI only, `urls.py`), `constants.py`. No models.
2. **Ledger addition (allowed here).** Add to `crowdraise.ledger.services` and re-export as `ledger.sum_postings_grouped`:
   `sum_postings_grouped(contract_ids: Sequence[UUID], *, account_kind: str, by_day: bool = False, since: datetime | None = None) -> list[PostingSum]` where `PostingSum = (contract_id, effective_kind, day | None, amount_minor, currency)`. One SQL query over `Posting` joined to `LedgerAccount` (kind = `account_kind`) and `JournalEntry` (contract_id in the list; `created_at >= since` when given), grouped by contract, **effective kind** and (optionally) the UTC date of the entry. Effective kind = the `kind` of the entry that the row reverses when `reverses` is set (a `reversal` or `return_reversal` takes the kind of the original entry), else its own kind. Read-only; no change to existing functions.
3. **Money aggregator** `dashboards/money.py`:
   - `ContractMoney` dataclass: `funded_minor, released_gross_minor, refunded_minor, held_minor, investor_fees_minor, founder_fees_minor, currency`.
   - `contract_money(contract_ids) -> dict[UUID, ContractMoney]` using two `sum_postings_grouped` calls (accounts `held_payments` and `platform_fees`), never one call per contract. On `held_payments`: `funded` = Σ with effective kind in `{payment_in, return_reversal}` (ACH returns are already netted because a returned payment is a reversal of the payment_in entry); `released_gross` = −Σ effective kind `release`; `refunded` = −Σ effective kind `refund`; `held` = Σ of every row (all kinds) = the account balance. On `platform_fees`: `investor_fees` = Σ effective kinds `{payment_in, return_reversal, refund}` (payment adds the fee, a refund subtracts its share); `founder_fees` = Σ effective kind `release`. Processing costs are ignored. A contract with no postings returns zeros and currency `USD`.
   - Identity check per contract: `held == funded − released_gross − refunded`. When it fails, log ERROR `dashboards.money_identity_broken` with `contract_id` only and keep the account-derived `held`.
   - `FOUNDER_RAISED_NET_OF_REFUNDS = True` (DASH-A3): `raised(c) = funded − refunded` when true, else `funded`.
   - `add(maps)`/`by_currency(values)` helpers returning `{currency: sum}` maps; amounts of different currencies are never added.
4. **Hooks** `dashboards/hooks.py`: `register_pitch_views_provider(fn)`, `register_round_provider(fn)`, `pitch_views_for(startup_ids, since)`, `round_for(startup_ids)`. Contracts in the architecture file (H1, H2). When no provider is registered both return `None`. A provider that raises is logged (`dashboards.hook_failed`, hook name only) and treated as not registered for that request. `PITCH_VIEWS_WINDOW_DAYS = 180` in `constants.py`.
5. **Readers** `dashboards/readers.py` (all cross-module reads): `founder_contracts(user)`, `founder_startups(user)`, `founder_deals(user)` (counts by status plus the 3 newest open or summary_pending deals per startup with the investor's short name), `phases_for(contract_ids)`, `milestones_for(contract_ids)`, `transitions_since(contract_ids, limit)`, `releases_for(contract_ids, limit)`, `allocations_sent_for(user_or_contracts, limit)`, `short_name(user)` (first name + last initial, the form PITCH-F08 uses for owner names; reuse its helper if it exists). Every function takes ids and returns plain lists; no per-row queries (use `select_related` / `in_bulk`).
6. **Deadlines** `dashboards/deadlines.py`: `current_milestone(milestones)` = the lowest `seq` with status in `pending, submitted, rejected, approved, escalated, partially_released`, else `None`; `next_deadline(contract, phases, milestones, now)` = the earliest of (a) the next unpaid phase (`scheduled, instructions_sent, overdue, failed`) of a contract in `AWAITING_FUNDING` or `PARTIALLY_FUNDED` using `due_at` and (b) the current milestone's `due_at` for a contract in `ACTIVE` or `DISPUTED`, returned as `{kind: "phase"|"milestone", ref_id, seq, due_at, overdue: due_at < now}` or `None`. Used again by F02.
7. **Endpoint** `GET /api/v1/dashboards/founder` (`IsActiveUser` + `HasRole("founder")`; engineers, investors and admins get `403 forbidden_role`; throttle `GlobalUserThrottle`). Result cached 30 s under `dash:founder:{user_id}` (DASH-A5) through `dashboards/cache.py` (`get_or_build(role, user_id, builder)`, `invalidate(role, user_id)`). Response:
   ```json
   {
    "as_of": "2026-12-03T10:00:00Z",
    "metrics": {
      "total_raised": {"USD": 42500000},
      "held_balance": {"USD": 12000000},
      "released": {"USD": 30500000},
      "fees_deducted": {"USD": 305000},
      "refunded": {"USD": 0},
      "committed": {"USD": 60000000},
      "active_contracts": 3,
      "active_investors": 3,
      "pending_offers": 2,
      "deals": {"open": 1, "summary_pending": 1, "agreed": 0, "contracting": 1},
      "pitch_views": {"views": 1284, "unique_viewers": 311, "window_days": 180}
    },
    "startups": [{
      "id": "…", "name": "Northstar Health", "slug": "northstar-health", "tagline": "…", "industry": "healthtech",
      "stage": "mvp", "status": "published", "currency": "USD", "equity_offered_pct": "10.00",
      "funding_ask_minor": 75000000, "raised_minor": 42500000, "held_minor": 12000000, "released_minor": 30500000,
      "funding_progress_pct": "56.67", "committed_minor": 60000000, "committed_investors": 3,
      "round": {"round_type": "seed", "opens_on": "2026-10-01", "closes_on": "2027-01-14", "days_remaining": 42, "is_active": true},
      "pitch_views": {"views": 700, "unique_viewers": 190, "window_days": 180},
      "live_demo_url": null,
      "offers": [{"deal_id": "…", "investor": {"id": "…", "short_name": "Sam K."}, "status": "open", "updated_at": "…"}],
      "offers_total": 2
    }],
    "contracts": [{
      "id": "…", "startup": {"id": "…", "name": "Northstar Health"}, "investor": {"id": "…", "full_name": "Sam Khan"},
      "status": "ACTIVE", "on_hold": false, "amount_minor": 20000000, "currency": "USD",
      "funded_minor": 20000000, "held_minor": 10000000, "released_minor": 10000000,
      "current_milestone": {"id": "…", "seq": 2, "title": "Pilot live", "status": "pending", "due_at": "…", "overdue": false},
      "next_deadline": {"kind": "milestone", "ref_id": "…", "seq": 2, "due_at": "…", "overdue": false}
    }],
    "milestones_timeline": [{"id": "…", "contract_id": "…", "startup_id": "…", "seq": 2, "title": "Pilot live",
      "due_at": "…", "status": "pending", "release_amount_minor": 10000000, "currency": "USD", "overdue": false}],
    "funding_series": [{"date": "2026-11-02", "currency": "USD", "amount_minor": 10000000}],
    "activity": [{"kind": "funding.paid", "text": "Sam K. paid $100,000.00 for Northstar Health (payment 1).", "at": "…", "link": "/contracts/…"}]
   }
   ```
   - `metrics`: money values are maps (`{}` when empty). `total_raised` = Σ `raised(c)` over the founder's contracts; `held_balance`, `released`, `refunded`, `fees_deducted` (= `founder_fees`) as defined in `money.py`; `committed` = Σ `terms_snapshot.investment_amount` over committed contracts (`AWAITING_FUNDING, PARTIALLY_FUNDED, COOLING_OFF, ACTIVE, DISPUTED`); `active_contracts` = their count; `active_investors` = distinct investor ids among them; `pending_offers` = deals `open` + `summary_pending`; `deals` = counts for `open, summary_pending, agreed, contracting`; `pitch_views` = hook totals over all the founder's startups or `null`.
   - `startups[]`: all the founder's startups, newest first. `raised_minor`, `held_minor`, `released_minor` and `committed_minor` per startup sum the same contract figures grouped by startup; `committed_investors` = distinct investors on committed contracts of that startup. `funding_progress_pct` = `raised / funding_ask_minor × 100`, half up to 2 dp as a string, `null` when the ask is null or 0, not capped. `round` = the hook result with `days_remaining = max(0, closes_on − today UTC)` (`null` when `closes_on` is null) and `is_active = startup.status == "published" and (opens_on is null or opens_on <= today) and (closes_on is null or today <= closes_on)`; the whole object is `null` when the hook is missing or returns `None` for this startup. `offers` = up to 3 deals in `open` or `summary_pending` (newest first), `offers_total` their full count. The investor is shown as `{id, short_name}`; no email or phone.
   - `contracts[]`: contracts in any non-terminal state (`DRAFT` … `DISPUTED`) plus `COMPLETED` or `TERMINATED` updated in the last 30 days, newest `updated_at` first, max 50. `funded_minor`, `held_minor`, `released_minor` from `contract_money`. `current_milestone` and `next_deadline` from `deadlines.py` (`null` when none).
   - `milestones_timeline[]`: all milestones of the founder's committed contracts, ordered by `due_at`, then contract, then `seq`, max 60. `overdue` = `due_at < now` and status not in `released, refunded`.
   - `funding_series[]`: one point per UTC day and currency with a non-zero net, ascending, last 365 days: the day's Σ of the `held_payments` rows with effective kind in `payment_in, return_reversal` minus refunds (`sum_postings_grouped(..., by_day=True, since=now−365 d)`, using `raised` semantics when `FOUNDER_RAISED_NET_OF_REFUNDS`). When all activity lies in the window, Σ `amount_minor` equals `metrics.total_raised`.
   - `activity[]`: the 20 newest items across the sources and templates below, newest first. Texts are plain text built from fixed templates; money uses US format with `$` and two decimals; names are short names; never an email.
     | Source | `kind` | Template | `link` |
     |---|---|---|---|
     | `ContractTransition` | `contract.state` | "Your contract with {investor} for {startup} is now {label}." | `/contracts/{id}` |
     | paid `FundingPhase` (`paid_at`) | `funding.paid` | "{investor} paid {amount} for {startup} (payment {seq})." | `/contracts/{id}` |
     | `Release` | `release.completed` | "Milestone {seq} of {startup} was released: {gross} (platform fee {fee})." | `/contracts/{id}?milestone={mid}#milestones` |
     | `Milestone` decided | `milestone.decided` | "Milestone {seq} of {startup} was {approved\|rejected}." | same as above |
     | allocation `sent` | `distribution.sent` | "A distribution of {amount} was sent to {investor} for {startup}." | `/distributions/{distribution_id}` |
     | `Deal` created | `deal.created` | "{investor} started a deal for {startup}." | `/deals/{id}` |
     Contract state labels: DRAFT "in draft", PENDING_SIGNATURES "waiting for signatures", AWAITING_FUNDING "waiting for funding", PARTIALLY_FUNDED "partially funded", COOLING_OFF "in the cooling-off period", ACTIVE "active", DISPUTED "under dispute", COMPLETED "completed", TERMINATED "terminated". Fetch the 20 newest per source, merge, sort by `at` descending, cut to 20.
8. OpenAPI: serializers describing the full response with the example above; the endpoint is listed in `/api/v1/schema`.
9. Logging: no money amounts, names or emails in logs; ids and counts only.

### Business and validation rules
- No stored totals (module rule 1). Identity: `total_raised = held_balance + released` when `FOUNDER_RAISED_NET_OF_REFUNDS` is true (DASH-A3).
- `committed` is the signed-contract definition (DASH-A4). A contract whose `terms_snapshot` has no `investment_amount` counts as 0 and is logged once per request (`dashboards.snapshot_amount_missing`, contract id).
- The founder sees only their own contracts, deals and startups. No endpoint parameter selects another user.
- The words "escrow" and "custody" never appear in a response.
- Money fields end in `_minor` or sit in `{currency: minor}` maps; percentages are strings with two decimals.

### Non-functional
- At most 30 SQL queries for a founder with 50 contracts, 10 startups and 500 ledger entries, independent of the numbers; p95 < 400 ms uncached and < 40 ms cached.
- Hooks are called once per request with all startup ids.

### Out of scope
- The investor dashboard (F02), pushes and cache invalidation (F06), the web page (F07). Implementing pitch view tracking or round fields (PITCH, flagged in the architecture file). The cross-contract milestones list endpoint (MILE).

## 4. Design
- **One aggregator, two dashboards**: `contract_money` is the only place that turns postings into figures, so the founder tile, the investor tile, the MILE statement and FUND's fee endpoint cannot disagree; the module tests cross-check them.
- **Effective kind** makes reversals self-explanatory: an ACH return or a reversed release nets out without a special case.
- **All foreign reads in `readers.py`**: MILE and DIST names were not final when this file was written; a rename is a one-file change.
- **Hooks return `null`, not zero**: a missing source must not look like "0 views".
- Rejected: storing counters on `Startup` (second source of truth), one ledger query per contract (N+1).

## 5. Architecture Diagrams

```mermaid
flowchart LR
  API[GET /dashboards/founder] --> C[cache 30 s]
  C --> S[build_founder_dashboard]
  S --> R[readers.py]
  S --> M[money.contract_money]
  S --> H[hooks: pitch views, round]
  M --> L[ledger.sum_postings_grouped]
  R --> X[contracts, milestones, deals, DIST]
```

```mermaid
sequenceDiagram
  participant F as Founder web
  participant A as API
  participant K as cache
  participant S as service
  F->>A: GET /dashboards/founder
  A->>K: get dash:founder:uid
  K-->>A: miss
  A->>S: build
  S-->>A: dict
  A->>K: set 30 s
  A-->>F: 200 JSON
```

## 6. Implementation Steps
1. Add `ledger.sum_postings_grouped` with its SQL and export it.
2. Create the `dashboards` app, `constants`, `hooks`, `cache`.
3. Write `readers.py`, `money.py`, `deadlines.py`.
4. Write `activity.py` and `services.build_founder_dashboard`.
5. Add the view, URL, OpenAPI serializers and the permission wiring.
6. Run `make lint`, `make test`; do the manual checks.
7. Update `architecture/dash-module.md`, `progress.md` and Section 9.

## 7. Done when
- [ ] `make lint` is clean, migrations apply (the ledger addition needs none) and `make test` passes (no new tests are required for this feature).
- [ ] Shell scenario (demo data or a fixture): founder with two investors; contract A (lump sum 100,000.00, fully paid, one milestone of 40,000.00 released) and contract B (phase 1 of 2 paid, 25,000.00). `GET /api/v1/dashboards/founder` shows `held_balance` and `released` equal to `GET /contracts/{id}/statement` summed over the two contracts, `fees_deducted` equal to `fees.collected(...).founder_minor` summed, `total_raised == held_balance + released`, and Σ `funding_series` equals `total_raised`.
- [ ] After a refund of part of contract B, `refunded` shows the refunded principal, `total_raised` drops by the same amount and the identity still holds.
- [ ] An investor, an engineer and an admin token get `403 forbidden_role`; no token gets `401`.
- [ ] A second founder never sees the first founder's data.
- [ ] Without registered hooks `pitch_views` and every startup's `round` are `null`; registering a fake provider in a shell fills them, and `days_remaining` / `is_active` follow the rules (closes_on today → `0` and active; closes_on yesterday → inactive).
- [ ] Query count: with Django's `CaptureQueriesContext` the endpoint uses ≤ 30 queries for the fixture and the same number with twice as many contracts.
- [ ] `dashboards.money_identity_broken` is not logged for the fixture; posting a stray `adjustment` entry on a held account makes it log once.
- [ ] `/api/v1/schema` lists the endpoint with the example; the response contains none of the words "escrow" or "custody".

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
