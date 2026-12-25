# NEGO-F05: Term confirmation

Module: NEGO (Assisted Chat Mode / Negotiation)   Order: 5 of 13   Size: S
Depends on: NEGO-F04   Unlocks: NEGO-F09, NEGO-F11

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/nego-module.md` (assumptions NEGO-A1 …, rules, planned design) and the Implementation Reports of NEGO-F04 (Term model, hooks, error codes). Reuse what they built; do not duplicate it. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All NEGO tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Let each party agree to a specific term version; a term is `confirmed` only when both agree on the same, current version, and any later change returns it to `under_discussion` (spec M5 item 7, UIFR7.2, module rule 6).

## 2. Context From Earlier Work
- NEGO-F04: `Term` (`founder_agreed_version`, `investor_agreed_version`, `discussion_count`, `discussion_started_at`), `terms.register_change_hook`, `rt.publish(... "term.updated")`, `deal_locked`, `version_conflict`, term serializer.
- NEGO-F01: `deals.for_participant`, `deals.party_of`.
- If any of these is missing or named differently, adapt the call site and say so in your report; if something is missing entirely, stop and report.

## 3. Requirements
### Functional
1. **`POST /api/v1/deals/{id}/terms/{key}/agree`** `{version}` — participant only (404 otherwise), deal status `open` or `summary_pending` (else `409 deal_locked`). `version` is a required integer ≥ 1 (`400 validation_error`).
   - Unknown key → `404 not_found`.
   - `version != term.version` → `409 version_conflict` with `details {current_version}` (module rule: stale version).
   - Otherwise set the caller's `<party>_agreed_version = version` (lock the Term row with `select_for_update`). Re-agreeing to the same version is a no-op `200`.
   - When `founder_agreed_version == investor_agreed_version == version`: state → `confirmed`, `discussion_count = 0`, `discussion_started_at = null`, run hooks with `kind="confirmed"`; else run hooks with `kind="agreed"` and keep the state (`pending` or `under_discussion`).
   - Response: the term shape from F04 (`founder_agreed`, `investor_agreed`, `state`).
2. **Broadcast**: `rt.publish(room:{id}, "term.updated", {"term": ...})` after commit. The payload shows whether each party agreed, which is shared information (agreement is not private).
3. **Audit**: `audit.record("deal.term_agreed", data={"deal_id", "key", "version", "party"})`.
4. **No unagree endpoint.** To change a confirmed term a party proposes a new value in F04, which resets agreement. (Recorded as a follow-up in the report if a withdrawal feature is wanted.)
5. Confirmation interplay with F04: a value change always sets both agreed versions to null (F04), so an old `agree` can never confirm a newer value (the client must send the new `version`).

### Business and validation rules
- A term is confirmed only when both parties agreed to the *same version that is current* (spec M5 item 7).
- Agreeing does not change the value or the version.
- `confirmed` terms can still be changed through F04; that sets `under_discussion` again with version + 1.
- The orchestrator never calls this endpoint and never sets agreement (F09).

### Non-functional
- p95 < 80 ms. Two simultaneous agrees from both parties must end `confirmed` exactly once (row lock).

### Out of scope
- Withdrawing an agreement; summary-level confirmation (F12).

## 4. Design
- **Row lock on the Term** makes the two-party race deterministic. Rejected: optimistic retries.
- **Counters reset on confirmation** so a confirmed term can never count as a deadlock (F10).

## 5. Architecture Diagrams

```mermaid
stateDiagram-v2
  [*] --> pending: propose (F04)
  pending --> under_discussion: value changed
  under_discussion --> under_discussion: value changed (version+1)
  pending --> confirmed: both agree current version
  under_discussion --> confirmed: both agree current version
  confirmed --> under_discussion: value changed (version+1)
```

## 6. Implementation Steps
1. Service `terms.agree(deal, user, key, version)` with the lock and hook calls.
2. View, serializer for the request, URL, OpenAPI examples (`version_conflict`, `deal_locked`).
3. Run `make lint`, `make test`, manual checks; update architecture, progress and Section 9.

## 7. Done when
- [ ] `make lint` clean; `make test` passes (no new tests required).
- [ ] Manual check: investor agrees to `equity_pct` v1 → `investor_agreed true`, state unchanged; founder agrees to v1 → state `confirmed`, `founder_agreed` and `investor_agreed` true; a `term.updated` WS event is received each time.
- [ ] Manual check: agree with a stale `version` → 409 `version_conflict` with `current_version`; agree twice with the right version → 200 both times; an unknown key → 404; a third user → 404; `version: "x"` → 400.
- [ ] Manual check: after confirmation, the founder changes the value through F04 → state `under_discussion`, version 2, both agreed flags false; agreeing to version 1 now returns 409.
- [ ] Manual check: both parties agree at the same moment (two parallel curls) → one confirmation, no 500.
- [ ] A deal in `agreed` status returns 409 `deal_locked` for agree.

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
