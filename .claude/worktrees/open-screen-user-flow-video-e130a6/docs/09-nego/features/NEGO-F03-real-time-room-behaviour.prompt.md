# NEGO-F03: Real-time room behaviour

Module: NEGO (Assisted Chat Mode / Negotiation)   Order: 3 of 13   Size: M
Depends on: NEGO-F02, AUTH-F08   Unlocks: NEGO-F08, NEGO-F09

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/nego-module.md` (assumptions NEGO-A1 …, rules, planned design) and the Implementation Reports of NEGO-F02, PLAT-F13 (service JWT, `/internal` pattern), PLAT-F15 (gateway app, client-handler registry, heartbeat), AUTH-F08 (gateway token validation). Reuse what they built; do not duplicate it. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All NEGO tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Make the room real time in both directions: the gateway forwards `message.send`, `typing` and `read` from a participant's socket to Core, Core answers and broadcasts, a reconnecting client is told to fill its gap (`sync.required`), the gateway records presence, and p95 delivery stays under one second (PER-1, spec M5 item 2). This is the only NEGO feature that edits `apps/realtime`.

## 2. Context From Earlier Work
- NEGO-F02: `deals.messages.append`, `deals.ratelimit.allow_message`, the `room:` authorizer, `rt.publish`, presence key format `rt:presence:room:{deal_id}:{user_id}`.
- PLAT-F15: gateway app in `apps/realtime`, `register_client_handler(type, fn)` registry (empty), heartbeat ping every 25 s / pong, Redis Pub/Sub fan-out of `rt:<channel>`, Core `POST /internal/rt/authorize`. Read its report for the exact handler signature and what a handler can use (user id, channel, a way to send to the same socket).
- PLAT-F13: Core `ServiceJWTAuthentication` (accepted issuers `realtime`, `ai`); gateway mints service JWTs `iss=realtime`, `aud=core`.
- AUTH-F08: the gateway already verifies real access tokens and closes with 4401 on expiry.
- If any of these is missing or named differently, adapt the call site and say so in your report; if something is missing entirely, stop and report.

## 3. Requirements
### Functional (FR5.1.1, PER-1, spec M5 item 2)
1. **Core internal endpoints** (service JWT, issuer `realtime`; any other caller → 401), under `/internal/deals/`:
   - `POST /internal/deals/{deal_id}/ws-event` body `{user_id, type, data}` with `type` ∈ `message.send`, `typing`, `read`:
     - `message.send` `{body, client_id}`: same service as REST send (validation, rate limit, dedupe, abandoned check). Success `200 {"ok": true, "ack": {"client_id", "id", "seq"}}`. Failure returns the standard error body with its status (400/404/409/429).
     - `typing` `{}`: allowed only for a participant of a non-abandoned deal. Core applies `SET NX EX 3` on `deals:typing:{deal}:{user}`; only when the key was set, `rt.publish(room:{id}, "typing", {"party": <founder|investor>})`. Never persisted. Returns `200 {"ok": true}` either way.
     - `read` `{seq}`: integer 0 ≤ seq ≤ `last_message_seq` (else `400 validation_error`); sets `<party>_last_read_seq = max(current, seq)`; if it changed, `rt.publish(room:{id}, "read", {"party", "seq"})`. Returns `200 {"ok": true, "last_read_seq"}`.
   - The user must be a participant and `active`; else `404 not_found` / `403 account_not_active`.
   - `GET /internal/deals/{deal_id}/sync?user_id=` → `200 {"latest_seq", "last_read_seq"}` for a participant (else 404). Used on connect.
2. **Gateway handlers** in `apps/realtime`:
   - Register client handlers for `message.send`, `typing`, `read` for `room:*` channels only (other channels ignore them as today). Each handler calls the matching Core endpoint with a service JWT (timeout 3 s). Only the shared channel `room:{id}` accepts them; on `room:{id}:party:{role}` they are ignored.
   - On a Core success for `message.send` send `{"type": "message.ack", "data": {"client_id", "id", "seq"}}` **to the sending socket only**; the broadcast `message.new` reaches everyone (sender included) through Redis as usual. On a Core error send `{"type": "error", "data": {"for": <type>, "client_id"?: ..., "code": <error.code>, "message": ...}}` to that socket only.
   - Gateway-side `typing` throttle: drop the event without calling Core if the same socket sent one less than 3 s ago.
   - Malformed JSON or unknown fields from the client → `error` event with `validation_error`, socket stays open. A client sending more than 60 frames per 10 s on one socket gets close code 4429.
3. **Connect hook**: add `register_connect_handler(prefix, fn)` to the gateway (small additive change in `apps/realtime`; the registry is empty by default). For `room:{id}` (shared channel) the handler calls `GET /internal/deals/{deal_id}/sync` and sends `{"type": "sync.required", "data": {"latest_seq", "last_read_seq"}}` to the new socket only. The client then loads missing messages with `GET /deals/{id}/messages?after_seq=<its last seq>`.
4. **Presence**: for room channels the gateway sets `rt:presence:{channel}:{user_id}` with TTL 60 s on connect and refreshes it on every pong; deletes it on close. No Core round trip.
5. **REST mirror for read receipts**: `POST /api/v1/deals/{id}/read {seq}` → `204`, same logic as the WS `read` (mobile and fallback clients). Participant only.
6. **Message shape on every path** is the F02 response shape, so the client can use one parser.

### Business and validation rules
- A socket is bound to one channel; the gateway never lets a client publish to a channel itself (only these three typed events reach Core).
- Typing events are not persisted and throttled to 1 per 3 s per user per deal; read receipts are stored as `last_read_seq` per participant and only move forward.
- Closing a deal's socket does not change its status. Abandoned deals still accept the `sync` call and reject `message.send` with `409 deal_read_only`.
- Event field names are exactly those in module.md §8: `message.new`, `typing`, `read`, `sync.required` (and the new `message.ack`, `error`).

### Non-functional
- p95 delivery from `message.send` on the sender socket to `message.new` on the other socket < 1 s over 100 messages on the local stack (PER-1). The latency check is written in the test README; make sure the path has no avoidable hop (Core uses one DB transaction and `rt.publish` after commit).
- The gateway stays free of Core database access (SEC rule: calls Core over HTTP only).

### Out of scope
- Message storage and REST history (F02). Reconnect logic in the browser (frontend engineer).

## 4. Design
- **Core owns every write**; the gateway is a typed forwarder. Rejected: letting the gateway write to Postgres or Redis streams directly (second writer, no validation reuse).
- **`message.ack` to the sender socket** gives the client the server `seq` for its optimistic message even before `message.new` arrives; reconcile on `client_id`.
- **`sync.required` on connect** is cheaper than replaying history over the socket: one tiny event, then a REST call the client already knows.
- **Presence keys** are written by the gateway because it is the only component that knows about open sockets.

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant A as Founder socket
  participant G as RT gateway
  participant C as Core /internal
  participant R as Redis pub/sub
  participant B as Investor socket
  A->>G: message.send {body, client_id}
  G->>C: ws-event (service JWT)
  C->>C: append (lock deal, seq)
  C-->>G: ack {client_id, id, seq}
  G-->>A: message.ack
  C->>R: message.new after commit
  R-->>G: fan-out
  G-->>A: message.new
  G-->>B: message.new
```

## 6. Implementation Steps
1. Core: internal views and URLs, shared service functions, `POST /deals/{id}/read`.
2. Gateway: client handlers, error mapping, throttle, frame-rate guard, connect-handler registry, presence writer.
3. Wire `sync.required` and the presence reader used by F02.
4. OpenAPI for the public read endpoint; document the WS messages in `architecture/nego-module.md` (types, fields, directions).
5. Run `make lint`, `make test`, `make test-rt`, manual checks; update architecture, progress and Section 9.

## 7. Done when
- [ ] `make lint`, `make test` and `make test-rt` pass (no new tests required).
- [ ] Manual check (two `websocat` sessions): founder sends `{"type":"message.send","body":"hi","client_id":"<uuid>"}` → founder gets `message.ack` and `message.new`, investor gets `message.new`; the same `client_id` again returns an ack with the same `seq` and no second broadcast.
- [ ] Manual check: `typing` twice within 3 s produces one `typing` event on the other socket; `read {seq}` produces one `read` event and `GET /deals/{id}` shows `my_last_read_seq`; a lower `seq` later changes nothing.
- [ ] Manual check: on connecting to `room:{id}` the socket first receives `sync.required` with `latest_seq`; after sending 3 REST messages while disconnected, `GET …/messages?after_seq=<old latest>` returns exactly those 3.
- [ ] Manual check: `redis-cli GET rt:presence:room:<deal>:<user>` exists while connected and is gone ~60 s after the socket closes; with the socket open a REST message to that user creates no `deal.message` notification.
- [ ] Manual check: an oversize body sent over WS yields an `error` event with `validation_error` and the socket stays open; `typing` on the party channel does nothing; `POST /internal/deals/{id}/ws-event` with a user JWT → 401.
- [ ] A small script sends 100 messages founder → investor over WS and prints the p95 latency (record the number in the report; it should be well under 1 s).

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/nego-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] `progress.md` updated
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report (left blank; the Implementer fills this in)
- Files created/modified (with one-line purpose each)
- Public interface as actually built (signatures/routes), including any deviations from Section 4 and why
- Commands run and real results (`make lint`, `make test` summary line, manual checks)
- Notes for the next engineer: how to call and extend this feature, pitfalls
- Known limitations and follow-ups
