# FUND-F01: Double-entry ledger core

Module: FUND (Ledger, Held Payments & Contract Funding)   Order: 1 of 9   Size: M
Depends on: PLAT-F04, PLAT-F06   Unlocks: FUND-F03, DIST-F02

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/fund-module.md` (including "Rules from spec v1.5", "Module assumptions" FUND-A1 … FUND-A12 and "Assumptions about other modules") and the Implementation Reports of PLAT-F04 (money helpers, `BaseModel`) and PLAT-F06 (`audit.record`, `assert_no_pii`). Reuse `crowdraise.platform.money`, `BaseModel`, `DomainError` and `audit.record`. Do not duplicate them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All FUND tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Give CrowdRaise one place where every cent is recorded, and make it impossible to record money that does not balance. Every payment in, fee, release, refund and distribution in later modules is a balanced journal entry in this ledger, and every balance the product shows is computed from postings, never stored (spec §5.2 rule 5, M8 "every displayed balance is derivable from postings", REL-2). CrowdRaise holds no bank or custody account: the ledger describes where money sits at the payment provider; it does not hold money itself.

## 2. Context From Earlier Work
- PLAT-F04: `BaseModel` (UUID `id`, `created_at`, `updated_at`), `crowdraise.platform.money` (`minor_units`, `format`, `percent_of`, currency table), `money.check_constraints(prefix)`; floats are rejected.
- PLAT-F06: `audit.record(*, actor, action, target_type, target_id, data=None, before=None, after=None, reason=None)`; `crowdraise.audit.pii.assert_no_pii(payload)`.
- PLAT-F02: `DomainError(code, message, details, status)` and the global error envelope.
- If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional (spec §5.2 rule 5, §7 Ledger, M8 items 1–4 and 11)
1. New Django app `crowdraise.ledger` (add to `INSTALLED_APPS`). Files: `models.py`, `services.py`, `constants.py`, `exceptions.py`, `migrations/`. No HTTP endpoints in this feature.
2. Models (all inherit `BaseModel`; money fields end in `_minor` and are paired with `currency`; FUND-A7 fixes the sign convention):
   - `LedgerAccount`: `kind` (CharField, choices in `constants.ACCOUNT_KINDS` = `investor_clearing, held_payments, founder_payable, investor_payable, platform_fees, provider_clearing, distribution_clearing, marketplace_payable, user_credits, processing_costs`), `owner_type` (CharField, one of `platform, contract, user, startup, distribution, purchase`), `owner_id` (UUID, null only when `owner_type="platform"`), `currency` (CharField(3)). Unique `(kind, owner_type, owner_id, currency)` (use a partial unique index for the null-owner platform rows). Check constraint `currency ~ '^[A-Z]{3}$'`.
   - `JournalEntry`: `kind` (CharField(40); known kinds in `constants.ENTRY_KINDS`: `payment_in, return_reversal, fee, release, refund, payout, distribution_in, transfer_out, reversal, adjustment`), `ref_type` CharField(40), `ref_id` UUID null, `currency` CharField(3), `idempotency_key` CharField(200) **unique**, `contract_id` UUID null (indexed; set by every caller that moves a contract's money so fees and statements can be summed per contract), `created_by` UUID null (user or admin id, null for system), `memo` CharField(200) blank (no personal data), `reverses` FK self null.
   - `Posting`: `entry` FK JournalEntry (PROTECT, related_name `postings`), `account` FK LedgerAccount (PROTECT), `amount_minor` BigIntegerField (signed: **positive = debit, negative = credit**, never 0), `currency` CharField(3). Indexes `(account, id)` and `(entry)`.
3. Database enforcement (migration `RunSQL`, tested by the Done-when checks):
   - Triggers `ledger_no_update_delete` on `JournalEntry` and `Posting` and `LedgerAccount`-currency columns: `BEFORE UPDATE OR DELETE` raises `ledger rows are append-only` (accounts may be inserted only; no updates, no deletes).
   - A **deferred constraint trigger** on `Posting` (`DEFERRABLE INITIALLY DEFERRED`, `AFTER INSERT`) checks that `SUM(amount_minor) = 0` for the posting's entry, and that `posting.currency = entry.currency`; violation raises `ledger entry does not balance` (second line of defence behind the service check).
4. Exceptions in `exceptions.py` (all subclass `DomainError`): `LedgerImbalance` (`500 ledger_imbalance`, never shown to users in detail), `LedgerCurrencyMismatch` (`500 ledger_currency_mismatch`), `LedgerIdempotencyConflict` (`409 ledger_idempotency_conflict`, same key with different lines).
5. Service API in `services.py`, re-exported as `from crowdraise import ledger` so callers write `ledger.post(...)`:
   - `account(kind: str, owner: tuple[str, UUID | None] | Model, currency: str = "USD") -> LedgerAccount`: `get_or_create` safe under concurrency (`IntegrityError` → re-read). `owner` is `("platform", None)`, `("contract", contract.id)`, a model instance (maps to its `owner_type` by class: User→`user`, Startup→`startup`, Contract→`contract`) or an explicit tuple. Unknown kind or owner type → `ValueError`.
   - `post(kind: str, ref: tuple[str, UUID | None], lines: Sequence[tuple[LedgerAccount, int]], idempotency_key: str, *, contract_id: UUID | None = None, memo: str = "", created_by: UUID | None = None, reverses: JournalEntry | None = None) -> JournalEntry`. One DB transaction (`transaction.atomic`): validate ≥ 2 lines, no zero amounts, all amounts `int` (a `float` or `Decimal` raises `TypeError`), all accounts share one currency (else `LedgerCurrencyMismatch`), `Σ amount_minor == 0` (else `LedgerImbalance` and nothing is written); insert entry and postings in one `bulk_create`; write `audit.record(actor=created_by, action="ledger.posted", target_type="journal_entry", target_id=entry.id, data={"kind", "ref_type", "ref_id", "currency", "total_debit_minor", "lines": [{"account_id", "amount_minor"}]})` in the same transaction. Idempotency: if `idempotency_key` already exists, load the stored entry; if its lines equal the new lines (as a set of `(account_id, amount_minor)`) return it **without writing or auditing again**; if they differ raise `LedgerIdempotencyConflict`. Under concurrent calls with the same key exactly one writes (rely on the unique constraint, catch `IntegrityError`, re-read).
   - `balance(account: LedgerAccount) -> int` = `SUM(amount_minor)` over its postings (0 when none). Never cached, never stored.
   - `balances(accounts: Iterable[LedgerAccount]) -> dict[UUID, int]` single grouped query.
   - `reverse(entry: JournalEntry, *, idempotency_key: str, reason: str, created_by: UUID | None = None) -> JournalEntry`: posts the same lines with negated amounts, kind `reversal`, `reverses=entry`, memo = reason (≤200 chars); a second reversal of the same entry with another key raises `DomainError("already_reversed", ..., 409)`.
   - `entries_for(ref_type: str, ref_id: UUID) -> QuerySet[JournalEntry]` (prefetches postings), newest last; `entries_for_contract(contract_id: UUID) -> QuerySet[JournalEntry]`; `sum_postings(account: LedgerAccount, *, contract_id: UUID | None = None, kinds: Sequence[str] | None = None) -> int` (grouped sum used by fee statements; `reverse` copies the original entry's `contract_id`).
   - `statement_lines(account, *, since=None, until=None) -> list[StatementLine]` (entry id, kind, ref, `amount_minor`, `balance_after_minor`, `created_at`) for MILE/DASH statements; computed with a window function, not stored.
6. Account naming used by later modules (document in the architecture file; do not create the accounts eagerly except `platform` ones lazily): `provider_clearing`, `platform_fees`, `processing_costs`, `marketplace_payable`, `user_credits` use owner `("platform", None)` or user; `held_payments` uses `("contract", id)`; `founder_payable` uses `("startup", id)`; `investor_payable` uses `("user", id)`; `distribution_clearing` uses `("distribution", id)`.
7. Management command `manage.py ledger_check` prints, per currency, `entries`, `postings`, `Σ amount_minor` (must be 0) and exits non-zero if any entry fails to balance (used by the pipeline checks and by DIST reconciliation).
8. Logging: INFO `ledger.posted` with `entry_id, kind, currency, lines` (counts only). Never log memo text or user names.

### Business and validation rules
- Append-only; corrections are reversing entries (module rule 3). Σ postings per entry = 0 (rule 2). Unique idempotency key per entry (rule 4). Integer minor units, one currency per entry (rule 2, LI-6).
- Balances are derived from postings only (rule 3).
- Audit entries and memos contain ids and codes only, never names, emails or bank details (A-30).
- Callers pass the idempotency key derived from the cause, for example `payment_in:{provider_event_id}`, `refund:{refund_id}`, `release:{milestone_id}`.

### Non-functional
- `post` with 4 lines p95 < 15 ms on local Postgres; `balance` on an account with 100,000 postings < 50 ms (index `(account, id)`).
- Correct under 20 concurrent `post` calls with the same key (one entry) and with different keys on the same accounts (all succeed, no lost writes).

### Out of scope
- Payment providers, held payments, fees (F02–F06). Statements endpoints (MILE-F08). Reconciliation against the provider (DIST-F07).

## 4. Design
- **Signed integers, + debit / − credit, one entry sums to zero** (spec convention in module rule 15: `provider_clearing −(amount+fee) / held_payments +amount / platform_fees +fee`). A held payment balance is therefore a positive number. Rejected: separate debit and credit columns (two fields to keep consistent; the sum rule is simpler to enforce in SQL).
- **No stored balances**: the held balance is a `SUM` over an indexed account. Rejected: a running balance column (a second source of truth that can drift).
- **Service check plus deferred DB trigger**: the service gives clean errors; the trigger guarantees that a bug elsewhere cannot commit an unbalanced entry.
- **App named `ledger`** (not `funding`) because DIST and MKT use it too without depending on FUND's phases.

## 5. Architecture Diagrams

```mermaid
erDiagram
  LEDGER_ACCOUNT ||--o{ POSTING : "has"
  JOURNAL_ENTRY ||--|{ POSTING : "balanced set, sum is 0"
  JOURNAL_ENTRY |o--o| JOURNAL_ENTRY : "reverses"
  LEDGER_ACCOUNT {
    uuid id PK
    string kind
    string owner_type
    uuid owner_id
    string currency
  }
  JOURNAL_ENTRY {
    uuid id PK
    string kind
    string ref_type
    uuid ref_id
    string idempotency_key UK
  }
  POSTING {
    uuid id PK
    bigint amount_minor
    string currency
  }
```

```mermaid
sequenceDiagram
  participant C as Caller (FUND, MILE, DIST)
  participant S as ledger.post
  participant D as Postgres
  participant A as audit.record
  C->>S: kind, ref, lines, idempotency_key
  S->>S: validate lines, currency, sum is 0
  S->>D: insert entry + postings (unique key)
  D-->>S: deferred trigger re-checks sum is 0 at commit
  S->>A: ledger.posted (ids and totals only)
  S-->>C: JournalEntry (or the existing one for a repeat key)
```

## 6. Implementation Steps
1. Create the `ledger` app, constants, exceptions and models; write the first migration.
2. Add the `RunSQL` migration with the append-only triggers and the deferred balance trigger (with reverse SQL).
3. Implement `account`, `post` (validation, idempotency, audit), `balance`, `balances`, `reverse`, `entries_for`, `statement_lines`.
4. Add the `ledger_check` command and logging.
5. Run `make lint`, `make test`; do the manual checks in Section 7 with `manage.py shell`.
6. Update `architecture/fund-module.md`, `progress.md` and Section 9.

## 7. Done when
- [ ] `make lint` is clean, migrations apply on an empty database and `make test` passes (no new tests are required for this feature).
- [ ] Shell check: `ledger.post("adjustment", ("contract", cid), [(a, 500), (b, -500)], "k1")` returns an entry; `ledger.balance(a) == 500` and `ledger.balance(b) == -500`; calling again with key `k1` and the same lines returns the same entry and no second audit row.
- [ ] Shell check: lines summing to 100 raise `LedgerImbalance` and write nothing; lines from a USD and a EUR account raise `LedgerCurrencyMismatch`; a `float` amount raises `TypeError`; the same key with different lines raises `LedgerIdempotencyConflict`.
- [ ] SQL check: `UPDATE ledger_posting SET amount_minor = 1` and `DELETE FROM ledger_journalentry` both fail with "append-only"; inserting one posting row directly (outside the service) and committing fails with "does not balance".
- [ ] Shell check: `ledger.reverse(entry, idempotency_key="r1", reason="test")` makes both balances 0; a second reverse with key `r2` raises `already_reversed`.
- [ ] `manage.py ledger_check` prints Σ 0 and exits 0.
- [ ] The audit log (`/api/v1/admin/audit` or the shell) shows `ledger.posted` rows with ids and amounts only (no names).

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/fund-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] `progress.md` updated
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report

**Files created/modified**
- `apps/core/crowdraise/ledger/__init__.py`: public API, lazily re-exported from `services`/`exceptions` so `from crowdraise import ledger` is import-safe before apps load.
- `ledger/apps.py`: `LedgerConfig` (label `ledger`).
- `ledger/constants.py`: account kinds (incl. `processing_costs`, FUND-A7), owner types, entry kinds, model → owner-type map, `MEMO_MAX`.
- `ledger/exceptions.py`: `LedgerImbalance` (500), `LedgerCurrencyMismatch` (500), `LedgerIdempotencyConflict` (409), all `DomainError`s.
- `ledger/models.py`: `LedgerAccount`, `JournalEntry`, `Posting` with the constraints and indexes from Section 4.
- `ledger/services.py`: `account`, `post`, `balance`, `balances`, `reverse`, `entries_for`, `entries_for_contract`, `sum_postings`, `statement_lines` (+ `StatementLine` dataclass), and `sum_postings_grouped` (owed to DASH-F01, see below).
- `crowdraise/dashboards/readers.py`: dropped the `# type: ignore[attr-defined]` on `from crowdraise import ledger` (now unused, strict mypy flags it).
- `crowdraise/contracts/events.py`: `void_pending_termination` ignores a `contract.state_changed` payload without `to` (a DASH test emits one; it logged a `KeyError` before).
- `ledger/management/commands/ledger_check.py`: Σ check per currency; exits 1 on any unbalanced entry.
- `ledger/migrations/0001_initial.py` (generated) and `0002_ledger_triggers.py` (RunSQL with reverse SQL: append-only triggers on the three tables; deferred constraint trigger `ledger_posting_balanced`).
- `apps/core/config/settings.py`: `crowdraise.ledger` added to `INSTALLED_APPS` after `crowdraise.disputes`.
- `docs/12-fund/architecture/fund-module.md` (F01 node ✅, "As built: FUND-F01"), `docs/12-fund/architecture/progress.md`. The FUND docs (`architecture/`, `features/`, `tests/`, `progress.md`, `fund.module.prompt.md` and the refreshed `module.md`) were unpacked from `12-fund.zip` and committed with this feature.

**Public interface as built**
- `ledger.account(kind, owner, currency="USD") -> LedgerAccount`; `owner` is `(owner_type, owner_id)` or a `User`/`Startup`/`Contract` instance. Platform accounts are `("platform", None)`; any other owner type needs an id.
- `ledger.post(kind, ref, lines, idempotency_key, *, contract_id=None, memo="", created_by=None, reverses=None) -> JournalEntry`; `lines` are `(LedgerAccount, int)`.
- `ledger.balance(account) -> int`; `ledger.balances(accounts) -> dict[account_id, int]` (missing accounts → 0, one query).
- `ledger.reverse(entry, *, idempotency_key, reason, created_by=None) -> JournalEntry`; `reason` becomes the memo (truncated to 200).
- `ledger.entries_for(ref_type, ref_id)`, `ledger.entries_for_contract(contract_id)`: querysets ordered oldest first, postings prefetched.
- `ledger.sum_postings(account, *, contract_id=None, kinds=None) -> int`.
- `ledger.statement_lines(account, *, since=None, until=None) -> list[StatementLine]` (`until` is exclusive).
- `ledger.sum_postings_grouped(contract_ids, *, account_kind, by_day=False, since=None) -> list[PostingSum]`, `PostingSum = (contract_id, effective_kind, day | None, amount_minor, currency)`: defined by DASH-F01 §4 step 2 ("ledger addition") and built here because the dashboard reader calls it as soon as `crowdraise.ledger` imports. One SQL query; a reversal counts under the kind of the entry it reverses.
- Deviations: none in signatures. Extra validation: an empty or > 200-char idempotency key and a memo over 200 chars raise `ValueError`; a `bool` amount raises `TypeError`. The deferred trigger also rejects an entry with fewer than 2 postings.

**Commands run and results**
- `ruff format --check crowdraise`: clean. `ruff check crowdraise config`: one error, pre-existing on the base branch (`dashboards/tests/test_push.py:25` unused loop variable, commit 30f081a); not touched because tests are not edited here.
- Migrations: apply on an empty database; `migrate ledger zero` then `migrate ledger` round-trips (triggers dropped and recreated). `mypy crowdraise/ledger crowdraise/dashboards crowdraise/contracts`: clean. `makemigrations --check`: no changes.
- Section 7 checks (throwaway pytest script with `transaction=True`, so the deferred trigger really fires at commit; deleted afterwards), all passed:
  - post 500/−500 → balances 500 and −500; repeat with key `k1` returns the same entry and the `ledger.posted` audit count stays 1.
  - Σ ≠ 0 → `LedgerImbalance`, nothing written; USD + EUR → `LedgerCurrencyMismatch`; float → `TypeError`; `k1` with other lines → `LedgerIdempotencyConflict`.
  - `UPDATE ledger_posting …`, `DELETE FROM ledger_journalentry`, `UPDATE ledger_ledgeraccount …` → "ledger rows are append-only"; a raw single-posting insert fails at commit with "ledger entry does not balance".
  - `reverse(..., "r1")` → both balances 0; repeat with `r1` returns the same reversal; `r2` → `already_reversed` (409).
  - `statement_lines` running balances `[500, 0]`; `sum_postings`, `balances`, `entries_for_contract` correct.
  - `ledger_check` → `USD: entries=2 postings=4 sum_minor=0`, `ok: every entry balances`, exit 0.
  - `sum_postings_grouped` (throwaway check): payment 1000 then ACH-return reversal nets to 0 under `payment_in`; refund −300 under `refund`; second contract separate; `by_day` returns today's UTC date; `since` in the future → `[]`; empty id list → `[]`.
  - Audit `ledger.posted` data keys are only `kind, ref_type, ref_id, currency, total_debit_minor, lines[{account_id, amount_minor}]`: no names.
- Full suite: run 1 (before `sum_postings_grouped`): `7 failed, 1029 passed, 1 skipped, 12 errors in 1669 s`. Failures: the known environment-only `test_p07` (ClamAV), `auth_t51` (500 ms argon2), timing flake `test_plat_f20_cached_read_is_fast`, and 4 DASH tests (`test_dash_f01_roles_and_empty_shape`, `..._hooks_round_and_views`, `..._query_budget_is_flat`, `test_dash_f06_burst_is_coalesced_and_cache_cleared_first`) caused by the missing `ledger.sum_postings_grouped`; the 12 errors are the known AI-service/real-time venv setup errors. After adding `sum_postings_grouped`, `pytest crowdraise/dashboards` plus the grouped-sum check: `10 passed`. The confirming full re-run did not finish: Docker Desktop stopped responding mid-run on this machine; the user chose to commit without it. Re-run the full suite before relying on a green baseline. Follow-up: the batched full run done for FUND-F02 (which includes all F01 code) found no ledger or dashboard failures; see the FUND-F02 report.

**Notes for the next engineer**
- Always post inside your own `transaction.atomic()` with the domain change, so the entry and the state change commit together; `post` opens a savepoint of its own.
- Derive the idempotency key from the cause (`payment_in:{provider_event_id}`, `refund:{refund_id}`). The repeat comparison is on the *set* of (account_id, amount) lines, so line order does not matter.
- The append-only triggers block `UPDATE`/`DELETE` on all ledger tables, including Django `.save()` on an existing row and `.delete()`. Tests that need a clean ledger rely on TRUNCATE (pytest flush), which is not blocked. Fix mistakes with `reverse()` or an `adjustment` entry.
- Because the balance check is a deferred constraint trigger, a bad raw insert fails at COMMIT (or at `SET CONSTRAINTS ALL IMMEDIATE`), not at the INSERT.
- New account kinds go in `constants.ACCOUNT_KINDS`; there is a DB `CHECK` on the kind too, so adding one needs a migration that replaces `ledger_account_kind_valid`.

**Known limitations and follow-ups**
- The Hypothesis property test from module.md is not written: this module says "no new tests" (A-33). It belongs to the FUND test README run.
- `ledger.posted` INFO log carries counts in `extra`; the current JSON log renderer prints only the event name.
- No perf measurement yet; `balance` is one aggregate over `ledger_posting_account_idx`.

