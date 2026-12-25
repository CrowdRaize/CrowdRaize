# DASH-F06: Dashboard real-time wiring

Module: DASH (Founder & Investor Dashboards and Workspace Sync)   Order: 6 of 6   Size: S
Depends on: DASH-F05, CNTR-F03   Unlocks: DASH-F07, MOB-F04

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/dash-module.md` (DASH-A5, A17 and the "Event → section map") and the Implementation Reports of DASH-F01 (`cache`), DASH-F02, DASH-F05 (`progress.updated`, access rules), CNTR-F03 (what it already pushes on `dashboard:{user_id}`), PLAT-F15 (`rt.publish`) and the events of FUND, MILE, DIST and NEGO as built (payload keys). Reuse them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All DASH tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Make both dashboards update live: when a contract changes state, a payment lands or fails, a milestone moves, a release or distribution completes, a deal changes or fresh progress arrives, the people affected get one `dashboard.invalidate {sections[]}` message on `dashboard:{user_id}` and refetch (spec M9 item 6, §8 M9.6). The user's dashboard cache is cleared first, so the refetch is never stale (DASH-A5).

## 2. Context From Earlier Work
- DASH-F01/F02: `dashboards.cache.get_or_build(role, user_id, builder)` and `invalidate(role, user_id)`, `readers`.
- DASH-F05: event `progress.updated`; `integrations.progress.can_view`; the investor relationship readers.
- CNTR-F03 (CNTR-A7): contract state changes are already pushed as `contract.state` to `contract:{id}` and `dashboard:{founder|investor}`. Leave that as it is; this feature adds a second, different message type on the same channel.
- PLAT-F15: `rt.publish(channel, type, data)` (after commit; plain call outside a transaction) and the built-in `dashboard` authorizer (a user may subscribe only to their own channel).
- Event names and payloads (as built; adapt in `dashboards/events.py` when a payload differs and report): CNTR `contract.created`, `contract.state_changed {contract_id, …}`; FUND `phase.paid`, `payment.succeeded`, `payment.failed`, `payment.returned`, `payment.late_received`, `refund.completed`; MILE `milestone.submitted|approved|rejected|escalated|overdue`, `release.completed`, `payout.sent`; DIST `distribution.completed`; NEGO `deal.created`, `deal.agreed`, `deal.abandoned`, `deal.summary_ready`, `deal.summary_confirmed`; PITCH `startup.published`, `startup.updated`; DASH `progress.updated`, `integration.connected|disconnected|error|token_expired`.

## 3. Requirements

### Functional
1. **Section map** `dashboards/sections.py`: constant `SECTIONS = ("metrics", "startups", "contracts", "milestones", "funding", "activity", "investments", "progress")` and `EVENT_SECTIONS: dict[str, tuple[str, ...]]` with exactly the rows of the "Event → section map" table in the architecture file (the Implementer copies the table into code; the file and the code must match).
2. **Recipient resolver** `dashboards/recipients.py: users_for(event_type, payload) -> set[UUID]`. It looks for ids in the payload in this order and stops at the first that resolves: `contract_id` (founder and investor of the contract); `milestone_id`, `release_id`, `phase_id`, `refund_id` (through the owning contract); `distribution_id` (the startup owner plus every investor with an allocation); `deal_id` (founder and investor); `startup_id` (the owner; for `progress.updated` also every investor for whom `can_view` is true: contracts in a non-terminal state or deals in `open, summary_pending, agreed` on that startup). Only active founders and investors are returned (never admins or engineers). When nothing resolves, log WARNING `dashboards.push_unresolved` with the event type only and push nothing.
3. **Push service** `dashboards/push.py`:
   - `invalidate(user_ids, sections)`: for each user, delete both cache keys (`dash:founder:{id}`, `dash:investor:{id}`) **immediately**, add the sections to the Redis set `dash:pending:{user_id}` (expiry 30 s), and when `SET dash:flush:{user_id} NX EX 5` succeeds schedule `flush(user_id)` with `countdown=1` (Celery).
   - `flush(user_id)` (task `dashboards.flush_invalidate`): atomically read and delete the pending set (`MULTI` with `SMEMBERS` and `DEL`); when it is not empty publish `rt.publish(f"dashboard:{user_id}", "dashboard.invalidate", {"sections": sorted(sections)})`; then delete the flush key and, if new sections arrived meanwhile, call `invalidate` again. At most one message per user per second, with the union of sections (DASH-A17).
   - Redis or `rt` errors are logged and swallowed: a missed push must never fail the business transaction that emitted the event.
4. **Subscribers** `dashboards/events.py`: one `@events.subscribe(type)` handler per event type in `EVENT_SECTIONS`, each calling `recipients.users_for` and `push.invalidate`. Handlers are idempotent and cheap (no dashboard computation), and must never raise.
5. **Latency check**: management command `measure_dashboard_push_latency [--events 50]` that emits scripted `contract.state_changed` events for a demo contract against the real Redis and a spy on `rt.publish`, and prints min, p50, p95 and max seconds between the event and the publish. Target: p95 ≤ 3 s (DASH-A17). It never touches real users' data.
6. Nothing changes for the client protocol: clients subscribe to `dashboard:{their id}` as before and, on `dashboard.invalidate`, refetch `GET /dashboards/{role}`. Document the message in the architecture file: `{"channel":"dashboard:<uid>","type":"dashboard.invalidate","data":{"sections":["metrics","contracts"]},"ts":"…"}`.

### Business and validation rules
- A user receives a push only for events that concern their own contracts, deals, startups or watched progress (no leakage between users).
- The cache is cleared before the push, and again at flush, so every refetch after a push sees the new state.
- Pitch views, round dates and other hook data do not generate pushes.
- The message carries section names only, never amounts, names or ids of other parties.

### Non-functional
- A handler adds < 5 ms to the emitting transaction's post-commit work; the flush task < 20 ms.
- A burst of 200 events for one user produces at most 1 message per second.

### Out of scope
- The web client's subscription and refetch logic (frontend), mobile (MOB-F04), CNTR's own `contract.state` message.

## 4. Design
- **Invalidation, not data**: pushing the section names keeps the payload tiny and private and keeps one source of truth (the REST endpoint).
- **Cache cleared on event and at flush**: otherwise the first refetch inside the 30 s TTL could return the old numbers, and the push would look broken.
- **Coalescing with a flush key**: one payment touches five sections and three events (`payment.succeeded`, `phase.paid`, `contract.state_changed`); the client should refetch once.
- Rejected: pushing computed deltas (duplicate logic and privacy risk).

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant E as domain event
  participant H as subscriber
  participant R as recipients
  participant P as push.invalidate
  participant K as cache + Redis set
  participant T as flush task (1 s)
  participant W as dashboard:{uid}
  E->>H: payment.succeeded
  H->>R: users_for(payload)
  R-->>H: founder, investor
  H->>P: sections
  P->>K: delete cache, add sections
  P->>T: schedule (once per second)
  T->>K: pop sections
  T->>W: dashboard.invalidate {sections}
```

## 6. Implementation Steps
1. Add `sections.py` (copy the map from the architecture file) and `recipients.py`.
2. Add `push.py` with the cache clearing, the Redis set, the flush task and its edge handling.
3. Add the subscribers in `events.py` and import them in `DashboardsConfig.ready()`.
4. Add the latency command.
5. Run `make lint`, `make test`; do the manual checks.
6. Update `architecture/dash-module.md` (message format, final event table), `progress.md` and Section 9.

## 7. Done when
- [ ] `make lint` is clean, migrations apply (none expected) and `make test` passes (no new tests are required for this feature).
- [ ] Manual check with the `rt.publish` spy: emit `contract.state_changed` for a demo contract and `drain()`: the founder and the investor each get exactly one `dashboard.invalidate` within ~1 s whose sections are the `contract.state_changed` row of the table (`metrics, startups, contracts, milestones, investments, activity`); a third user gets nothing.
- [ ] Manual check: three events for the same contract within one second (`payment.succeeded`, `phase.paid`, `contract.state_changed`) give one message per user with the union of sections.
- [ ] Manual check: call `GET /dashboards/founder` (cached), change the underlying data in a shell (post a ledger entry), emit `phase.paid`: an immediate `GET /dashboards/founder` already shows the new numbers (the cache was cleared), and the push follows.
- [ ] Manual check: `progress.updated` for a startup reaches the owner and a related investor (contract in `ACTIVE`), not an investor whose deal is `abandoned`; `distribution.completed` reaches the founder and each investor with an allocation; an event payload without any known id logs `dashboards.push_unresolved` and pushes nothing.
- [ ] Manual check: stopping Redis while emitting an event does not fail the emitting transaction (error logged only).
- [ ] `python manage.py measure_dashboard_push_latency --events 50` prints p95 ≤ 3 s on the dev stack (paste the output in the report).
- [ ] The table in `sections.py` matches the architecture file row by row (diff them in the report).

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
