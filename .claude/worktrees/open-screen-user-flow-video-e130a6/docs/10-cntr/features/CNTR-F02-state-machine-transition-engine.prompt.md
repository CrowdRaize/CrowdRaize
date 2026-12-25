# CNTR-F02: State machine transition engine

Module: CNTR (Contract Core & State Machine)   Order: 2 of 8   Size: L
Depends on: CNTR-F01, PLAT-F06, PLAT-F15, PLAT-F16   Unlocks: CNTR-F03, CNTR-F04, CNTR-F06, FUND-F03

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/cntr-module.md` (including "Rules from spec v1.5", "Module assumptions" and "Assumptions about other modules") and the Implementation Reports of CNTR-F01, PLAT-F06, PLAT-F07, PLAT-F15, PLAT-F16 and ONBD-F13. Reuse `audit.record`, `events.emit`, `rt.publish`, `notify`, `VersionConflict` and `DomainError`. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All CNTR tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Build the one function that changes a contract's status: `contracts.transition(...)`. It implements every row of spec §9, takes the row lock, checks the version, evaluates guards, writes history and audit, emits the domain event that FUND, MILE, DIST and ADMN attach their side effects to (A-02), pushes the new state in real time and notifies both parties, all in one transaction (FR7.1.1, BO-7, REL-1). The engine never calls payment, e-sign or ledger code.

## 2. Context From Earlier Work
- CNTR-F01: `Contract` (`status`, `status_version`, `on_hold`, `cooling_off_ends_at`, `term_end_date`, `founder`, `investor`), `ContractTransition`, `contracts.party_of`, `for_participant`.
- PLAT-F06 `audit.record(...)` (ids only in `data`); PLAT-F07 `events.emit(type, payload, dedupe_key)` inside the transaction; PLAT-F15 `rt.publish(channel, type, data)` (publishes after commit); PLAT-F16 `notify(user_id, event_type, *, body, payload, path, dedupe_key)` with catalogue entries `contract.state_changed` (I, P).
- PLAT-F04 `VersionConflict(current)`; AUTH-F04 `IsActiveUser`.
- ONBD-F13/F05: `eligibility.require_accreditation(user)` (raises its own `DomainError`, expected code `accreditation_required`). If it does not exist yet under that name, stop and report.
- If any of these is missing or named differently, stop and report (for names owned by NEGO, AUTH or ONBD that were planned in parallel, adapt the call site, record the difference in your report and do not change the other module).

## 3. Requirements

### Functional (spec §9, FR7.1.1, module rules 1–4, 8)
1. In `crowdraise/contracts/transitions.py` define:
   - `Actor` (frozen dataclass: `kind` in `user, system, admin, webhook`, `user_id: UUID | None`, `label: str = ""`) with constructors `Actor.user(u)`, `Actor.admin(u)`, `Actor.system(label="")`, `Actor.webhook(source)`.
   - `EVENTS`: the 17 event names of module rule 2.
   - `TABLE`: a dict `(from_status, event) -> Rule(to=<status or callable>, ...)` with **exactly these 26 pairs** (spec §9: the 21 rows, with "dispute raised" and "investor cancels / fraud reported" both mapped to `dispute_raised`, and "Admin terminates" expanded over every non-terminal state, CNTR-A5):

     | From | Event | To |
     |---|---|---|
     | DRAFT | `send_for_signature` | PENDING_SIGNATURES |
     | DRAFT | `cancel` | TERMINATED |
     | DRAFT, PENDING_SIGNATURES, AWAITING_FUNDING, PARTIALLY_FUNDED, COOLING_OFF, DISPUTED | `terminated_admin` | TERMINATED |
     | PENDING_SIGNATURES | `envelope_completed` | AWAITING_FUNDING |
     | PENDING_SIGNATURES | `envelope_failed` | TERMINATED |
     | AWAITING_FUNDING | `lump_sum_paid` | COOLING_OFF |
     | AWAITING_FUNDING | `phase_paid` | PARTIALLY_FUNDED |
     | AWAITING_FUNDING, PARTIALLY_FUNDED | `funding_defaulted` | TERMINATED |
     | PARTIALLY_FUNDED | `phase_paid` | PARTIALLY_FUNDED (self) |
     | PARTIALLY_FUNDED | `final_phase_paid` | COOLING_OFF |
     | COOLING_OFF | `cooling_off_elapsed` | ACTIVE |
     | COOLING_OFF, ACTIVE | `dispute_raised` | DISPUTED |
     | ACTIVE | `milestone_approved`, `distribution_completed` | ACTIVE (self) |
     | ACTIVE | `completed` | COMPLETED |
     | ACTIVE | `terminated_mutual`, `terminated_admin` | TERMINATED |
     | DISPUTED | `dispute_resolved_continue` | ACTIVE, or COOLING_OFF (rule 4) |
     | DISPUTED | `dispute_resolved_terminate` | TERMINATED |

     Any other pair, including every event from a terminal state, raises `DomainError("illegal_transition", ..., {"from": status, "event": event}, 409)`. An unknown event name is `422 unknown_event`.
   - Expose `TABLE` read-only plus `allowed_events(status) -> list[str]` (used by tests and OpenAPI docs).
2. `transition(contract_id: UUID, event: str, *, actor: Actor, payload: dict | None = None, expected_status_version: int | None = None) -> Contract`, in `crowdraise/contracts/services.py`, decorated so it runs inside `transaction.atomic()` and, if called inside an outer transaction, joins it. Steps, in this order:
   1. `Contract.objects.select_for_update().get(pk=contract_id)` (`404 not_found` if missing).
   2. If `expected_status_version` is given and differs from `status_version` → `VersionConflict` (`409 version_conflict`, `details.current_version`).
   3. Look up `(status, event)` in `TABLE` → else `409 illegal_transition`.
   4. Validate the payload against the event's schema (rule 4 below) → `422 invalid_transition_payload` with `details{event, missing: [...]}`.
   5. Run the built-in guard for the event (rule 5), then guards added with `register_guard(event, fn)`, in registration order. A guard is `fn(ctx: GuardContext) -> None`, raising `DomainError` to refuse (`GuardContext(contract, event, actor, payload, now)`).
   6. Resolve the target status (a callable target receives the context).
   7. Update `status`, `status_version += 1` (self-transitions also bump) with a single `UPDATE ... WHERE id = %s AND status_version = %s`; zero rows updated is a programming error (raise).
   8. Run enter hooks registered with `register_enter_hook(to_status, fn(ctx))` (CNTR-F04 uses one for `COOLING_OFF` and one for `ACTIVE`). They run inside the transaction and may change other columns of the same locked row.
   9. Insert `ContractTransition(from_status, to_status, event, actor_kind, actor_id, reason=payload.get("reason", ""), status_version)`.
   10. `audit.record(actor=<User or None for system/webhook>, action="contract.transition", target_type="contract", target_id=contract.id, data={"from", "to", "event", "status_version", "actor_kind"}, reason=<reason or None>)`: ids and enums only, never names, emails or free text from users except the `reason` field (put the reason in the `reason` argument, not `data`).
   11. `events.emit("contract.state_changed", {"contract_id", "from", "to", "event", "status_version", "actor_kind", "actor_id", "on_hold", "payload"}, dedupe_key=f"contract:{id}:sv{status_version}")`. `payload` is the validated transition payload (it carries `refund`, `phase_seq`, `dispute_id` and similar for FUND, MILE and ADMN).
   12. `rt.publish(f"contract:{id}", "contract.state", {"contract_id", "status", "status_version", "on_hold", "ts"})` (CNTR-A7: the dashboard channels are added by CNTR-F03; there is no `user:` publish).
   13. For both parties: `notify(party_id, "contract.state_changed", body=<label sentence>, payload={"contract_id", "status", "status_version"}, path=f"/contracts/{id}", dedupe_key=f"contract:{id}:sv{status_version}")`. `body` comes from `EVENT_LABELS[event]` (table below) as "Contract update: {label}." and never contains money amounts or free text.
   Return the refreshed contract. All of 7–13 are in the same DB transaction; publishing happens after commit.
3. `EVENT_LABELS` (used for notification text and also the contract timeline; same wording as the frontend spec): `send_for_signature` "Sent for signature", `cancel` "Cancelled", `envelope_completed` "Signed by both parties", `envelope_failed` "Signing failed", `lump_sum_paid` "Investment paid", `phase_paid` "Phase paid", `final_phase_paid` "Final phase paid", `funding_defaulted` "Payment deadline missed", `cooling_off_elapsed` "Cooling-off ended", `dispute_raised` "Dispute raised", `milestone_approved` "Milestone approved", `distribution_completed` "Distribution completed", `completed` "Contract completed", `terminated_mutual` "Terminated by agreement", `terminated_admin` "Terminated by CrowdRaise", `dispute_resolved_continue` "Dispute resolved, contract continues", `dispute_resolved_terminate` "Dispute resolved, contract terminated".
4. Payload schemas (required keys; extra keys are allowed and forwarded):

   | Event | Required payload |
   |---|---|
   | `send_for_signature` | `both_approved: true`, `numeric_verification_passed: true` |
   | `cancel` | `reason` (1–2,000 chars) |
   | `envelope_completed` | `envelope_id` |
   | `envelope_failed` | `envelope_id`, `outcome` in `declined, voided, expired` |
   | `lump_sum_paid`, `phase_paid`, `final_phase_paid` | `phase_seq` (int ≥ 1) |
   | `funding_defaulted` | `phase_seq`, `refund = "remaining"` |
   | `cooling_off_elapsed` | none |
   | `dispute_raised` | `dispute_id`, `kind` |
   | `milestone_approved` | `milestone_id` |
   | `distribution_completed` | `distribution_id` |
   | `completed` | `all_milestones_released: true` |
   | `terminated_mutual` | `termination_request_id`, `refund = "remaining"` |
   | `terminated_admin` | `reason` (10–2,000 chars), `refund` in `none, remaining` (`none` only from DRAFT or PENDING_SIGNATURES) |
   | `dispute_resolved_continue` | `dispute_id`, `raised_from_status` (`COOLING_OFF` or `ACTIVE`) |
   | `dispute_resolved_terminate` | `dispute_id`, `refund` in `full, remaining` |

   `refund` is the instruction FUND follows when it handles a transition into TERMINATED (`none` nothing paid, `remaining` the held balance, `full` everything the investor paid including the investor fee, used for a confirmed cooling-off cancellation; CNTR-A6).
5. Built-in guards (module rule 4), each raising the stated `DomainError`:
   - `send_for_signature`: `payload.both_approved` and `payload.numeric_verification_passed` true (`409 draft_not_approved`, `409 numeric_verification_failed`); `contract.on_hold` false (`409 contract_on_hold`); `eligibility.require_accreditation(contract.investor)` (its error propagates, CNTR-A9).
   - `cooling_off_elapsed`: `on_hold` false (`409 contract_on_hold`); `now >= cooling_off_ends_at` (`409 cooling_off_not_elapsed`); no open dispute on the contract (`409 dispute_open`; implemented as a query on the `disputes` app when it exists, otherwise skipped until CNTR-F05 adds it, see CNTR-F05 step 7).
   - `completed`: `term_end_date` is null → `409 term_not_ended` (a perpetual contract never auto-completes); otherwise `now.date() >= term_end_date`, else `409 term_not_ended`.
   - `dispute_resolved_continue`: actor kind must be `admin` or `system`; target is `COOLING_OFF` when `raised_from_status == "COOLING_OFF"` and `now < cooling_off_ends_at`, else `ACTIVE` (CNTR-A8).
   - `dispute_resolved_*` and `terminated_admin`: actor kind must be `admin` (or `system` for `dispute_resolved_*` applied by ADMN's worker), else `403 forbidden_role`.
   - `terminated_mutual`: actor kind `user`.
   - Events driven by external facts (`envelope_*`, `*_paid`, `funding_defaulted`, `milestone_approved`, `distribution_completed`) are **not** blocked by a hold: a hold stops signing, releases, payouts and auto-advance, but it never hides a real payment or signature (CNTR-A12).
6. `register_guard(event, fn)` and `register_enter_hook(status, fn)` are import-safe (called from other apps' `AppConfig.ready()`); registering for an unknown event raises at startup.
7. History endpoint: `GET /api/v1/contracts/{id}/history` (participants and admins as in CNTR-F01, `404` otherwise), cursor-paginated `{results, next_cursor}`, ordered by `status_version` ascending, items `{id, from_status, to_status, event, label, actor_kind, actor_id (null unless the actor is the caller or an admin), reason, status_version, created_at}`. The frontend reads `.results`. Hold entries written by CNTR-F09 appear here too.
8. There is **no HTTP endpoint** that accepts an event name. Only feature endpoints (CNTR-F05, F06 and the later modules) and internal callers invoke `transition`.
9. A module-level assertion test hook: `contracts.transitions.assert_table_complete()` verifies at import that every non-terminal state has an outgoing `terminated_admin` and every target is a known state.

### Business and validation rules
- Nine states, two terminal (module rule 1, A-08). `status` is written **only** in `transitions.py` (rule 3 of the module; a grep-style test in the README enforces it).
- Self-transitions bump `status_version`, write history, audit, event, push and notification like any other (spec §9 invariants).
- Concurrent transitions on one contract are serialised by the row lock; exactly one of two racing identical events succeeds, the other gets `409 illegal_transition` or `409 version_conflict`.
- Audit entries carry ids and enums only (instructions §5.5).
- Notifications use the shared catalogue entry `contract.state_changed`; nothing marks them mandatory (spec §11).

### Non-functional
- One transition ≤ 25 ms of Python plus ≤ 12 queries (lock, update, history, audit, outbox, two notifications).
- 100% transition coverage is required by the README tests (spec §10 Maintainability).

### Out of scope
- Cooling-off timestamps (F04), dispute creation (F05), termination requests (F06), release tokens (F07), hold services (F09), anything money-related.

## 4. Design
- **One module-level `TABLE` of data**, not an if/else chain, so the 26 pairs can be asserted, rendered into docs and tested exhaustively.
- **Guards and hooks are registries** so LEGAL, FUND and MILE can add their own checks (for example LEGAL's "no AI-review hold" is the generic hold guard) without CNTR importing them. The engine imports no payment or e-sign code (A-02).
- **Optimistic version is optional**: internal callers (webhooks, beat tasks) usually do not know the version and rely on the row lock; user-facing callers may pass it.
- **Publish after commit** so clients never see a state that rolled back. The outbox event gives at-least-once delivery to handlers.

## 5. Architecture Diagrams

```mermaid
flowchart TB
  C[caller: webhook, beat, API] --> T[transition]
  T --> L[row lock + version check]
  L --> R{TABLE has from+event?}
  R -- no --> X[409 illegal_transition]
  R -- yes --> G[payload + guards]
  G --> U[update status, status_version+1]
  U --> H[enter hooks]
  H --> W[history + audit]
  W --> E[outbox contract.state_changed]
  W --> N[notify both parties]
  E -. after commit .-> P[rt.publish contract:id]
```

```mermaid
stateDiagram-v2
  [*] --> DRAFT
  DRAFT --> PENDING_SIGNATURES: send_for_signature
  PENDING_SIGNATURES --> AWAITING_FUNDING: envelope_completed
  AWAITING_FUNDING --> PARTIALLY_FUNDED: phase_paid
  AWAITING_FUNDING --> COOLING_OFF: lump_sum_paid
  PARTIALLY_FUNDED --> COOLING_OFF: final_phase_paid
  COOLING_OFF --> ACTIVE: cooling_off_elapsed
  COOLING_OFF --> DISPUTED: dispute_raised
  ACTIVE --> DISPUTED: dispute_raised
  DISPUTED --> ACTIVE: resolved_continue
  DISPUTED --> COOLING_OFF: resolved_continue
  ACTIVE --> COMPLETED: completed
  ACTIVE --> TERMINATED: terminated_*
  DISPUTED --> TERMINATED: resolved_terminate
```

## 6. Implementation Steps
1. Write `transitions.py`: `Actor`, `EVENTS`, `TABLE`, payload schemas, `EVENT_LABELS`, `GuardContext`, the registries and `assert_table_complete()`.
2. Write `services.transition` in the order of requirement 2, plus the built-in guards.
3. Add the history selector, serializer, view and URL; add OpenAPI examples for `illegal_transition`, `version_conflict`, `invalid_transition_payload`.
4. Check that the PLAT notification catalogue has `contract.state_changed` (I, P); if not, add exactly that entry and say so in the report.
5. Run `make lint`, `make test`; do the manual checks in Section 7.
6. Update `architecture/cntr-module.md`, `progress.md` and Section 9.

## 7. Done when
- [ ] `make lint` is clean and `make test` passes (no new tests are required for this feature).
- [ ] Manual check (Django shell, contract in `DRAFT`): `transition(id, 'send_for_signature', actor=Actor.system(), payload={'both_approved': True, 'numeric_verification_passed': True})` moves it to `PENDING_SIGNATURES` with `status_version=2`, one `ContractTransition`, one `contract.state_changed` outbox event and two notifications (founder, investor).
- [ ] Manual check: `transition(id, 'completed', ...)` on a `DRAFT` contract raises `409 illegal_transition` with `details{from: 'DRAFT', event: 'completed'}`; a transition out of `TERMINATED` also raises it.
- [ ] Manual check: `expected_status_version` that is one behind returns `409 version_conflict`.
- [ ] Manual check: `send_for_signature` on a contract with `on_hold=True` returns `409 contract_on_hold`, and `status_version` is unchanged.
- [ ] Manual check: `GET /api/v1/contracts/{id}/history` returns the creation row and the new row in order, as `{results, next_cursor}`; a non-participant gets `404`.
- [ ] `python -c` or shell check: `len(TABLE) == 26`.
- [ ] `grep -rn "\.status = \|status=" crowdraise/contracts --include=*.py` shows no assignment to `Contract.status` outside `transitions.py` and `services.transition` (tests and factories excluded).
- [ ] `/api/v1/schema` lists the history operation; no operation takes an event name.

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/cntr-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] `progress.md` updated
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report (left blank; the Implementer fills this in)
- Files created/modified (with one-line purpose each)
- Public interface as actually built (signatures/routes), including any deviations from Section 4 and why
- Commands run and real results (`make lint`, `make test` summary line, manual checks)
- Notes for the next engineer: how to call and extend this feature, pitfalls
- Known limitations and follow-ups
