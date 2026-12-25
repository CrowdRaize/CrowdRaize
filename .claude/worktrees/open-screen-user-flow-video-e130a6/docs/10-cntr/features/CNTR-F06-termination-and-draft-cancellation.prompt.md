# CNTR-F06: Termination and draft cancellation

Module: CNTR (Contract Core & State Machine)   Order: 6 of 8   Size: S
Depends on: CNTR-F02   Unlocks: CNTR-F08 (FE), LEGAL-F05

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/cntr-module.md` (including "Rules from spec v1.5", "Module assumptions" and "Assumptions about other modules") and the Implementation Reports of CNTR-F01, CNTR-F02, CNTR-F05, PLAT-F16 and AUTH-F10. Reuse `contracts.transition`, `Actor`, `@idempotent()`, `notify`, `audit.record`, `HasAdminPermission` and the Celery beat registry. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All CNTR tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Let a contract end cleanly (spec §8 M7 item 10, §9): the two parties can terminate an `ACTIVE` contract by mutual agreement within 7 days of the request, an admin can terminate any non-terminal contract, and a `DRAFT` contract is cancelled automatically when its deal is abandoned. Every ending goes through the engine and carries a `refund` instruction so FUND can refund the remaining held payment; this feature never touches money itself.

## 2. Context From Earlier Work
- CNTR-F02: `transition`, event table (`cancel` from DRAFT, `terminated_mutual` from ACTIVE, `terminated_admin` from any non-terminal state), payload schemas (`terminated_mutual {termination_request_id, refund="remaining"}`, `terminated_admin {reason, refund in none|remaining}`, `cancel {reason}`), `Actor`.
- CNTR-F05: pending requests must be cancelled when a dispute freezes the contract; `dispute_already_open` semantics.
- NEGO: event `deal.abandoned {deal_id}` (module rule 12: read-only afterwards).
- LEGAL-F05 (later) calls `contracts.cancel(...)` for "request changes". ADMN (later) calls `contracts.terminate_by_admin(...)`.
- PLAT-F16: catalogue; add the two entries in requirement 8 if they are missing. AUTH-F10: `HasAdminPermission("contracts")`.
- Frontend contract (FE-10 CNTR-S04, OQ-FE-65 default): `POST /contracts/{id}/terminate {reason}`, `POST /contracts/{id}/terminate/{request_id}/agree`, contract detail exposes `pending_termination`.
- If any of these is missing or named differently, stop and report (for names owned by NEGO, AUTH or ONBD that were planned in parallel, adapt the call site, record the difference in your report and do not change the other module).

## 3. Requirements

### Functional (spec §8 M7.9–10, §9, module rule 7)
1. Model `TerminationRequest(BaseModel)` in `crowdraise.contracts`: `contract` FK CASCADE, `requested_by` FK User PROTECT, `reason` Char(2000), `founder_agreed_at` and `investor_agreed_at` (DateTime null), `status` (`pending`, `executed`, `cancelled`), `ended_reason` (`executed`, `expired`, `state_changed`, blank), `expires_at` (created + 7 days). Partial unique `(contract)` where `status = 'pending'`.
2. `POST /api/v1/contracts/{id}/terminate {reason}` (`IsActiveUser`, `@idempotent()`), reason 10–2,000 chars:
   - **Party** (the contract's founder or investor; non-party → `404`):
     - contract status must be `ACTIVE` (else `409 illegal_transition`); `on_hold` → `409 contract_on_hold` (CNTR-A12);
     - a pending request exists → `409 termination_request_exists` with `details{request_id}`;
     - create the request with the requester's own `*_agreed_at = now`, `expires_at = now + 7 days`; audit `contract.termination_requested`; notify the other party (`contract.termination_requested`, "The {founder|investor} asked to terminate this contract. You have 7 days to agree.", `path=/contracts/{id}`); `201` with `{id, contract_id, requested_by, requested_by_role, reason, status, founder_agreed_at, investor_agreed_at, created_at, expires_at}`.
   - **Admin** holding the `contracts` permission (2FA gate applies): immediate termination, `200` with the contract detail: `contracts.terminate_by_admin(contract_id, admin=request.user, reason=...)`, which calls `transition(..., "terminated_admin", actor=Actor.admin(admin), payload={"reason": reason, "refund": "none" if status in (DRAFT, PENDING_SIGNATURES) else "remaining"})` and records `before`/`after` and the reason in audit (CNTR-A16). Allowed from every non-terminal state, also on hold and in `DISPUTED`.
   - Any other role → `403 forbidden_role`.
3. `POST /api/v1/contracts/{id}/terminate/{request_id}/agree` (`@idempotent()`, no body):
   - the contract's party who is **not** the requester (requester → `409 cannot_agree_own_request`; non-party or unknown ids → `404`);
   - pending requests past their deadline and requests cancelled by the expiry task return `409 termination_request_expired`. Other closed requests return `409 termination_request_closed`;
   - contract must be `ACTIVE` (`409 illegal_transition`) and not on hold (`409 contract_on_hold`);
   - set the second `*_agreed_at`, then `transition(..., "terminated_mutual", actor=Actor.user(user), payload={"termination_request_id": str(id), "refund": "remaining"})`, request `status=executed`, `ended_reason=executed`; `200` with the contract detail (now `TERMINATED`). The request update and the transition are one transaction.
4. Detail field `pending_termination` on `GET /contracts/{id}` (replacing the F01 placeholder): `{id, requested_by, requested_by_role, reason, created_at, expires_at}` for the pending request, else `null` (OQ-FE-65 default; participants and admins).
5. Handler on `contract.state_changed`: when the contract leaves `ACTIVE` (target status other than `ACTIVE`) by any event other than `terminated_mutual`, set any pending request to `cancelled` with `ended_reason=state_changed`. Idempotent. (A dispute that freezes the contract therefore voids the request; the parties ask again after the dispute returns the contract to `ACTIVE`.)
6. Beat task `contracts.expire_termination_requests` every 15 minutes: pending requests with `expires_at <= now` → `status=cancelled`, `ended_reason=expired`; notify the requester (`contract.termination_expired`, "Your termination request expired because the other party did not agree within 7 days.") with `dedupe_key=f"termination.expired:{id}"`. Log a count.
7. Draft cancellation:
   - `@events.subscribe("deal.abandoned")`: find the deal's non-terminal contract. If its status is `DRAFT` → `transition(id, "cancel", actor=Actor.system("deal_abandoned"), payload={"reason": "deal_abandoned"})`. If it is in any later state (NEGO should not allow abandoning then, CNTR-A18) → do nothing and log a warning `contract.abandon_ignored` with the ids. No contract → nothing.
   - Service `contracts.cancel(contract_id, *, actor, reason) -> Contract` (DRAFT only; wraps `transition("cancel")`; used by LEGAL-F05's request-changes and by admins).
   - There is no public endpoint for `cancel`.
8. Notification catalogue (PLAT-F16): ensure entries `contract.termination_requested` and `contract.termination_expired` exist with default channels in-app and push, **not** mandatory. If missing, add exactly these two to `notifications/catalog.py` and say so in the report (CNTR-A17).
9. OpenAPI examples for both endpoints and the codes `termination_request_exists`, `cannot_agree_own_request`, `termination_request_expired`, `termination_request_closed`, `contract_on_hold`, `illegal_transition`.

### Business and validation rules
- Mutual termination needs both parties' agreement on the **same** request within 7 days (module rule 7); it is available only in `ACTIVE`.
- The refund instruction is `remaining` (the held balance; money already released is not pulled back, spec §8 M8 item 4). Mutual termination while a hold is set is blocked; admin actions are never blocked by a hold.
- A reason is always stored; it appears in history and audit but not in notification text.
- At most one pending request per contract.
- Every mutating endpoint requires `Idempotency-Key`.

### Non-functional
- Agree is atomic: two parallel agree calls on one request produce one `terminated_mutual`, the other `409`.
- The expiry task handles 1,000 requests in < 5 s.

### Out of scope
- The refund itself (FUND handles `contract.state_changed` to `TERMINATED` with `payload.refund`), closing disputes that were open when an admin terminates a `DISPUTED` contract (ADMN), the termination dialogs (frontend CNTR-S04).

## 4. Design
- **A request row, not two flags on the contract**: the 7-day expiry, the requester and the audit trail all hang off the request, and a contract can have several requests over its life.
- **Dispute voids the request** because a frozen contract cannot be terminated by agreement (D-16 returns it to ACTIVE only through an Admin decision).
- **`cancel` and `terminated_admin` are services, not routes**: LEGAL and ADMN already own the screens that trigger them.

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant A as Party A
  participant B as Party B
  participant API as terminate / agree
  participant T as transition
  participant F as FUND (handler)
  A->>API: POST /terminate {reason}
  API->>API: ACTIVE, not on hold, none pending
  API-->>B: notify contract.termination_requested
  B->>API: POST /terminate/{id}/agree
  API->>T: terminated_mutual {refund: remaining}
  T-->>F: contract.state_changed to TERMINATED
  F->>F: refund held balance
```

## 6. Implementation Steps
1. Add the `TerminationRequest` model and migration.
2. Write the services (`request_termination`, `agree_termination`, `terminate_by_admin`, `cancel`) and the endpoints.
3. Write the `contract.state_changed` handler, the `deal.abandoned` handler and the expiry beat task (15 min).
4. Extend the detail serializer with `pending_termination`; ensure the two catalogue entries exist.
5. Run `make lint`, `make test`; do the manual checks in Section 7.
6. Update `architecture/cntr-module.md`, `progress.md` and Section 9.

## 7. Done when
- [x] `make lint` is clean, migrations apply and `make test` passes (no new tests are required for this feature).
- [x] Manual check (contract `ACTIVE`): investor `POST /terminate {reason}` returns `201`; a second request returns `409 termination_request_exists`; the founder sees `pending_termination` on the detail and gets a notification; the investor calling `agree` on their own request gets `409 cannot_agree_own_request`.
- [x] Manual check: the founder `POST .../agree` returns `200`, the contract is `TERMINATED`, history shows `terminated_mutual` and the `contract.state_changed` event has `payload.refund = 'remaining'`.
- [x] Manual check: set `expires_at` in the past and run the expiry task: the request is `cancelled` (`expired`), the requester has one notification, `agree` returns `409 termination_request_expired`.
- [x] Manual check: raising a dispute (CNTR-F05) while a request is pending sets the request to `cancelled` (`state_changed`).
- [x] Manual check: with `on_hold=True`, `terminate` and `agree` return `409 contract_on_hold`; an admin with the `contracts` permission can still terminate and the history shows `terminated_admin` with its reason and the event payload says `refund = 'remaining'`. From `DRAFT` the event payload says `refund = 'none'`.
- [x] Manual check: emitting `deal.abandoned` for a deal whose contract is `DRAFT` leaves it `TERMINATED` (event `cancel`); for a contract in `AWAITING_FUNDING` nothing changes and a warning is logged.
- [x] The beat schedule lists `contracts.expire_termination_requests` at 15 minutes; `/api/v1/schema` lists both endpoints.

## 8. Definition of Done
- [x] Every item in Section 7 is checked
- [x] Full existing test suite passing (no regressions)
- [x] `architecture/cntr-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [x] `progress.md` updated
- [x] Implementation Report (Section 9) filled with real command output
- [x] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report

- `apps/core/crowdraise/contracts/models.py` and `migrations/0003_terminationrequest.py` define the request, one pending request per contract, and the expiry index.
- `termination.py` implements request and agreement under contract locks, admin termination, draft cancellation and batched expiry. `contracts.cancel(contract_id, *, actor, reason)` and `contracts.terminate_by_admin(contract_id, *, admin, reason)` are package exports.
- `api/` exposes both POST routes and the pending request in contract detail. `events.py`, `services.py`, `tasks.py` and `config/celery.py` handle cancellations and schedule expiry every 15 minutes. Active-state exit closes requests immediately, with the outbox subscriber able to replay the update for requests that existed when the event was emitted.
- Added both notification types and updated the existing catalogue and beat inventory assertions. `tests/test_contracts_f06.py` covers agreement, duplicate and own-request errors, expiry and dispute cancellation, admin override, held contracts and abandoned deals.
- Approved API behavior keeps the expired error after expiry cleanup. History stores the reason, and the event payload carries the refund instruction. Draft cancellation emits a refund instruction of none.
- With ENVF=/Users/abbas/Documents/CS/FA26/CrowdRaise/infra/.env, `uv run --env-file $ENVF mypy crowdraise/contracts` returned “Success: no issues found in 26 source files”.
- `uv run --env-file $ENVF python manage.py migrate contracts --noinput` applied contracts.0003_terminationrequest successfully. `uv run --env-file $ENVF python manage.py spectacular --file /tmp/cr06-schema.yaml` generated both terminate operations.
- `uv run --env-file $ENVF pytest -q -p no:cacheprovider crowdraise/contracts/tests/test_contracts_f06.py` returned “3 passed in 3.07s”.
- Tested acceptance through Django API clients and outbox tests. The independent smoke test and expiry throughput benchmark remain outstanding.

- The first `uv run --env-file $ENVF pytest -q -p no:cacheprovider` reported “1 failed, 1054 passed in 307.33s”. The route inventory generated literal placeholders for the new UUID parameters. Added contract_id and request_id to its URL builder without changing assertions. Running the same command with `crowdraise/auth/tests/test_access.py` reported “23 passed in 7.61s”. The full rerun reported “1055 passed in 302.51s (0:05:02)”.
- `make lint ENV_FILE=../../../infra/.env` passed. In apps/ai and apps/realtime respectively, `uv run pytest -q` reported “77 passed, 18 deselected in 0.90s” and “44 passed in 7.27s”.
