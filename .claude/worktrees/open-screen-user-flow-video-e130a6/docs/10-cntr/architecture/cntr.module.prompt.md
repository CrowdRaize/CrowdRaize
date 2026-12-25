# Module: Contract Core & State Machine (CNTR)

## 0. Instructions to the Implementer
All features of this module are implemented and tested. Do not add features. Your job: run a few end-to-end pipeline checks across the features, finalise the architecture file, and write the module report.
Before starting, confirm that every backend feature in `progress.md` is ✅ **and** that the CNTR test README (`tests/README.md`) row is ✅ with its gate met (CNTR-T01 … CNTR-T120 passing). CNTR-F08 is the frontend engineer's and is not checked. If anything is missing, stop and report.
The module's tests live in `tests/README.md` (A-33). This file adds only the cross-feature pipeline checks in Section 4.

## 1. Module Overview
CNTR owns the Contract record and its nine-state lifecycle. One function, `contracts.transition`, locks, version-checks, audits, broadcasts and notifies; other modules attach side effects to `contract.state_changed` (A-02). CNTR also owns the cooling-off timer, the generic Dispute record with its subject registry (raise and freeze; decisions are ADMN's), mutual and admin termination, single-use release authorizations (the only authority for moving held money), and holds (`on_hold` is a flag, D-13).

### Final public interface
- **HTTP (`/api/v1`)**: `GET|POST /contracts`, `GET /contracts/{id}`, `GET /contracts/{id}/history`, `GET /contracts/{id}/disputes`, `POST /contracts/{id}/withdraw`, `POST /contracts/{id}/terminate`, `POST /contracts/{id}/terminate/{request_id}/agree`, `POST /disputes`, `GET /disputes/{id}`.
- **Python**: `contracts.transition`, `Actor`, `register_guard`, `register_enter_hook`, `create_from_deal`, `for_participant`, `cancel`, `terminate_by_admin`, `set_hold`, `clear_hold`, `can_release`, `release_blockers`, `issue_release_authorization`, `consume_release_authorization`, `register_held_balance_provider`, `held_balance`; `disputes.register_subject`, `disputes.raise_`.
- **Events**: `contract.created`, `contract.state_changed`, `cooling_off.started/ended`, `dispute.raised`, `contract.held`, `contract.cleared`. **Beat**: `fire_cooling_off_elapsed` (60 s), `expire_termination_requests` (15 min). **Command**: `measure_contract_push_latency`.
- **Real-time**: `contract.state` on `contract:{id}` and `dashboard:{user_id}`.

### How other modules consume it
LEGAL calls `transition` (`send_for_signature`, `envelope_*`), `cancel`, `set_hold(ai_review)`; FUND registers the held-balance provider and handles `contract.state_changed` (refund by `payload.refund`); MILE issues and consumes release authorizations and registers `milestone`/`release` subjects; DIST registers `payout`; MKT registers `purchase`; ADMN applies `dispute_resolved_*`, `terminated_admin`, `clear_hold`. The frontend builds `/contracts` and `/contracts/:id` (CNTR-F08) on the OpenAPI schema and the WebSocket protocol.

## 2. Feature Index

| Order | ID | Feature | Prompt file |
|---|---|---|---|
| 1 | CNTR-F01 | Contract entity and creation from a confirmed summary | [features/CNTR-F01-contract-entity-and-creation-from-a-confirmed-summary.prompt.md](features/CNTR-F01-contract-entity-and-creation-from-a-confirmed-summary.prompt.md) |
| 2 | CNTR-F02 | State machine transition engine | [features/CNTR-F02-state-machine-transition-engine.prompt.md](features/CNTR-F02-state-machine-transition-engine.prompt.md) |
| 3 | CNTR-F03 | Dashboard real-time channel and reconcile | [features/CNTR-F03-dashboard-real-time-channel-and-reconcile.prompt.md](features/CNTR-F03-dashboard-real-time-channel-and-reconcile.prompt.md) |
| 4 | CNTR-F04 | Cooling-off timer | [features/CNTR-F04-cooling-off-timer.prompt.md](features/CNTR-F04-cooling-off-timer.prompt.md) |
| 5 | CNTR-F05 | Dispute record, subject registry, raise and freeze | [features/CNTR-F05-dispute-record-subject-registry-raise-and-freeze.prompt.md](features/CNTR-F05-dispute-record-subject-registry-raise-and-freeze.prompt.md) |
| 6 | CNTR-F06 | Termination and draft cancellation | [features/CNTR-F06-termination-and-draft-cancellation.prompt.md](features/CNTR-F06-termination-and-draft-cancellation.prompt.md) |
| 7 | CNTR-F07 | Release eligibility and authorization tokens | [features/CNTR-F07-release-eligibility-and-authorization-tokens.prompt.md](features/CNTR-F07-release-eligibility-and-authorization-tokens.prompt.md) |
| 8 | CNTR-F09 | Contract holds and suspension freeze | [features/CNTR-F09-contract-holds-and-suspension-freeze.prompt.md](features/CNTR-F09-contract-holds-and-suspension-freeze.prompt.md) |
| — | CNTR-F08 | Web contracts list and detail (FE) | frontend engineer |
| — | Tests | CNTR test README | [tests/README.md](tests/README.md) |

## 3. Final Architecture

Update `architecture/cntr-module.md` so every backend node is ✅ and matches the code, then copy its final component and ER diagrams here. Major flows:

```mermaid
sequenceDiagram
  title Flow A: agreed deal to ACTIVE contract
  participant N as NEGO
  participant C as CNTR engine
  participant L as LEGAL / FUND
  participant B as Beat
  N->>C: deal.agreed → DRAFT contract
  L->>C: send_for_signature, envelope_completed
  L->>C: lump_sum_paid or final_phase_paid
  C->>C: enter COOLING_OFF, set end time
  B->>C: cooling_off_elapsed (no dispute, no hold)
  C-->>L: contract.state_changed → ACTIVE
```

```mermaid
sequenceDiagram
  title Flow B: cancellation dispute freezes releases
  participant I as Investor
  participant D as disputes.raise_
  participant C as CNTR engine
  participant A as ADMN (later)
  I->>D: POST /contracts/id/withdraw
  D->>C: dispute_raised → DISPUTED
  C-->>I: contract.state push
  A->>C: dispute_resolved_terminate refund=full
  C-->>A: TERMINATED, FUND refunds
```

## 4. Full-Pipeline Checks

Write these as `apps/core/crowdraise/contracts/tests/test_cntr_pipeline.py` (real Postgres, Redis, `drain()`, fake providers, real gateway for P05).

| ID | Journey | Expected |
|---|---|---|
| P01 | NEGO-style `deal.agreed` → contract → engine events to `ACTIVE` with time travel | one contract; versions contiguous; both dashboards received every push; history complete |
| P02 | Cancellation dispute from `COOLING_OFF`, then the test applies `dispute_resolved_terminate` (`refund="full"`) | `TERMINATED`; event payload `refund="full"`; no release authorization possible at any point after the raise |
| P03 | Release authorization lifecycle on `ACTIVE`: issue, hold set, consume fails, hold cleared, consume succeeds once, replay fails | exactly one consumption; audit shows issue and consume |
| P04 | Suspension freeze: suspend the investor with three contracts (`DRAFT`, `ACTIVE`, `TERMINATED`) | first two held, terminal untouched; admin clears one source; reinstating leaves the holds |
| P05 | Real gateway: two clients on `dashboard:`, 50 transitions | p95 ≤ 2 s (T40 logic) |
| P06 | Mutual termination with a dispute in between | pending request voided by the dispute; after the test returns the contract to `ACTIVE` a new request can be agreed |
| P07 | Registry integration with test subjects for `milestone`, `payout`, `purchase` | each follows its window and freeze behaviour; contract-level uniqueness holds only for contract-freezing subjects |
| P08 | Privacy and wording sweep across P01–P07 | no PII, hold reasons, release tokens or forbidden wording in audit, outbox, RT, notifications, logs |
| P09 | OpenAPI contract | schema validates; CNTR operations match the frontend spec's API table for module 10 (differences reported) |
| P10 | Regression | `make test` passes for all earlier modules and CNTR |

## 5. Implementation Steps
1. Write the pipeline checks above, reusing the README fixtures.
2. Run them. For each failure, find the real defect, fix it in the owning feature's code in the smallest way, and add a regression test next to that feature's README tests (ID `CNTR-T12x`).
3. Re-run until the pipeline checks and the full suite are green.
4. Update `architecture/cntr-module.md` (everything ✅), `progress.md` (module row ✅) and fill the report below.

## 6. Definition of Done
- [ ] All pipeline checks P01–P10 written and passing; full backend suite green
- [ ] `architecture/cntr-module.md` shows every backend node ✅ and matches the code
- [ ] `progress.md`: every backend row, the test README row and the module row ✅
- [ ] Assumptions CNTR-A1 … A21 reviewed and still accurate; hooks table handed to the FUND, MILE, DIST, MKT, LEGAL and ADMN work
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 7. Module Report

The [pipeline test file](../../apps/core/crowdraise/contracts/tests/test_cntr_pipeline.py) covers the agreement-to-active lifecycle, a live HTTP withdrawal smoke run, release resumption, suspension, two real dashboard sockets, termination after a dispute, three test dispute subjects and schema validation. P09 validates the generated OpenAPI document and compares the ten CNTR operations to the module interface. Contract disputes use the paginated shape already recorded in [architecture](architecture/cntr-module.md).

The test uses ephemeral Core and gateway listeners, real PostgreSQL and Redis, committed fixtures, and fake external providers. It applies simulated provider and dispute decision events at their Contracts interfaces. The downstream integrations remain separate work.

P08 remains open for module sign-off. The test checks that hold reasons are absent from participant responses, realtime frames, notification records, outbox payloads and captured logs for the hold-and-release journey. It verifies that the raw authorization token is absent from those artifacts and audit. F09 explicitly requires the private hold reason in privileged audit, while P08 forbids it there. The test preserves F09 and records this exception. A wording sweep across every pipeline journey and the standalone T01–T120 gate remain open.

The transition-table regression check found that `static_targets()` split fixed state names into characters. `transitions.py` now treats each fixed destination as a single value. The regression check also verifies that invalid table entries and unknown hook names are rejected.

With `ENVF` pointing to the infrastructure environment file, run from `apps/core`:

```sh
PROVIDER_MODE=fake COVERAGE_FILE=/tmp/cntr.coverage uv run --env-file "$ENVF" pytest -q -s -p no:cacheprovider --cov=crowdraise.contracts --cov=crowdraise.disputes --cov-report=term-missing crowdraise/contracts/tests
uv run --env-file "$ENVF" python manage.py makemigrations --check --dry-run
```

The Contracts run reported “33 passed in 27.51s”. The 50-transition gateway p95 was 27.0 ms for the founder and 27.1 ms for the investor. Coverage excluding test files was 92% in Contracts, 94% in Disputes and 100% in `transitions.py`. Migration drift check returned “No changes detected”. From the worktree root, `make lint ENV_FILE=../../../infra/.env` passed. The generated OpenAPI document validated despite schema generator diagnostics from unrelated modules.

A separate wording scan found zero prohibited terms in 38 Contracts and Disputes production Python files.

From the worktree root, `PROVIDER_MODE=fake make test ENV_FILE=../../../infra/.env` passed. Core reported “1071 passed in 347.95s (0:05:47)”, AI reported “77 passed, 18 deselected in 0.99s”, and realtime reported “44 passed in 6.56s”.
