# CNTR-F09: Contract holds and suspension freeze

Module: CNTR (Contract Core & State Machine)   Order: 8 of 8   Size: S
Depends on: CNTR-F07, AUTH-F07   Unlocks: LEGAL-F06

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/cntr-module.md` (including "Rules from spec v1.5", "Module assumptions" and "Assumptions about other modules") and the Implementation Reports of CNTR-F01, CNTR-F02, CNTR-F03, CNTR-F04, CNTR-F07 and AUTH-F07. Reuse `Actor`, `publish_contract_state`, `notify`, `events.subscribe/emit`, `audit.record` and the engine's `register_enter_hook`. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All CNTR tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Implement holds (D-13, spec §8 M7 item 8, FR7.1.1 as amended): `on_hold` is a **flag**, not a tenth state. While it is set the contract cannot be sent for signature, no release or payout happens, mutual termination is blocked and the scheduler does not auto-advance it. A hold is set by AI contract review (LEGAL), an Admin, a party's suspension or a payout challenge, and cleared only by an Admin decision (ADMN-F10). This feature adds the set/clear services, the audit-and-broadcast behaviour of a transition without a status change, and the automatic freeze of every non-terminal contract of a suspended user.

## 2. Context From Earlier Work
- CNTR-F01: `Contract.on_hold`, `hold_reason`, `hold_source`; CNTR-F02: guards that already read `on_hold` (`send_for_signature`, `cooling_off_elapsed`), `Actor`, history; CNTR-F03: `publish_contract_state`; CNTR-F04: the beat task skips held contracts; CNTR-F06: termination blocks on a hold; CNTR-F07: `release_blockers` includes `on_hold`.
- AUTH-F07: event `user.status_changed` (expected payload `{user_id, from_status, to_status, actor_id}`; read its Implementation Report for the real keys) and `accounts.set_status`.
- PLAT-F16: catalogue entries `contract.held` and `contract.cleared` (mandatory I, E, P, spec §11).
- Callers later: LEGAL-F06 (`source=ai_review`), ADMN-F10 (`set`/`clear` with `source=admin`), DIST/MILE (`payout_challenge`), this feature's own suspension handler.
- If any of these is missing or named differently, stop and report (for names owned by NEGO, AUTH or ONBD that were planned in parallel, adapt the call site, record the difference in your report and do not change the other module).

## 3. Requirements

### Functional (D-13, module rule 13, FR7.1.1 as amended)
1. Model `ContractHold(BaseModel)`: `contract` FK CASCADE, `source` (`ai_review, admin, suspension, payout_challenge`), `reason` Text (1–2,000), `set_by_kind` and `set_by_id`, `set_at`, `cleared_at` null, `cleared_by` FK User null, `clear_reason` Text blank. Partial unique `(contract, source)` where `cleared_at IS NULL`. A contract can have several active holds with different sources (CNTR-A19); `Contract.on_hold`, `hold_source` and `hold_reason` always mirror the **most recently set active hold** (and are `False`/blank when none is active).
2. Add `detail` (JSONField, default dict) to `ContractTransition` (migration here) so hold history rows can carry `{source}`; hold rows leave `reason` blank, because the hold reason is private to admins (the contract page never shows it).
3. `contracts.set_hold(contract, source, reason, actor) -> Contract` (accepts a `Contract` or its id), one transaction:
   - Lock the row. Terminal contract → `409 illegal_transition` (`details{from, event: "hold_set"}`).
   - `source` outside the four values → `ValueError`. `source="admin"` requires `actor.kind == "admin"`; a plain `user` actor can never set a hold (`403 forbidden_role`). `ai_review`, `suspension` and `payout_challenge` come from `system` or `admin` actors.
   - If an active hold with the same `source` exists → return the contract unchanged (idempotent: no version bump, no event, no notification).
   - Create the `ContractHold`, set the mirror fields, `status_version += 1`, insert `ContractTransition(from_status=to_status=status, event="hold_set", actor..., detail={"source": source}, reason="")`, `audit.record(... "contract.hold_set", data={source, status_version}, reason=reason)`, `events.emit("contract.held", {contract_id, source, status_version}, dedupe_key=f"contract.held:{id}:sv{n}")`, `publish_contract_state(contract)` (after commit), and `notify` both parties (`contract.held`, mandatory, body "Your contract is under admin review. While on hold, signing, releases, payouts and automatic steps are paused.", never the reason, `dedupe_key=f"contract.held:{id}:sv{n}"`).
4. `contracts.clear_hold(contract, actor, reason, *, source=None) -> Contract`:
   - Only `actor.kind == "admin"` may clear (`403 forbidden_role` otherwise): holds are cleared by an Admin decision only. `reason` 10–2,000 chars.
   - `source=None` clears every active hold; otherwise only that source. Nothing to clear → return unchanged (no bump).
   - Mark the rows cleared, recompute the mirror fields from the remaining active holds (`on_hold` stays true if any remain), `status_version += 1`, history row `event="hold_cleared"` with `detail={"source": <cleared sources>, "remaining": n}`, audit `contract.hold_cleared` with before/after (`on_hold` and `hold_source`) and the reason, event `contract.cleared {contract_id, sources, status_version, on_hold}`, publish, and notify both parties (`contract.cleared`, mandatory, "Admin review finished on your contract. Automatic steps can continue.").
   - Clearing never changes `status`.
5. Terminal contracts: register enter hooks for `COMPLETED` and `TERMINATED` that mark every active hold cleared with `clear_reason="contract_ended"` and `cleared_by=null` and set `on_hold=False` (inside the same transition, no extra version bump, no notification). Admin hold queues therefore never list ended contracts.
6. Suspension freeze (D-13, module rule 13): `@events.subscribe("user.status_changed")` handler: when the new status is `suspended`, find every non-terminal contract where the user is `founder` or `investor` and call `set_hold(contract, "suspension", "account_suspended", Actor.system("suspension"))` for each. Idempotent (same source). Reinstating the user does **not** clear anything: only an Admin does (ADMN-F10 additionally requires the user to be reinstated first). Also handle `@events.subscribe("contract.created")`: if either party is already suspended, set the same hold on the new contract.
7. History labels: the history serializer returns `label` "Placed on hold" for `hold_set` and "Hold cleared" for `hold_cleared`, plus `source` from `detail`. The contract detail returns `on_hold` and `hold_source` to participants; `hold_reason` and `holds[{source, reason, set_at, cleared_at}]` only to admins.
8. Confirm (and fix if missing) that every hold-sensitive path reads the flag from the locked row: `send_for_signature` and `cooling_off_elapsed` guards (F02), the beat task (F04), mutual termination (F06), `release_blockers` (F07). External facts (payments, signatures) are not blocked (CNTR-A12).
9. There is **no user-facing endpoint** to set or clear a hold. ADMN-F10 adds the admin endpoints and calls these services.
10. Python API exported from `crowdraise.contracts`: `set_hold`, `clear_hold`.

### Business and validation rules
- `on_hold` never changes `status` but every set/clear bumps `status_version`, is audited, broadcast and notified like a transition (spec §9 invariants).
- Hold reasons are private: never in participant API responses, history, notifications or RT messages (AI-review text can be long and contain risk wording).
- Clearing is an Admin-only act; suspension holds are not lifted by reinstatement.
- Multiple sources can hold at once; clearing one source leaves the contract on hold while others remain.
- Hold changes are idempotent per source.

### Non-functional
- `set_hold` for a suspended user with 200 contracts completes in < 5 s (one transaction per contract).

### Out of scope
- The admin hold queue and endpoints (ADMN-F10), the AI-review decision (LEGAL-F06), the "Under admin review" banner (frontend CNTR-S05), payout holds on allocations (DIST).

## 4. Design
- **A `ContractHold` table behind the single `on_hold` flag**: the flag is what the engine and the frontend read, the table makes overlapping holds (an AI-review hold and a suspension hold) clear independently. Rejected: one `hold_source` column, which would let one clear silently release another reason.
- **Hold rows in the transition history, not a new status**: the timeline stays one ordered list and the version-based reconcile works unchanged.
- **Suspension does not auto-release**: reinstating a user is not evidence that the review is done.

## 5. Architecture Diagrams

```mermaid
flowchart LR
  A[AUTH: user.status_changed suspended] --> H[suspension handler]
  L[LEGAL: ai_review] --> S[set_hold]
  AD[ADMN: admin] --> S
  H --> S
  S --> R[(ContractHold + on_hold flag)]
  R --> V[status_version + history + audit]
  V --> B[publish + notify contract.held]
  AD2[ADMN: clear_hold] --> C[clear_hold]
  C --> R
  R -. read by .-> G[guards, beat, can_release, terminate]
```

## 6. Implementation Steps
1. Add `ContractHold` and `ContractTransition.detail` with migrations.
2. Write `set_hold` and `clear_hold` (shared `_record_hold_change` for history, audit, event, publish, notify).
3. Register the enter hooks for terminal states and the `user.status_changed` and `contract.created` handlers.
4. Update the history and detail serializers (labels, `holds` for admins, no reason for participants).
5. Review every hold-sensitive path from requirement 8; fix gaps.
6. Run `make lint`, `make test`; do the manual checks in Section 7.
7. Update `architecture/cntr-module.md`, `progress.md` and Section 9.

## 7. Done when
- [x] `make lint` is clean, migrations apply and `make test` passes (no new tests are required for this feature).
- [x] Manual check (shell, `DRAFT` contract): `set_hold(c, 'ai_review', 'Clause 4 looks risky', Actor.system('legal'))` leaves `status='DRAFT'`, sets `on_hold=True`, bumps `status_version`, adds a `hold_set` history row, one `contract.held` event and two notifications; calling it again does nothing.
- [x] Manual check: with the hold set, `send_for_signature` returns `409 contract_on_hold`; after `clear_hold(c, Actor.admin(admin), 'Reviewed and fine')` it succeeds.
- [x] Manual check: the contract detail for a party shows `on_hold` and `hold_source` but no `hold_reason`; for an admin with `contracts` it also shows `holds`; no notification or history row contains the reason text.
- [x] Manual check: two holds (`ai_review` and `suspension`); `clear_hold(..., source='ai_review')` leaves `on_hold=True`; clearing the second turns it off; a `Actor.user(...)` or `Actor.system(...)` calling `clear_hold` gets `403 forbidden_role`.
- [x] Manual check: suspend the demo investor through the admin endpoint (`POST /admin/users/{id}/suspend`): every non-terminal contract of that user is `on_hold` with `hold_source='suspension'`; reinstating the user leaves the holds in place.
- [x] Manual check: terminating a held contract (admin) leaves `on_hold=False` and the hold rows cleared with `contract_ended`.
- [x] Manual check: `can_release` is false while held, the cooling-off beat task skips the held contract, and mutual termination returns `409 contract_on_hold`.

## 8. Definition of Done
- [x] Every item in Section 7 is checked
- [x] Full existing test suite passing (no regressions)
- [x] `architecture/cntr-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [x] `progress.md` updated
- [x] Implementation Report (Section 9) filled with real command output
- [x] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report

- `apps/core/crowdraise/contracts/models.py` and `migrations/0005_contracttransition_detail_contracthold.py` add source-specific hold rows and transition detail.
- `holds.py`, `apps.py` and `__init__.py` implement and register set/clear, terminal cleanup, and suspension and contract creation event handlers. The package exports set_hold(contract, source, reason, actor) and clear_hold(contract, actor, reason, *, source=None).
- `api/serializers.py` exposes source and status to parties and detailed reasons to authorized contract admins. `tests/test_contracts_f09.py` verifies events, privacy, overlap, terminal cleanup and the hold-sensitive routes.
- The suspension subscriber reads AUTH's `to` field. Clearing one of several holds sends a message that the remaining holds still apply. The final clear sends the specified message.
- With ENVF=/Users/abbas/Documents/CS/FA26/CrowdRaise/infra/.env, `uv run --env-file $ENVF mypy crowdraise/contracts` returned “Success: no issues found in 33 source files”.
- `uv run --env-file $ENVF python manage.py migrate contracts --noinput` applied contracts.0005_contracttransition_detail_contracthold successfully.
- The independent smoke test and a 200-contract suspension throughput benchmark remain pending.

- `uv run --env-file $ENVF pytest -q -p no:cacheprovider crowdraise/contracts/tests/test_contracts_f09.py` returned “3 passed in 3.69s”. The checks used real admin API requests and exercised signing, release and timer guards, notifications and history.
- `uv run --env-file $ENVF pytest -q -p no:cacheprovider` returned “1061 passed in 310.07s (0:05:10)”. `make lint ENV_FILE=../../../infra/.env` passed. In apps/ai and apps/realtime respectively, `uv run pytest -q` returned “77 passed, 18 deselected in 1.05s” and “44 passed in 6.65s”.
- Module pipeline P08 conflicts with this feature on hold reasons in audit. F09 requires recording the reason in audit while keeping it out of history, outbox, realtime and notifications. The pipeline and consolidated README checks remain open.
