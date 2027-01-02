# MOB-F05: Mobile deal room

Module: MOB (Mobile App (Flutter))   Order: 5 of 7   Size: M
Depends on: MOB-F04, NEGO-F13   Unlocks: MOB-F06

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/mob-module.md` (MOB-A16, A17) and the Implementation Reports of MOB-F04 and NEGO (messages, terms, agent, summary, realtime). Reuse them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All MOB tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Bring the negotiation room to the phone: complete history, live messages without gaps, the user's private agent, shared terms and the final summary (FR13.1.3, UIFR10.2, module rule 5).

## 2. Context From Earlier Work
Exists as built:
- `deals`, `deals/{id}`, `deals/{id}/messages?after_seq=|before_seq=&limit=` (use one, not both; messages have a gap-free `seq`), `deals/{id}/read`.
- `deals/{id}/terms`, `terms/allowed`, `terms/{key}`, `terms/{key}/agree`, `termsheet`; `deals/{id}/agent`, `agent/outputs`; `deals/{id}/finalize`, `summary` and its confirm route; `offers` and `offers/{id}/respond`.
- Channels `room:{deal_id}` (`message.created`, `message.hidden`, `message.restored`, `term.updated`, `term.removed`, `offer.updated`, `deal.updated`, `typing`, `read`) and `room:{deal_id}:party:{role}` (`agent.output`, `agent.failed`, `positions.updated`).

Read NEGO's schema for exact bodies. If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional
1. `/deals`: list with startup, other party, status, last message, unread count.
2. `/deals/:id` with three tabs: Chat, Terms, Agent.
3. Chat: newest at the bottom, older pages with `before_seq`, day separators, read state, typing, hidden messages as "Message removed".
4. Sending: a message appears at once as "sending"; on the answer it takes the server's `seq`. A failed one offers "Try again" with the same idempotency key or client id that NEGO supports.
5. Gap filling: keep the highest continuous `seq`. After a reconnect, or when a message arrives with a jump, load `after_seq` until complete, then show in order.
6. Agent tab: private outputs of the user's own agent, "Ask", "Use" and "Dismiss", labelled with `AiLabel`. "Use" copies the text into the message field and changes to Chat.
7. Terms tab: all terms with both parties' agreement, propose a change, agree. Offers: show, accept, decline.
8. Finalise and summary: show the summary, confirm it, show who has confirmed.

### Business and validation rules
- "Use" **never sends**. The user must press Send.
- The agent tab subscribes only to the user's own party channel. The app never requests the other party's (the server refuses it with 4403).
- A message is never shown twice, whether it comes by REST or WebSocket: `seq` is the key.
- When a term changes, an open agree dialog closes and says so.
- Closed deals are read-only. Offline: history on screen stays readable, sending is disabled.
- Private outputs and messages are not written to disk.

### Non-functional
- 2,000 messages scroll smoothly. A reconnect closes gaps within 3 seconds.

### Out of scope
- Editing private positions (web), attachments beyond what NEGO offers, calls.

## 4. Design
- **`seq` is the only ordering.** Local times are for display. This is also how the web client works, so both show the same history.

## 5. Architecture Diagrams
```mermaid
stateDiagram-v2
  [*] --> connecting
  connecting --> live: subscribed
  live --> filling: seq jumps or reconnect
  filling --> live: after_seq loaded, no gap
  live --> waiting: connection lost
  waiting --> connecting: 1 s to 30 s
  connecting --> refresh: 4401
  refresh --> connecting
```

## 6. Implementation Steps
1. Write the message store with `seq` logic as pure Dart, then the room controller.
2. Write the list, chat, terms, offers and agent tabs.
3. Write finalise and summary.
4. Run the checks and update the documents.

## 7. Done when
- [ ] `make lint` and `make test-mobile` are clean; no backend file changed unless Section 3 says so.
- [ ] Two emulators, or one and the web: messages arrive live in both directions.
- [ ] Flight mode for a minute while the other side sends 10 messages → afterwards all 10 appear once and in order.
- [ ] "Use" fills the field and nothing is sent.
- [ ] A term agreed on both sides shows as agreed on both.
- [ ] The other party's agent output never appears (check with a marker text).

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/mob-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] `progress.md` updated
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report

**Files:** `lib/features/deals/`.

**As built:** chat ordered by `seq`, gap filling after a reconnect, unsent messages that can be sent again without doubling, terms with confirmation, the advisor.

**Deviation:** phases, milestones and counter-offers are shown, and edited on the web. They are tables that need a wide screen.

**Checks:** see Section 12 of `tests/README.md`. Tests of this feature: T42–T53, written together with it.
