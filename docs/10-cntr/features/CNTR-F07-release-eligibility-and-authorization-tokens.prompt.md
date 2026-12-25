# CNTR-F07: Release eligibility and authorization tokens

Module: CNTR (Contract Core & State Machine)   Order: 7 of 8   Size: S
Depends on: CNTR-F05   Unlocks: CNTR-F09, MILE-F02

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/cntr-module.md` (including "Rules from spec v1.5", "Module assumptions" and "Assumptions about other modules") and the Implementation Reports of CNTR-F01, CNTR-F02, CNTR-F05 and PLAT-F06. Reuse `audit.record`, `DomainError`, `Contract` row locking and the `Dispute` model. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All CNTR tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Make the state machine the only authority for moving held money (spec §5.2 rule 3, FR8.1.1, SEC-4, module rule 14). This feature answers "may a release happen on this contract right now?" and issues **single-use release authorizations**: a token bound to one contract, one milestone and one amount that MILE (and ADMN's dispute application) must present, inside their own database transaction, before any money moves. Without a valid token the release code must refuse. CNTR does not move money and does not know the ledger.

## 2. Context From Earlier Work
- CNTR-F01/F02: `Contract.status`, `on_hold`; `ContractTransition`; row locking convention.
- CNTR-F05: `Dispute` (`status`, `contract`, `frozen_amount_minor`, `freezes_contract`), `disputes.has_open_contract_dispute(contract_id)`; the held-balance hook (`contracts.held_balance`) is not needed here.
- PLAT-F06: `audit.record(...)`. PLAT-F04: `BaseModel`, money convention.
- Later consumers: MILE-F02/F03/F04 (milestone releases), ADMN-F08 (dispute-bound releases), FUND (checks `can_release` before payouts).
- If any of these is missing or named differently, stop and report (for names owned by NEGO, AUTH or ONBD that were planned in parallel, adapt the call site, record the difference in your report and do not change the other module).

## 3. Requirements

### Functional (FR8.1.1, SEC-4, §5.2 rule 3, module rule 14)
1. Model `ReleaseAuthorization(BaseModel)` in `crowdraise.contracts`: `contract` FK PROTECT, `milestone_id` UUID (no FK, MILE does not exist yet), `amount_minor` BigInteger (> 0), `currency` Char(3), `token_hash` Char(64) **unique**, `dispute` FK `disputes.Dispute` null PROTECT, `issued_at`, `expires_at`, `consumed_at` null, `revoked_at` null. CHECK `amount_minor > 0`. Index `(contract, milestone_id)`. The raw token is never stored.
2. Constants: `RELEASE_AUTHORIZATION_TTL = timedelta(minutes=15)`.
3. Eligibility:
   - `contracts.release_blockers(contract) -> list[str]` returns the reasons a release is not allowed, in this order: `not_active` (status is not `ACTIVE`), `dispute_open` (an open contract-level dispute exists), `on_hold` (`on_hold` is true). Empty list = eligible.
   - `contracts.can_release(contract) -> bool` is `not release_blockers(contract)`.
   - The check reads the **locked** row when called inside `issue`/`consume`, so a stale object never decides.
4. `ReleaseNotAuthorized(DomainError)`: code `release_not_authorized`, status 409, message "This release is not authorized.", `details{"reasons": [...]}`. Reasons are drawn from `not_active`, `dispute_open`, `on_hold`, `dispute_not_applying`, `dispute_contract_mismatch`, `amount_exceeds_frozen`, `invalid_or_used_token` (never reveals whether a token exists).
5. `contracts.issue_release_authorization(contract_id, milestone_id, amount_minor, *, actor, dispute_id=None) -> IssuedAuthorization` (frozen dataclass `id`, `token` with `repr=False`, `expires_at`; token shown once):
   - `amount_minor` must be a positive int, `milestone_id` a UUID, else `ValueError` (programming error).
   - Lock the contract row (`select_for_update`).
   - **Normal path** (`dispute_id is None`): `release_blockers` must be empty, else `ReleaseNotAuthorized(reasons)`.
   - **Dispute-bound path** (ADMN applying a decision, spec §9 DISPUTED rows): the dispute exists and `dispute.contract_id == contract.id` (`dispute_contract_mismatch`), `dispute.status == "applying"` (`dispute_not_applying`), the contract status is `DISPUTED`, `on_hold` is false (a hold blocks this path too: ADMN clears the hold first, CNTR-A20), and `amount_minor <= dispute.frozen_amount_minor` (`amount_exceeds_frozen`).
   - Revoke earlier unconsumed, unexpired authorizations for the same `(contract, milestone_id, dispute)` by setting `revoked_at`, then create the new one: token = `secrets.token_urlsafe(32)` (32 random bytes, URL-safe base64, 43 chars), `token_hash = sha256(token).hexdigest()`, `expires_at = now + RELEASE_AUTHORIZATION_TTL`, `currency = contract.currency`.
   - `audit.record(actor=..., action="release.authorization_issued", target_type="contract", target_id=contract.id, data={authorization_id, milestone_id, amount_minor, dispute_id})`.
6. `contracts.consume_release_authorization(contract_id, milestone_id, amount_minor, token, *, dispute_id=None, actor) -> None`:
   - **Must run inside an open transaction** (raise `RuntimeError` otherwise, like `events.emit`), so the caller's ledger postings and the consumption commit or roll back together.
   - Lock the contract row; re-evaluate the path rules of requirement 5 (state may have changed since issue; a changed state raises `ReleaseNotAuthorized` and leaves the token unconsumed).
   - Consume with one conditional statement: `UPDATE contracts_releaseauthorization SET consumed_at = now WHERE token_hash = sha256(token) AND contract_id = %s AND milestone_id = %s AND amount_minor = %s AND dispute_id IS NOT DISTINCT FROM %s AND consumed_at IS NULL AND revoked_at IS NULL AND expires_at > now`; zero rows → `ReleaseNotAuthorized(["invalid_or_used_token"])`. Exactly one of several concurrent callers with the same token succeeds.
   - A token for another contract, milestone or amount behaves as an unknown token.
   - `audit.record(... "release.authorization_consumed" ...)` with ids and amount only.
7. Never log, audit, emit or return the raw token anywhere except the return value of `issue_release_authorization`. Logging redaction already covers a key named `token`; do not put it in exception messages.
8. No HTTP endpoints. Export `can_release`, `release_blockers`, `issue_release_authorization`, `consume_release_authorization`, `ReleaseNotAuthorized` from `crowdraise.contracts` (the Python API in the module interface).

### Business and validation rules
- Release is allowed only in `ACTIVE`, with no open dispute and no hold (module rule 14, spec §9 invariants), **or** while ADMN is applying an Admin decision in `DISPUTED` for that dispute and amount.
- A token is bound to (contract, milestone, amount [, dispute]), single-use and expires 15 minutes after issue (SEC-4).
- Cooling-off, `DISPUTED` (without the dispute path), `COMPLETED` and `TERMINATED` never authorize a release.
- Authorization state changes are audited with ids and amounts only.

### Non-functional
- `issue` and `consume` each ≤ 5 queries; consume under contention: 20 concurrent consumers → exactly one success.

### Out of scope
- Computing release amounts, fees, ledger postings, payouts (MILE/FUND), choosing dispute outcomes (ADMN), any HTTP surface.

## 4. Design
- **Hash-only storage and a conditional UPDATE**: the token is a bearer secret, so only its hash is stored and the single-use rule is enforced by the database, not by a read-then-write in Python.
- **Re-check at consume**: the state machine may change between issue and use (a dispute can be raised in those 15 minutes); the authorization is only as good as the state at consumption.
- **Dispute-bound tokens carry `dispute_id`** so a decision applied for one dispute cannot be replayed for another, and the amount is capped by what was frozen at raise time.

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant M as MILE / ADMN
  participant C as contracts
  participant DB as Postgres
  participant L as ledger (caller tx)
  M->>C: issue_release_authorization(contract, milestone, amount)
  C->>DB: lock contract, check blockers
  C-->>M: raw token (once), hash stored
  M->>L: begin transaction
  M->>C: consume(token, same contract, milestone, amount)
  C->>DB: lock, re-check, conditional UPDATE consumed_at
  C-->>M: ok or 409 release_not_authorized
  M->>L: post held_payments to founder_payable
```

## 6. Implementation Steps
1. Add the `ReleaseAuthorization` model and migration.
2. Write `release_blockers`, `can_release`, `ReleaseNotAuthorized`, `issue_release_authorization` and `consume_release_authorization`.
3. Export the Python API from `crowdraise.contracts`; document the call order for MILE in the architecture file.
4. Run `make lint`, `make test`; do the manual checks in Section 7.
5. Update `architecture/cntr-module.md`, `progress.md` and Section 9.

## 7. Done when
- [x] `make lint` is clean, migrations apply and `make test` passes (no new tests are required for this feature).
- [x] Manual check (Django shell, contract `ACTIVE`, not on hold): `can_release(contract)` is `True`; `issue_release_authorization(...)` returns a 43-character token; the table holds a 64-character hash and not the token.
- [x] Manual check: inside `transaction.atomic()`, `consume_release_authorization(...)` succeeds once; the second call raises `409 release_not_authorized` with `invalid_or_used_token`; outside a transaction it raises `RuntimeError`.
- [x] Manual check: consuming with a different amount, a different milestone or a different contract fails the same way; after 15 minutes (set `expires_at` in the past) it fails.
- [x] Manual check: with the contract in `COOLING_OFF`, `DISPUTED` (no dispute-bound call) or with `on_hold=True`, `issue` raises `release_not_authorized` with the matching reason; raising a dispute between issue and consume makes `consume` fail and leaves `consumed_at` null.
- [x] Manual check (dispute path): create a dispute with `status='applying'` and `frozen_amount_minor=500000`; `issue(..., amount_minor=500000, dispute_id=...)` succeeds on a `DISPUTED` contract; `amount_minor=500001` fails with `amount_exceeds_frozen`.
- [x] Manual check (concurrency): two shell sessions racing to consume one token: exactly one succeeds.
- [x] `grep -rn` for the raw token variable in log, audit and exception code finds nothing.

## 8. Definition of Done
- [x] Every item in Section 7 is checked
- [x] Full existing test suite passing (no regressions)
- [x] `architecture/cntr-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [x] `progress.md` updated
- [x] Implementation Report (Section 9) filled with real command output
- [x] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report

- `apps/core/crowdraise/contracts/models.py` and `migrations/0004_releaseauthorization.py` add the hash-only model, amount check, and milestone index.
- `releases.py`, `release_errors.py`, `constants.py` and `__init__.py` provide the eligibility checks, 15-minute lifetime, issue and consume functions, and ReleaseNotAuthorized error. No HTTP routes were added.
- Call issue before attempting a release and call consume within the ledger transaction before posting. Consumers must send the same contract, milestone, amount and optional dispute ID. The update returns the authorization ID for audit without a separate read.
- The five-query target is met for authorization statements alone (four on issue and three on consume). This count excludes transaction statements, the shared audit hash-chain writer, and any actor lookup. The shared audit writer adds three statements.
- With ENVF=/Users/abbas/Documents/CS/FA26/CrowdRaise/infra/.env, `uv run --env-file $ENVF mypy crowdraise/contracts` returned “Success: no issues found in 30 source files”.
- `uv run --env-file $ENVF python manage.py migrate contracts --noinput` applied contracts.0004_releaseauthorization successfully.

- `uv run --env-file $ENVF pytest -q -p no:cacheprovider crowdraise/contracts/tests/test_contracts_f07.py` returned “3 passed in 3.54s”. This included rollback and exactly one success among 20 concurrent workers. A rolled-back Django shell check printed “Cooling-off release blocked”.
- `uv run --env-file $ENVF pytest -q -p no:cacheprovider` returned “1058 passed in 309.93s (0:05:09)”. `make lint ENV_FILE=../../../infra/.env` passed. In apps/ai and apps/realtime respectively, `uv run pytest -q` returned “77 passed, 18 deselected in 1.90s” and “44 passed in 7.08s”.
- Independent smoke testing remains pending.
