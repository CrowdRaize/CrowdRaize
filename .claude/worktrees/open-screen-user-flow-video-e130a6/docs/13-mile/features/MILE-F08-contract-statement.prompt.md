# MILE-F08: Contract statement

Module: MILE (Milestones, Releases & Founder Payouts)   Order: 8 of 10   Size: S
Depends on: MILE-F07   Unlocks: MILE-F09, DIST-F01, ASST-F01

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/mile-module.md` and the Implementation Reports of MILE-F05, MILE-F07, FUND-F01 (`sum_postings`, `sum_postings_grouped`, `statement_lines`, `entries_for_contract`) and FUND-F06 (`fees.collected`). Reuse them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All MILE tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Give both parties one trustworthy account of a contract's money: how much was funded, how much the held payment still holds, how much was released, the fees, what was paid out, refunded and distributed, with every line traceable to a ledger entry (spec §8 M8.10, module rule 6). Nothing in it is a stored counter.

## 2. Context From Earlier Work
- FUND-F01: `ledger.entries_for_contract(contract_id)`, `ledger.sum_postings(account, *, contract_id=None, kinds=None)`, `ledger.sum_postings_grouped(contract_ids, *, account_kind, ...)` (effective kind: reversals count under the reversed kind), `ledger.account(kind, owner)`. Entry kinds `payment_in`, `return_reversal`, `release`, `refund`, `payout`, `reversal`, `distribution_in`, `transfer_out`.
- FUND-F06: `fees.collected(contract) -> CollectedFees(investor_minor, founder_minor, investor_refunded_minor)`.
- FUND-F03: `held.balance(contract)`.
- MILE-F05: `Payout` linked to releases; MILE-F07: `StatementSnapshot` with possibly empty `data`.
- If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional
1. `statements.build(contract, *, include_entries=False) -> dict` (`milestones/statements.py`), all amounts in minor units of `contract.currency`, derived from postings with `contract_id = contract.id`:
   - `funded_minor` = Σ `held_payments` postings of effective kinds `payment_in` (positive) and `return_reversal` (negative), i.e. money that came in for the contract net of ACH returns.
   - `held_balance_minor` = `held.balance(contract)`.
   - `released_gross_minor` = − Σ `held_payments` postings of effective kind `release` (net of release reversals).
   - `fees` = `{"investor_minor", "founder_minor", "investor_refunded_minor"}` from `fees.collected`.
   - `paid_out_minor` = − Σ `founder_payable` postings of kind `payout` for this contract (payouts confirmed by the provider).
   - `refunded_minor` = − Σ `held_payments` postings of kind `refund`.
   - `distributions_minor` = Σ postings of kind `distribution_in` for the contract (0 until DIST; module rule 6).
   - Invariant checked and logged ERROR (`milestones.statement_mismatch`) when false, never raised: `funded − released_gross − refunded == held_balance`.
   - `include_entries=True` adds `entries`: newest first, `{"entry_id", "kind", "created_at", "amount_minor" (signed effect on the held payment, or on founder_payable for payouts), "ref_type", "ref_id", "label"}` where `label` is a fixed text per kind ("Investor payment", "Payment returned", "Milestone 2 release", "Refund", "Payout to founder", "Reversal"). Never names, emails or bank data.
2. `GET /api/v1/contracts/{id}/statement?cursor=&limit=` (`contracts_statement`): parties and admins with `contracts` or `monitoring`; others `404`. Body:
   ```json
   {"contract_id":"…","currency":"USD","status":"ACTIVE","generated_at":"…",
    "funded_minor":10000000,"held_balance_minor":5000000,"released_gross_minor":5000000,
    "fees":{"investor_minor":100000,"founder_minor":50000,"investor_refunded_minor":0},
    "paid_out_minor":4950000,"refunded_minor":0,"distributions_minor":0,
    "entries":{"results":[…],"next_cursor":null},"final":false}
   ```
   `entries` is cursor-paginated (default 20, max 100). For a COMPLETED contract with a `StatementSnapshot`, the totals come from the snapshot (`final=true`); `entries` still come live from the ledger. The founder sees `fees.investor_*` as `null` (as FUND-F09 does for refunds); the investor sees all fields.
3. Back-fill: on first use, a `StatementSnapshot` with empty `data` is filled with `statements.build(contract)` (MILE-F07 rule 3); F07's completion now calls `statements.build` directly.
4. OpenAPI example with the $100,000.00 numbers above. Throttle `GlobalUserThrottle`.

### Business and validation rules
- Participants and admins only; distributions = 0 until DIST (module F08 rule).
- Every number is a sum over postings (acceptance: "statement numbers equal sums over postings"); no counter is stored except the frozen final snapshot.
- Statement texts never use "escrow" or "custody".

### Non-functional
- Totals in ≤ 6 queries (grouped sums); first entries page ≤ 2 more; p95 < 150 ms for a contract with 200 entries.

### Out of scope
- PDF/CSV export (not in the spec). The web statement tab (F09, frontend). Investor portfolio totals (DASH).

## 4. Design
- **Derived, not stored**: the statement cannot drift from the ledger; only completion freezes a copy, so a contract's final figures stay what both parties saw.
- **Effective kinds**: reversals count against the kind they reverse, so a reversed release lowers `released_gross` instead of appearing as a separate line in the totals.

## 5. Architecture Diagrams

```mermaid
flowchart LR
  L[(ledger postings with contract_id)] --> B[statements.build]
  F[fees.collected] --> B
  H[held.balance] --> B
  B --> API[GET /contracts/id/statement]
  S[(StatementSnapshot at COMPLETED)] --> API
```

## 6. Implementation Steps
1. Write `statements.build` with the invariant check.
2. Add the endpoint, serializer, pagination and OpenAPI example; switch F07 to call `build`; add the back-fill.
3. Run `make lint`, `make test`; do the manual checks.
4. Update `architecture/mile-module.md`, `progress.md` and Section 9.

## 7. Done when
- [ ] `make lint` is clean and `make test` passes (no new tests are required).
- [ ] Shell check ($100,000.00 contract, milestone 1 released and paid out): the JSON above; `funded − released − refunded == held_balance`.
- [ ] Shell check: after an ACH return of a phase, `funded_minor` drops by the phase amount; after a refund, `refunded_minor` shows it.
- [ ] Manual check: founder sees `fees.investor_minor: null`; investor sees numbers; a stranger gets `404`; `entries` paginates with `limit=1`.
- [ ] Shell check: a COMPLETED contract returns `final=true` with totals from its snapshot.
- [ ] `/api/v1/schema` lists `contracts_statement` with the example.

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/mile-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] `progress.md` updated
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report

**Status:** ✅ built (2026-12-10).

**Files created/modified**
- `crowdraise/milestones/`:
  - new `statements.py`;
  - `api/views.py` (`ContractStatementView`), `api/serializers.py` (statement serializers), `api/urls.py` (`contracts/<id>/statement`);
  - `completion.py` (the snapshot is now `statements.build(contract)`).
- `contracts/tests/test_cntr_pipeline.py`: the pinned OpenAPI path list gained `/contracts/{id}/statement`.

**Public interface as built**
- `statements.build(contract, *, include_entries=False) -> dict`:
  - the totals come from `statements.totals(contract)`, a sum over postings (≤ 6 queries);
  - `entries` comes from `statements.entries(contract)`, newest first, each turned into a row by `entry_row`.
- `statements.final_totals(contract)` → `(totals, generated_at)` from the `StatementSnapshot`, or `None`. An empty snapshot is filled once, under a row lock.
- `GET /api/v1/contracts/{id}/statement` (`contracts_statement`), with the body shape of §3.2.
- Deviations:
  - `distributions_minor` sums `distribution_in` postings on `distribution_clearing` accounts. The spec names no account, and the sum over every account of an entry is 0. DIST should confirm this.
  - The founder also gets `fees.investor_refunded_minor: null`, as FUND-F09 hides investor fee refunds from the founder.
  - Entry kinds without a label in §3.1 get fixed texts too (`Platform fee`, `Distribution`, `Transfer`, `Adjustment`).
  - `label` is added in `StatementEntrySerializer.get_fields`, because a class attribute named `label` clashes with DRF's `Field.label` for mypy.

**Commands run and results** (Linux runner image)
- `ruff format`/`ruff check` on milestones: clean. `mypy crowdraise/milestones`: no issues in 31 files. `makemigrations --check`: no changes.
- Done-when checks (throwaway file, 4 passed, then deleted):
  - **$100,000.00 contract, milestone 1 ($50,000.00) released and paid out**, investor view:
    - totals: `funded 10000000`, `held_balance 5000000`, `released_gross 5000000`, `paid_out 4950000`, `refunded 0`, `distributions 0`, `final false`;
    - fees: `investor 100000`, `founder 50000`, `investor_refunded 0`;
    - `funded − released − refunded == held_balance`, with no `statement_mismatch` log;
    - entries: `Payout to founder −4950000`, `Milestone 1 release −5000000`, `Investor payment +10000000`;
    - no "escrow" or "custody", and no party email, in the body.
  - **Access:**
    - founder: `fees.investor_minor` and `investor_refunded_minor` are null, `founder_minor` is 50000;
    - stranger → 404; `monitoring` admin → 200; `payouts`-only admin → 404;
    - `limit=1` walks 3 pages, the same entries in the same order;
    - `totals()` ≤ 6 queries, the first entries page ≤ 2 queries.
  - **ACH return:** phased contract, phase 1 ($40,000.00) paid and then returned. `funded_minor` went from 4000000 to 0; the newest entry is `Payment returned`.
  - **Refund:** a lump contract terminated with a refund shows `refunded_minor 10000000` and `held_balance 0`, and the invariant holds. The investor sees `fees.investor_refunded_minor 100000`.
  - **COMPLETED contract:**
    - the snapshot holds the built totals (`released_gross 10000000`, `held 0`), and the endpoint returns `final: true` with the snapshot's values;
    - changing the snapshot row directly changes the reply, so the totals come from the snapshot;
    - an emptied snapshot is back-filled on the next read.
  - **Schema:** `/api/v1/schema` lists `contracts_statement` at `/api/v1/contracts/{contract_id}/statement` with the example. The pinned CNTR OpenAPI test and the events tests pass (31 passed with the checks).
- Full suite: 10 failed, 1269 passed, 1 skipped, 18 errors. None is new against the F01–F07 runs; all are environment-only (full-stack pipeline, ClamAV, timing).

**Notes for the next engineer**
- F09 (web statement tab): read `GET /contracts/{id}/statement`. Show `final` as the frozen statement; `entries` stay live and paginate with `next_cursor`.
- DIST: post distribution money with kind `distribution_in` and `contract_id` on a `distribution_clearing` account, or change `statements._distributions`.

**Known limitations and follow-ups**
- The p95 < 150 ms target for 200 entries was not measured. Only the query counts were checked.
- Entries of kinds that touch neither `held_payments` nor `founder_payable` (e.g. `fee` moves) are listed with `amount_minor` 0.
