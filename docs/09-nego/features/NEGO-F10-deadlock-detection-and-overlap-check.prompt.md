# NEGO-F10: Deadlock detection and overlap check

Module: NEGO (Assisted Chat Mode / Negotiation)   Order: 10 of 13   Size: M
Depends on: NEGO-F09, NEGO-F06   Unlocks: NEGO-F15

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/nego-module.md` (assumptions NEGO-A1 …, rules, planned design) and the Implementation Reports of NEGO-F04 (hooks), NEGO-F05, NEGO-F06 (positions access point), NEGO-F07 (`benchmarks.cached`), NEGO-F08 (AgentOutput, party channel), NEGO-F09 (counters, `deal.terms_discussed` event), PLAT-F07 (Celery beat). Reuse what they built; do not duplicate it. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All NEGO tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Detect when a term is stuck and, when both parties have set private positions for it, tell both only whether the positions overlap or not, without revealing or proposing any number (spec M5 item 5 `[US]`, §1.10, module rules 7 and 15, A-29). Replaces the old midpoint compromise, which would have revealed the other party's limit.

## 2. Context From Earlier Work
- NEGO-F04: `Term` (`state`, `discussion_count`, `discussion_started_at`), `terms.register_change_hook` kinds `value_changed|confirmed|removed`. NEGO-F06: `positions.both_for_term(deal, term_key)`, `positions.on_change` hook list, `PrivatePosition`. NEGO-F07: `benchmarks.cached`. NEGO-F08: `AgentOutput` (kind `deadlock_note`, `run` is nullable), party-channel publishing. NEGO-F09: increments counters and emits `deal.terms_discussed {deal_id, term_keys}`.
- NEGO-F02: `deals.post_system_message(..., kind="orchestrator")`. PLAT-F07: Celery beat (one scheduler) in `config/celery.py`. Settings: `NEGO_DEADLOCK_EXCHANGES` (6), `NEGO_DEADLOCK_HOURS` (48) as environment-backed values with those defaults.
- If any of these is missing or named differently, adapt the call site and say so in your report; if something is missing entirely, stop and report.

## 3. Requirements
### Functional
1. **Model `DealDeadlockEpisode(BaseModel)`**: `deal` FK, `term_key`, `number` int (1, 2, … per deal and term), `opened_at`, `closed_at` null, `closed_reason` ∈ confirmed|value_changed|removed null, `nudged_at` null, `checked_at` null, `result` ∈ overlap|no_overlap null. Unique `(deal, term_key, number)`; partial unique on `(deal, term_key)` where `closed_at is null` (one open episode per term). Not exposed by any endpoint.
2. **Deadlock condition** (module rule 7, NEGO-A6): a term in an `open` deal with `state == under_discussion` and (`discussion_count ≥ NEGO_DEADLOCK_EXCHANGES` or `now − discussion_started_at ≥ NEGO_DEADLOCK_HOURS` hours) and no open episode. Opening an episode sets `number = previous + 1`.
3. **When evaluation runs**:
   - event `deal.terms_discussed` (F09) → task `deals.evaluate_deadlocks(deal_id, term_keys)`;
   - beat task `deals.scan_deadlocks` every 15 minutes over under-discussion terms of open deals (the time rule);
   - `positions.on_change` hook → if the term has an open, un-checked episode, run the overlap check (below).
4. **Closing and resetting** (change hook, inside the transaction): on `value_changed`, `confirmed` or `removed` for a term with an open episode set `closed_at` and `closed_reason`; on `value_changed` also reset `discussion_count = 0` and `discussion_started_at = now()` (movement restarts the clocks). A confirmed term never opens an episode.
5. **What an episode does (once each, NEGO-A7)**:
   - **Overlap check**, only when both parties have a position for the term and `checked_at` is null: `deadlock.compute_overlap(position_a, position_b) -> "overlap" | "no_overlap"` is a pure function that is the only code that sees both limits. A `min` position accepts values ≥ limit, a `max` position accepts values ≤ limit; the check is the intersection of the two accepted ranges, with equal limits counting as overlap (two `min` or two `max` always overlap). Store `result`, `checked_at`. Post one shared orchestrator message with `meta {"kind": "overlap_check", "term_key", "result"}`:
     - overlap: "Your positions overlap on <term label>. Keep negotiating."
     - no overlap: "No overlap on <term label>."
     If `benchmarks.cached(stage, industry, term_key)` has a non-`none` benchmark, append one sentence "Market reference (information only): <summary> (source: <knowledge base|web>)." Never call the network here.
     Publish `orchestrator.proposal {term_key, result, message_id}` on the shared channel (the name is kept for the FE contract; it carries no value). Create one private `deadlock_note` `AgentOutput` per party (`run` null, `ai_generated false`, content `{term_key, episode, result, text}` with text "Your private position and the other party's overlap on <label>; neither limit was shown." / "…do not overlap on <label>; neither limit was shown.") and publish each on that party's own channel as `agent.output`.
   - **Nudge**, when the episode opens and the check cannot run yet (at least one party has no position), once, `nudged_at`: shared orchestrator message "<term label> has been under discussion for a while. If each of you sets a private position for it, CrowdRaise can tell you whether your positions overlap, without showing either limit." (`meta {"kind": "deadlock_nudge", "term_key"}`). The text and timing are identical whether zero or one party has set a position (so it reveals nothing). Create a `deadlock_note` for each party with the same idea ("Set a private position for <label> to check for overlap").
   - A later position change in the same episode runs the check if it has not run (once); it never reruns after `checked_at` is set. A new check needs a new episode (value change, then again 6 exchanges or 48 h).
6. **Never**: reveal, derive, round, rank or bucket any limit; propose a value from limits; put any position number into a shared message, shared API response, shared WS event, notification, audit entry, log line or AI prompt. The two `deadlock_note` rows contain no number at all. The orchestrator messages are never auto-accepted into the terms panel (no value is proposed).
7. Audit: `deal.deadlock_opened {deal_id, term_key, number}` and `deal.overlap_checked {deal_id, term_key, number}` — result is not audited (it would leak one bit to admins; SEC-9).

### Business and validation rules
- One overlap result per term per deadlock episode (module acceptance). Episode counting uses only human shared messages (A6).
- The overlap check runs only in `open` deals; deals in other statuses are skipped and keep their episodes unchanged.
- Messages posted by the orchestrator use `sender_kind="orchestrator"`, are persisted like any shared message and trigger neither extraction nor the agent.
- LI-11: the messages inform; they never advise a party what to do beyond "keep negotiating".

### Non-functional
- `scan_deadlocks` handles 10,000 open under-discussion terms in < 5 s (indexed query on `state`, `discussion_started_at`).
- Evaluating a deadlock takes one transaction; compute_overlap performs no I/O.

### Out of scope
- Counting mentions (F09), the agent panel (F08/NEGO-F15), any compromise value.

## 4. Design
- **`compute_overlap` as the only function holding both limits** makes the leak surface one pure function that tests can fuzz.
- **One check per episode** limits probing: a party could otherwise bisect the other's limit by changing their own limit and rerunning the check.
- **Identical nudge text** avoids telling a party whether the other has already set a position.
- **Result not in audit**: the audit log is readable by admins, who must never see private negotiation data.

## 5. Architecture Diagrams

```mermaid
flowchart TD
  M[deal.terms_discussed or beat scan] --> D{under_discussion and count>=6 or 48h?}
  D -- no --> X[nothing]
  D -- yes --> E[open episode]
  E --> P{both positions?}
  P -- no --> N[nudge once: shared message + private notes]
  P -- yes --> C[compute_overlap pure]
  N -->|positions.on_change| P
  C --> R[one shared message: overlap or no overlap]
  C --> Q[private deadlock_note per party, no numbers]
  V[value changed / confirmed / removed] --> Z[close episode, reset clocks]
```

## 6. Implementation Steps
1. Model, migration, `deadlock.py` (`compute_overlap`, `open_episode`, `process_episode`).
2. Hooks (term change, positions change), event handler, Celery tasks, beat entry.
3. Messages, `orchestrator.proposal` publish, `deadlock_note` rows, party-channel publish, audit.
4. Run `make lint`, `make test`, manual checks; update architecture, progress and Section 9.

## 7. Done when
- [ ] Migration applies; `make lint` and `make test` pass (no new tests required); the beat entry appears in `celery -A config inspect scheduled` or in the beat schedule listing.
- [ ] Manual check: bring `equity_pct` to 6 mentions (script the F09 counters or call the service in a shell) → an episode opens and one shared "has been under discussion … set a private position" message appears; both parties get a private `deadlock_note`.
- [ ] Manual check: founder sets `equity_pct` max 15, investor sets `equity_pct` min 10 → one shared message "Your positions overlap on Equity offered. Keep negotiating."; with founder max 8 and investor min 10 → "No overlap on Equity offered."; neither message nor `orchestrator.proposal` payload nor either `GET /agent/outputs` contains 15, 8 or 10 (canary check: use 7,654,321 and 8,765,432 style values and search all shared responses and both parties' outputs).
- [ ] Manual check: changing a limit after the result in the same episode does not post a second result; changing the term value closes the episode and resets `discussion_count`; a new episode can open after six more mentions.
- [ ] Manual check: `compute_overlap` in a shell — equal limits overlap, two `min` positions overlap, two `max` positions overlap, min 10 vs max 9.99 gives no overlap.
- [ ] Manual check: a deal in `summary_pending` or `abandoned` opens no new episode; `scan_deadlocks` run by hand opens one for a term under discussion 49 hours (use a backdated `discussion_started_at`).
- [ ] The audit entries contain no result; `grep` shows no log line with a limit value.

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
