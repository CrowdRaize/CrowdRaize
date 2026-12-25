# NEGO-F02: Deal messages and history

Module: NEGO (Assisted Chat Mode / Negotiation)   Order: 2 of 13   Size: M
Depends on: NEGO-F01, PLAT-F05   Unlocks: NEGO-F03, NEGO-F04, ADMN-F04

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/nego-module.md` (assumptions NEGO-A1 …, rules, planned design) and the Implementation Reports of NEGO-F01, PLAT-F15 (rt.publish, authorizer registry), PLAT-F16 (notify), PLAT-F06 (audit), PLAT-F10 (throttles), PLAT-F05 (idempotency; see NEGO-A3). Reuse what they built; do not duplicate it. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All NEGO tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Persist the shared chat: ordered, immutable messages with a gap-free per-deal `seq`, a REST send and history API, publication to the shared room channel, the `room:` channel authorizer (so the WebSocket gateway lets participants in), offline notifications, and the moderation hooks ADMN uses (hide, restore, report lookup). Spec M5 item 2, FR5.1.1, module rules 3, 4, 13.

## 2. Context From Earlier Work
- NEGO-F01: `Deal` (with `last_message_seq`, `founder_last_read_seq`, `investor_last_read_seq`), `deals.for_participant`, `deals.party_of`, `deals.transition`, event `deal.abandoned`, list serializer with placeholder `last_message` and `unread_count`.
- PLAT-F15: `rt.publish(channel, type, data)` (after commit), `rt.register_authorizer("room", fn)` with `fn(user_id, channel) -> bool`. Channels: shared `room:{deal_id}`, private `room:{deal_id}:party:{founder|investor}`.
- PLAT-F16: `notify(...)`, catalogue entry `deal.message` (in_app, push). PLAT-F06 `audit.record`. PLAT-F10 throttle helpers; Redis access helper from PLAT.
- If any of these is missing or named differently, adapt the call site and say so in your report; if something is missing entirely, stop and report.

## 3. Requirements
### Functional
1. **Model `DealMessage(BaseModel)`**: `deal` FK, `sender` FK `User` null (null for orchestrator and system), `sender_kind` ∈ founder|investor|orchestrator|system, `body` text (1–4,000 chars), `seq` int, `client_id` UUID null, `meta` jsonb default `{}` (orchestrator and system messages carry `{"kind": ..., "term_key"?: ..., "result"?: ...}`), `moderation_hidden_at` datetime null, `moderation_reason` text null. Constraints: unique `(deal, seq)`; unique `(deal, sender, client_id)` where `client_id` is not null; check body length ≥ 1. Rows are never updated except the two moderation fields and are never deleted; override `save()`/`delete()` on the model to raise for any other change (a unit-level guard, not a DB trigger).
2. **Sequence assignment** `deals.messages.append(deal_id, *, sender, sender_kind, body, client_id=None, meta=None)`: inside one transaction `select_for_update` the Deal row, increment `last_message_seq`, insert with that `seq`. Gap-free and race-safe (module rule 3).
3. **`POST /api/v1/deals/{id}/messages`** `{body, client_id}` — participant only (else 404). `client_id` is a required UUID (`400 validation_error` on `client_id`); `body` is trimmed and 1–4,000 chars. Not allowed when the deal is `abandoned` (`409 deal_read_only`). Flood limit 20 messages per 10 s per user (Redis sliding counter, shared with the WS path built in F03; `429 rate_limited` with `Retry-After`). Dedupe: if `(deal, sender, client_id)` already exists return that message with `200` (same body shape), else `201`.
   Response (exact): `{id, deal_id, seq, sender_kind, sender_id, body, client_id, meta, hidden, created_at}` where hidden messages are returned as `{… "hidden": true, "body": null, "hidden_reason": "removed by CrowdRaise"}` (module rule 13).
4. **Publish**: after commit `rt.publish(f"room:{deal.id}", "message.new", {"message": <response shape>})`.
5. **History `GET /api/v1/deals/{id}/messages?after_seq=&before_seq=&limit=`** (NEGO-A2): both params integers ≥ 0, mutually exclusive (`400 validation_error`); `limit` 1–200, default 200. No param → the latest `limit` messages; `after_seq=N` → the next `limit` messages with `seq > N`; `before_seq=N` → the `limit` messages with `seq < N`. Always ascending by `seq`. Response `{"results": [...], "latest_seq": <deal.last_message_seq>, "has_more_before": bool}`. Participants only.
6. **Authorizer** `rt.register_authorizer("room", authorize_room)`: parse `room:{uuid}` or `room:{uuid}:party:{founder|investor}`; unknown format → False. Shared channel: user is a participant. Party channel: user is exactly that party. Abandoned deals stay readable (True). Never raise; False on any parsing or lookup problem.
7. **List and detail fields**: fill `last_message` `{seq, sender_kind, preview, created_at}` (`preview` = first 120 chars of the body, `null` when hidden; `null` when there is none) and `unread_count` = messages with `seq > my_last_read_seq` and `sender_id != me` (orchestrator and system messages count; hidden ones too). Compute both without N+1 queries (annotate or one grouped query for the page).
8. **Offline notification**: after a human message commits, if the recipient has no presence key `rt:presence:room:{deal_id}:{recipient_id}` (NEGO-A10; the gateway writes it in F03, until then every recipient counts as offline) call `notify(recipient, "deal.message", {"deal_id", "seq", "startup_name"}, dedupe_key=f"deal.message:{deal.id}:{recipient.id}:{window}")` where `window` = integer division of now by 600 s (one notification per recipient per deal per 10 minutes). Never put the body in the notification payload.
9. **Audit and events**: `audit.record("deal.message_sent", data={"deal_id", "seq", "sender_kind"})` (no body). `events.emit("deal.message", {"deal_id", "seq", "sender_kind"})` for later subscribers.
10. **Moderation hooks** (module rule 13, NEGO-A14), exported from `crowdraise.deals`:
    - `deals.hide_message(message, actor, reason)` sets `moderation_hidden_at` and `moderation_reason`, audits `deal.message_hidden` with `{deal_id, seq, reason_code}` (reason text ≤ 50 chars code, not free text), publishes `message.hidden {seq}` on the shared channel. Idempotent.
    - `deals.restore_message(message, actor, reason)` clears the fields, audits `deal.message_restored`, publishes `message.restored {message}`.
    - `deals.message_for_report(user, message_id) -> DealMessage`: the user must be a participant of the message's deal, and the message must be a shared one; else `404 not_found`. Private data is never reachable through it.
11. **System messages**: `deals.post_system_message(deal, body, meta, *, kind="system"|"orchestrator")` appends a message with `sender=None`. Add an event handler for `deal.abandoned` that posts "This deal was abandoned by the <founder|investor>." (`meta {"kind": "deal_abandoned"}`).

### Business and validation rules
- Messages cannot be edited or deleted by any user or admin (spec M5 item 2).
- Orchestrator and system messages do not trigger offline notifications and are not rate limited.
- Message bodies are never logged (instruction §5.6) and never written to the audit log.
- A participant whose account is no longer `active` gets the standard `403 account_not_active` from `IsActiveUser`.

### Non-functional
- Append p95 < 80 ms; history page of 200 in one indexed query on `(deal, seq)`.
- 50 concurrent sends to one deal produce seq 1…50 with no gap or duplicate.

### Out of scope
- WebSocket send, typing, read receipts, gap-fill sync (F03). Reporting endpoint (ADMN-F04).

## 4. Design
- **`seq` under the Deal row lock** is simple and correct at this scale (two people per room). Rejected: a Postgres sequence per deal (gaps on rollback) and Redis INCR (loses ordering guarantees on failure).
- **Unique `(deal, sender, client_id)`** makes retries from REST and WebSocket idempotent without the Idempotency-Key machinery (NEGO-A3).
- **Presence by Redis key** avoids a gateway-to-Core call for every message.
- **Model-level immutability guard** plus the absence of any edit endpoint; no DB trigger because moderation fields do change.

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant C as Client
  participant V as POST /deals/id/messages
  participant D as Deal row (lock)
  participant M as DealMessage
  participant R as rt.publish
  participant N as notify
  C->>V: {body, client_id}
  V->>D: lock, seq += 1
  V->>M: insert (deal, seq)
  V->>R: message.new on room:id (after commit)
  V->>N: deal.message if recipient offline
  V-->>C: 201 message
```

## 6. Implementation Steps
1. `DealMessage` model, migration, immutability guard, `messages.append`.
2. Send and history services, serializers (hidden rendering), views, OpenAPI examples.
3. Rate limiter helper `deals.ratelimit.allow_message(user_id)` (reused by F03) and presence reader.
4. `room:` authorizer; list/detail fields; offline notification; audit and event.
5. Moderation helpers and system-message handler.
6. Run `make lint`, `make test`, manual checks; update architecture, progress and Section 9.

## 7. Done when
- [ ] Migration applies; `make lint` clean; `make test` passes (no new tests required).
- [ ] Manual check: founder and investor each `POST /deals/{id}/messages` with a fresh `client_id`; seqs are 1, 2, 3 …; repeating the same `client_id` returns 200 with the same message and no new row.
- [ ] Manual check: history with no params, `after_seq=1`, `before_seq=3`, `limit=2`; `after_seq` together with `before_seq` → 400; a third user → 404.
- [ ] Manual check: send 21 messages in 10 s → the 21st returns 429 `rate_limited`; a 4,001-char body → 400 on `body`; a message to an abandoned deal → 409 `deal_read_only`.
- [ ] Manual check: connect with `websocat`/a small script to `WS /ws/room:{deal_id}` with both participants (accepted), with a third user (closed 4403), and to `room:{id}:party:founder` with the investor token (closed 4403); a message sent over REST arrives as `message.new`.
- [ ] Manual check: `GET /deals` shows `last_message` and `unread_count` for each side; the offline recipient's `GET /notifications` shows one `deal.message` and a second message within 10 minutes adds none.
- [ ] In `manage.py shell`: `deals.hide_message(msg, admin, "harassment")` makes both parties see `hidden: true` with a null body; `restore_message` undoes it; an attempt to `msg.delete()` or change `body` raises.
- [ ] 50 parallel sends (a short script with threads) give seq 1…50 without gaps.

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
