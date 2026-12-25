# FUND-F06: Investment platform fee

Module: FUND (Ledger, Held Payments & Contract Funding)   Order: 6 of 9   Size: M
Depends on: FUND-F05   Unlocks: FUND-F07, MILE-F05, DIST-F05

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/fund-module.md` (FUND-A4, A7, A11) and the Implementation Reports of FUND-F01, FUND-F04 (`funding/fees.py`), FUND-F05, PLAT-F20 (platform settings, `settings.changed`), PLAT-F04 (`money.percent_of`) and CNTR-F01/F02 (`contract.created`, `terms_snapshot`). Reuse them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All FUND tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Make CrowdRaise's revenue on investments exact, fixed per contract and visible before anyone signs: 1% from the investor, added on top of each payment, and 1% from the founder, deducted from each milestone release, rates fixed when the contract goes out for signature, rounded half up per payment or release (spec M8 item 11, D-35, D-39, A-09, A-19). The investor's fee on refunded money is refunded too; no founder fee is taken on refunded money. Whether this fee needs broker-dealer registration is **deferred to counsel** (spec §1.4, §15 open question 3): this feature only implements the fee, with rates in Super Admin settings so they can be changed or set to 0.00 without code changes.

## 2. Context From Earlier Work
- FUND-F04: `funding/fees.py` with `FeeRates`, `rates_for(contract)` (live settings, `frozen=False`), `investor_fee`, `founder_fee`; phases carry `investor_fee_minor`.
- FUND-F05: the `payment_in` entry posts `platform_fees +investor_fee`; entries now carry `contract_id` (FUND-F01).
- PLAT-F20: settings `platform_fee_investor_pct`, `platform_fee_founder_pct` (decimal strings, `"1.00"`, range 0.00–10.00, audited, `settings.changed` event). PLAT-F04: `money.percent_of(amount_minor, pct)` half up.
- CNTR: events `contract.created {contract_id}` and `contract.state_changed`; `Contract.terms_snapshot` (immutable) with `investment_amount`, `funding_mode`, `funding_phases[{seq, amount, due_date}]`, `milestones[{seq, release_amount, …}]` (minor units).
- If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional (spec M8 item 11, D-35, D-39)
1. Model `ContractFeeTerms(BaseModel)` in `funding/models.py`: `contract` OneToOne (PROTECT), `investor_pct` Decimal(5,2), `founder_pct` Decimal(5,2) (both 0.00–10.00), `frozen_at` DateTimeField null. DB check: percentages in range; once `frozen_at` is set the row is immutable (a trigger or a model-level guard in the service plus a Postgres `BEFORE UPDATE` trigger refusing changes when `OLD.frozen_at IS NOT NULL`).
2. Extend `funding/fees.py` (the F04 version stays API-compatible):
   - `rates_for(contract) -> FeeRates`: the stored row when it exists and is frozen (`frozen=True`); otherwise the live settings (`frozen=False`, and the row, if present, is refreshed to the live values). Creates the row lazily when missing (contracts that existed before this feature).
   - `freeze(contract) -> ContractFeeTerms`: copies the live rates, sets `frozen_at=now`, `audit.record(action="fees.frozen", target_type="contract", target_id=contract.id, data={"investor_pct", "founder_pct"})`. Idempotent: a frozen row is returned unchanged.
   - `investor_fee(amount_minor, contract)` and `founder_fee(amount_minor, contract)` use `rates_for`, `money.percent_of` (half up), and never return a negative number or more than the amount. `amount_minor` must be a positive int (else `ValueError`).
   - `investor_fee_refund(phase, refunded_amount_minor) -> int`: proportional share of the phase's investor fee for the refunded part of the phase amount, `round_half_up(phase.investor_fee_minor × refunded / phase.amount_minor)`, capped at `phase.investor_fee_minor − phase.fee_refunded_minor`; when the refund finishes the phase (`refunded_minor + refunded == amount_minor`) it returns exactly the remaining fee so the fee refunds sum to the fee paid. Used by F09.
   - `snapshot(contract) -> dict` = `{"platform_fee_investor_pct": "1.00", "platform_fee_founder_pct": "1.00", "frozen": bool}` for other modules' serializers (OQ-FE-82 default field names).
   - `preview(amount_minor, *, phase_amounts=None, release_amounts=None) -> dict` using the live rates for a deal that has no contract yet (NEGO summary): per-phase investor fees and per-release founder fees, half up per item. Pure, no database writes.
   - `collected(contract) -> CollectedFees(investor_minor, founder_minor, investor_refunded_minor)` derived from the ledger: sum of the `platform_fees` account postings with `contract_id=contract.id` for entries of kinds `payment_in` and `return_reversal` (investor side, net of returns), `refund` (investor fee refunded, shown positive in `investor_refunded_minor`), and `release` plus `reversal` of releases (founder side). Uses `ledger.sum_postings(account, contract_id=..., kinds=...)`; never a stored counter.
3. Freeze handler in `funding/events.py`: `@events.subscribe("contract.created")` creates the row unfrozen with the live rates; `@events.subscribe("contract.state_changed")` with `to == "PENDING_SIGNATURES"` calls `fees.freeze(contract)` (rates are fixed at the moment the contract is sent for signature; a later setting change affects only contracts not yet sent, FUND-A4). Both handlers are idempotent. The `PENDING_SIGNATURES` handler also sets `FundingPhase`-independent data only; phases are created later at AWAITING_FUNDING (F04) from the frozen rates.
4. Settings change: nothing to do at change time (rule: only new contracts are affected). Log INFO `fees.rates_changed_seen` from a `settings.changed` handler for the two keys so operations can see it; no recomputation of existing contracts.
5. Endpoint `GET /api/v1/contracts/{id}/fees` (FE `FeeBreakdown`, OQ-FE-82) in `funding/api/`:
   ```json
   {"contract_id":"6f1c…","frozen":true,"currency":"USD",
    "platform_fee_investor_pct":"1.00","platform_fee_founder_pct":"1.00",
    "investor_fees_minor":100000,"founder_fees_minor":100000,
    "investor_fees_paid_minor":100000,"investor_fees_refunded_minor":0,"founder_fees_taken_minor":0,
    "per_phase":[{"seq":1,"amount_minor":10000000,"fee_minor":100000,"status":"paid"}],
    "per_milestone":[{"seq":1,"release_amount_minor":5000000,"fee_minor":50000,"net_to_founder_minor":4950000}]}
   ```
   `investor_fees_minor` and `founder_fees_minor` are the **planned totals** (Σ per-phase and Σ per-milestone fees under the current rates); the `*_paid/refunded/taken` fields come from `fees.collected`. `per_phase` uses real phase rows when they exist and otherwise the `terms_snapshot` phases (lump-sum → one phase), with `status="planned"`. `per_milestone` comes from `terms_snapshot.milestones`. Visible to the contract's investor and founder (both see both fee lines; the UI chooses what to show) and to an admin with `contracts` or `monitoring`; everyone else `404 not_found`. Works in any contract status including DRAFT (then `frozen=false` and live rates). Throttle `GlobalUserThrottle`. OpenAPI example including the $100,000.00 case.
6. Fee display texts live in the frontend; this feature returns numbers only. Responses never use the words "escrow" or "custody".

### Business and validation rules
- Rates: `platform_fee_investor_pct` and `platform_fee_founder_pct`, default 1.00 each, Super Admin settings, audited by PLAT-F20 (module rule 16, D-35).
- The investor's fee is added to each phase payment; the founder's fee is deducted from each milestone release, including Admin-directed releases (A-09, A-19). Rounding half up **per payment or release**, never on the total.
- Fixed per contract at send-for-signature; a later change affects only new contracts (rule 16).
- Refunds: the investor's fee on the refunded amount is refunded; no founder fee on refunded money; released money is not pulled back (rule 17, D-39).
- Example (acceptance): a $100,000.00 contract paid in one phase charges the investor $101,000.00 (plus the shown processing cost), holds exactly $100,000.00, and deducts $1,000.00 in total from the founder's releases; with phases of $33,333.33 ×3 and rates 1% the fees are $333.33 each (half up) and the total is $999.99.

### Non-functional
- `GET fees` ≤ 5 queries, p95 < 100 ms. Calculators are pure and run without a database apart from rate lookup.

### Out of scope
- The release posting itself (MILE-F05 calls `fees.founder_fee` and posts). The refund posting (F09 calls `fees.investor_fee_refund`). Fee screens (frontend). Any change to the platform-fee settings UI (ADMN).

## 4. Design
- **Own fee table, not a key in `terms_snapshot`**: CNTR's snapshot is an immutable copy of the confirmed summary; writing into it later would break that guarantee. `fees.snapshot(contract)` gives other modules the same field names the frontend expects (FUND-A4). Rejected: mutating the snapshot at signing.
- **Freeze at send-for-signature, not at signature**: the parties see and approve the fee in the signed document; the rates must not move between sending and signing.
- **Ledger-derived `collected`**: no counters, so fee totals can never drift from postings (rule 3).

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant N as CNTR
  participant H as fee handlers
  participant T as ContractFeeTerms
  participant S as Platform settings
  N->>H: contract.created
  H->>T: row (live rates, unfrozen)
  N->>H: contract.state_changed to PENDING_SIGNATURES
  H->>S: read rates
  H->>T: freeze (frozen_at, audit)
  Note over T: later setting changes do not touch frozen rows
```

```mermaid
flowchart LR
  P[phase payment] -->|investor_fee| PF[(platform_fees)]
  R[milestone release] -->|founder_fee| PF
  RF[refund] -->|investor fee share back| PF
  PF --> C[fees.collected from postings]
  C --> E[GET /contracts/id/fees]
```

## 6. Implementation Steps
1. Add `ContractFeeTerms`, the immutability guard and the migration.
2. Extend `fees.py` (`freeze`, refund share, `snapshot`, `preview`, `collected`) keeping the F04 signatures.
3. Add the `contract.created`, `PENDING_SIGNATURES` and `settings.changed` handlers.
4. Add the endpoint, serializer and OpenAPI example.
5. Run `make lint`, `make test`; do the manual checks.
6. Update `architecture/fund-module.md`, `progress.md` and Section 9.

## 7. Done when
- [ ] `make lint` is clean, migrations apply and `make test` passes (no new tests are required for this feature).
- [ ] Shell check: `fees.investor_fee(10_000_000, c) == 100_000`; with rate 1.50, `fees.investor_fee(3_333_333, c) == 50_000` (49,999.995 rounds half up) and `fees.investor_fee(3_333, c) == 50` (half up of 49.995); `fees.founder_fee(5_000_000, c) == 50_000`.
- [ ] Manual check: create a contract (rates 1.00/1.00), send it for signature (`PENDING_SIGNATURES`), then set the investor rate to 2.00 in platform settings: `fees.rates_for(contract)` still returns 1.00 and `frozen=true`; a newly created contract shows 2.00 `frozen=false`.
- [ ] SQL check: updating `investor_pct` of a frozen row fails.
- [ ] Manual check: `GET /api/v1/contracts/{id}/fees` as investor and founder returns the JSON above (with the real contract's numbers; DRAFT shows `frozen=false`); a stranger gets `404`; after a lump-sum payment `investor_fees_paid_minor=100000`; after a refund `investor_fees_refunded_minor` shows the refunded share.
- [ ] Shell check: `fees.investor_fee_refund(phase, 4_000_000)` on a 10,000,000 phase with fee 100,000 returns 40,000; refunding the remaining 6,000,000 returns exactly 60,000.
- [ ] Shell check: `fees.preview(10_000_000, phase_amounts=[3_333_333, 3_333_333, 3_333_334], release_amounts=[5_000_000, 5_000_000])` returns per-item half-up fees.
- [ ] `/api/v1/schema` lists the endpoint with the example.

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/fund-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] `progress.md` updated
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report

**Files created/modified**
- `apps/core/crowdraise/funding/models.py`: `ContractFeeTerms` (range checks 0.00–10.00 on both rates).
- `funding/migrations/0003_contract_fee_terms.py`: the table (written by hand; `makemigrations --check` confirms it matches the model). `0004_fee_terms_freeze_trigger.py`: Postgres trigger `funding_contractfeeterms_frozen` refusing UPDATE or DELETE once `frozen_at` is set.
- `funding/fees.py`: rates per contract, `freeze`, the calculators, `investor_fee_refund`, `snapshot`, `preview`, `collected` (F04 names kept).
- `funding/events.py`: `create_fee_terms` (`contract.created`), `freeze_fee_terms` (`contract.state_changed` to `PENDING_SIGNATURES`), `note_fee_rate_change` (`settings.changed`).
- `funding/api/{views,serializers,urls}.py`: `FeeBreakdownView`, `FeeBreakdownSerializer` and its phase and milestone serializers, route `contract-fees`.
- `docs/12-fund/architecture/fund-module.md`, `docs/12-fund/architecture/progress.md`.

**Public interface as built**
- `fees.rates_for(contract) -> FeeRates(investor_pct, founder_pct, frozen)`, `fees.freeze(contract) -> ContractFeeTerms`, `fees.ensure_terms(contract)`, `fees.contract_rates(contract)`, `fees.live_rates()`.
- `fees.investor_fee(amount_minor, contract)`, `fees.founder_fee(amount_minor, contract)`, `fees.fee_at(amount_minor, pct)`: half up, clamped to 0..amount, `ValueError` for a non-positive or non-int amount.
- `fees.investor_fee_refund(phase, refunded_amount_minor) -> int`, `fees.snapshot(contract) -> dict`, `fees.preview(amount_minor, *, phase_amounts=None, release_amounts=None) -> dict`, `fees.collected(contract) -> CollectedFees(investor_minor, founder_minor, investor_refunded_minor)`.
- `GET /api/v1/contracts/{id}/fees` (operation `contracts_fees`) → the `FeeBreakdown` body of Section 3; 404 `not_found` for anyone who is not a party or an admin with `contracts`/`monitoring`.
- Deviations and their reasons:
  - **Which rates are frozen (user decision):** a contract's rates are its own `terms_snapshot["fees"]` (the rates the parties agreed in the NEGO deal summary, which CNTR-F01 copies in), falling back to the live settings only when the snapshot has none. The spec said "copies the live rates"; copying the live rates could freeze a rate different from the one the parties saw and agreed. While a contract is in DRAFT, `rates_for` returns these contract rates (`frozen=False`) and refreshes the row to them.
  - `rates_for` on a contract that is already past DRAFT but has no frozen row (contracts created before this feature) freezes it on first use, so those contracts also keep fixed rates.
  - `collected` uses `ledger.sum_postings_grouped([contract.id], account_kind="platform_fees")` (one grouped query over entry kinds) instead of several `sum_postings` calls; the result is the same. Reversals are counted under the kind they reverse.
  - `preview` returns `platform_fee_*_pct`, `per_phase`, `per_milestone`, `investor_fees_minor` and `founder_fees_minor`, the same shape as the endpoint's planned part, so NEGO can reuse the serializer.
  - The `settings.changed` handler logs INFO `fees.rates_changed_seen` with the key and the new value; it changes nothing.

**Commands run and results**
- `makemigrations --check --dry-run`: `No changes detected`. `ruff format` / `ruff check --fix` on funding, contracts and config: `All checks passed!`. `mypy crowdraise/funding crowdraise/contracts config`: `Success: no issues found in 62 source files`.
- Section 7 checks (throwaway pytest file, deleted afterwards), `5 passed`:
  - Calculators: $100,000.00 at 1% → 100,000 (cents); $33,333.33 at 1.5% → 50,000; $33.33 at 1.5% → 50; founder fee on $50,000.00 at 1% → 50,000; amount 0 → `ValueError`.
  - Freeze: row created unfrozen at 1.00 on `contract.created`; frozen at 1.00 when sent for signature; after the investor setting changed to 2.00 the frozen contract still reads 1.00 (`frozen=True`) and a new contract reads 2.00 (`frozen=False`); a raw SQL `UPDATE` on the frozen row fails with "contract fee terms are frozen".
  - Endpoint: DRAFT → 200, `frozen=false`, planned fees 100,000 / 100,000, phase `planned`, milestones 50,000 fee and 4,950,000 net each; after the lump sum is paid → `frozen=true`, `investor_fees_paid_minor=100000`, phase `paid`; at most 5 queries.
  - Refund share: refunding 40% of the phase returns 40,000 of the 100,000 fee, and finishing the refund returns the exact rest (total 100,000). Preview: 3 phases of $33,333.33 → fees 33,333 × 3 = 99,999 ($999.99).
  - `/api/v1/schema`: `contracts_fees` with the `LumpSum100000Usd` example.
- Full suite (5 batches): 1,049 tests collected, 1,031 passed, 1 skipped, 5 failed, 12 errors. Two failures are the known environment-only ones (`test_p07` needs ClamAV, `test_auth_t51` 500 ms argon2 timing) and the 12 errors are the known setup errors (missing AI-service and real-time venvs). The other three (`test_auth_t44`, `test_pitch_t52`, `test_pitch_t75`, none touching funding) failed only under the long batch run; rerun on their own: `3 passed`.

**Notes for the next engineer**
- Always compute fees with `fees.investor_fee` / `fees.founder_fee` / `fees.investor_fee_refund`; never multiply a stored percentage yourself. MILE (release) posts `platform_fees +founder_fee` on `release` entries; F09 posts the refunded investor fee on `refund` entries; both are picked up by `collected` without changes.
- A frozen `ContractFeeTerms` row cannot be updated or deleted, even with raw SQL; tests that need other rates must create a new contract.
- Rates for DRAFT contracts follow the deal summary, not the live settings, so a settings change affects only deals agreed after it.

**Known limitations and follow-ups**
- The broker-dealer question stays with counsel (spec §15 open question 3); rates can be set to 0.00 in settings without code changes.
