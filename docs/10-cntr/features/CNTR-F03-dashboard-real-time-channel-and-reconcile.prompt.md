# CNTR-F03: Dashboard real-time channel and reconcile

Module: CNTR (Contract Core & State Machine)   Order: 3 of 8   Size: S
Depends on: CNTR-F02, AUTH-F08   Unlocks: CNTR-F08 (FE), DASH-F06

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/cntr-module.md` (including "Rules from spec v1.5", "Module assumptions" and "Assumptions about other modules") and the Implementation Reports of CNTR-F02, PLAT-F15 and AUTH-F08. Reuse `rt.publish`, `rt.register_authorizer` (the `dashboard` authorizer already exists from PLAT-F15) and the `contract.state_changed` event. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All CNTR tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Make both parties' dashboards update within 2 seconds (p95) of any contract transition or hold change (FR7.1.3, REL-1, PER-3). F02 already publishes on `contract:{id}`; this feature adds the per-user `dashboard:{user_id}` channel the contract list and the dashboards subscribe to, fixes the message shape that clients reconcile by `status_version`, and adds a measurement command so the 2-second budget is checked with real WebSocket traffic.

## 2. Context From Earlier Work
- CNTR-F02: `contracts.transition` publishes `contract:{id}` with `contract.state {contract_id, status, status_version, on_hold, ts}` after commit; hold changes (CNTR-F09) will reuse the same publisher.
- PLAT-F15: gateway `WS /ws/{channel}`, `rt.publish(channel, type, data)`, built-in authorizers `user` and `dashboard` (allowed only when the channel id equals the user id), `POST /internal/rt/authorize`.
- AUTH-F08: the gateway validates real access tokens and passes `tv`; closes with 4401 on revocation.
- Frontend contract (spec FE-10 §7): `contract.state` on `contract:{id}` and on `dashboard:{user_id}`; clients ignore a message whose `status_version` is not greater than the one they hold and refetch on a gap.
- If any of these is missing or named differently, stop and report (for names owned by NEGO, AUTH or ONBD that were planned in parallel, adapt the call site, record the difference in your report and do not change the other module).

## 3. Requirements

### Functional (FR7.1.3, REL-1, PER-3, module rule 8)
1. In `crowdraise/contracts/realtime.py` add `publish_contract_state(contract)`: builds the message once and publishes it to `contract:{contract.id}`, `dashboard:{contract.founder_id}` and `dashboard:{contract.investor_id}` with type `contract.state` and data exactly `{"type": "contract.state", "contract_id", "status", "status_version", "on_hold", "ts"}` (`ts` ISO-8601 UTC). F02's inline `rt.publish(f"contract:{id}", ...)` call is replaced by `publish_contract_state(contract)`; behaviour for the `contract:{id}` channel does not change. Publishing happens after commit (use `transaction.on_commit` if `rt.publish` does not already defer).
2. Do **not** publish to `user:{id}` (CNTR-A7). Do not put money amounts, names, hold reasons, dispute data or terms in the message.
3. Verify (and only if missing, register) that the `dashboard` authorizer allows exactly the owner; admins are not allowed on another user's dashboard channel. The `contract` authorizer from F01 stays.
4. Client reconcile protocol, written into `architecture/cntr-module.md` section "Real-time protocol" and into the OpenAPI description of `GET /contracts/{id}`:
   - Each client keeps the highest `status_version` it has seen per contract.
   - `msg.status_version <= local` → ignore. `== local + 1` → apply and refetch history. `> local + 1` → refetch the contract (gap).
   - After a reconnect (close code 1006, or 4401 and a token refresh) → refetch.
   - `status_version` also increases on hold set/clear, so `on_hold` is part of the message.
5. Management command `python manage.py measure_contract_push_latency --transitions 50 [--contract <id>]` (development and CI only; refuses to run unless `PROVIDER_MODE=fake`): creates a throw-away contract in `ACTIVE`, connects two WebSocket clients (one per party) to the running gateway on `dashboard:{user_id}` using real access tokens, performs the given number of `milestone_approved` self-transitions (the only ACTIVE self-transition needing no other module), records for every transition the time from the `transition()` call returning to the message arriving at each client, and prints `count, min, p50, p95, max` in milliseconds plus `PASS` when p95 ≤ 2000 else `FAIL` (exit code 1). It deletes what it created.
6. OpenAPI: document the WebSocket message in the schema description (not a REST operation) and add a short "Real-time" section to the contract detail description.

### Business and validation rules
- Only the user may subscribe to their own dashboard channel (module rule 8); only the contract's parties (and admins with `contracts`/`disputes`) may subscribe to `contract:{id}`.
- Messages are small (< 300 bytes) and never contain secrets or private data.
- `status_version` is the single ordering key.

### Non-functional
- Publish → receive p95 ≤ 2 s with two connected clients and 50 transitions on the dev stack (PER-3).
- Publishing failures (Redis down) must not roll back or fail the transition; they are logged at warning and counted. Clients recover through the refetch-on-gap rule.

### Out of scope
- The dashboards' own data and `dashboard.invalidate` messages (DASH-F06), the web client code (frontend), mobile push (PLAT-F16 / MOB).

## 4. Design
- **Two channels, one message.** `contract:{id}` serves the detail page, `dashboard:{user_id}` serves lists and dashboards, so a user needs one socket for all their contracts. Rejected: a `user:` publish (that channel carries notifications and would force clients to filter).
- **Version-only reconcile.** No sequence numbers beyond `status_version` and no replay buffer: a missed message is repaired by a refetch, which is cheap and simple.
- **Measurement as a command** so the 2-second claim is evidence, not an assumption; the README test wraps the same code.

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant T as transition()
  participant R as publish_contract_state
  participant P as Redis pub/sub
  participant G as RT gateway
  participant F as Founder client
  participant I as Investor client
  T->>R: after commit
  R->>P: contract:id, dashboard:founder, dashboard:investor
  P->>G: fan-out
  G-->>F: contract.state v7
  G-->>I: contract.state v7
  F->>F: v7 == local+1 → apply, refetch history
```

## 6. Implementation Steps
1. Add `realtime.py` with `publish_contract_state` and switch F02's publish call to it.
2. Check the `dashboard` authorizer behaviour against PLAT-F15 and AUTH-F08; add only what is missing.
3. Write the `measure_contract_push_latency` command.
4. Document the reconcile protocol in the architecture file and OpenAPI description.
5. Run `make lint`, `make test`; run the latency command against the dev stack.
6. Update `architecture/cntr-module.md`, `progress.md` and Section 9.

## 7. Done when
- [ ] `make lint` is clean and `make test` passes (no new tests are required for this feature).
- [ ] Manual check (dev stack up, `wscat` or the command): a client connected to `dashboard:{founder_id}` with the founder's token receives a `contract.state` message when a transition runs; the same client asking for `dashboard:{investor_id}` is refused.
- [ ] Manual check: an unrelated user cannot subscribe to `contract:{id}`; an admin with the `contracts` permission can.
- [ ] Manual check: `python manage.py measure_contract_push_latency --transitions 50` prints `PASS` with a p95 below 2000 ms; paste the real output in the report.
- [ ] Manual check: stopping Redis and running one transition still commits the transition and logs a warning.
- [ ] The reconcile protocol is in `architecture/cntr-module.md`.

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
