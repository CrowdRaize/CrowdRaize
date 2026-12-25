# NEGO-F09: Impartial orchestrator: term extraction

Module: NEGO (Assisted Chat Mode / Negotiation)   Order: 9 of 13   Size: M
Depends on: NEGO-F05, NEGO-F03   Unlocks: NEGO-F10, NEGO-F12

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/nego-module.md` (assumptions NEGO-A1 …, rules, planned design) and the Implementation Reports of NEGO-F02, NEGO-F04, NEGO-F05, PLAT-F14 (task registry, `ai.structured`, FakeLLM), PLAT-F07 (events, Celery). Reuse what they built; do not duplicate it. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All NEGO tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
The impartial orchestrator (§1.10, UIFR7.2): after shared messages, it reads recent chat, proposes candidate terms into the shared terms panel as `pending` (or updates its own earlier proposals), counts how often each term is discussed, and posts a short system note. It reads only shared data and never sets agreement.

## 2. Context From Earlier Work
- NEGO-F02: `DealMessage`, `deals.post_system_message(..., kind="orchestrator")`, `deal.message` event, `Deal.extracted_up_to_seq`. NEGO-F04: `Term`, `validate_value`, `terms.allowed_keys`, change hooks, `rt` publishing. NEGO-F05: confirmation resets counters.
- PLAT-F14: `ai.structured(task, prompt_id, prompt_version, schema_id, *, user, input, data_blocks)` (`user=None` skips the per-user quota), registry file `packages/schemas/ai/tasks.v1.json`, FakeLLM. PLAT-F07: Celery and events.
- If any of these is missing or named differently, adapt the call site and say so in your report; if something is missing entirely, stop and report.

## 3. Requirements
### Functional (§1.10, UIFR7.2, module rules 6, 7)
1. **Trigger**: handler for event `deal.message` where `sender_kind` is founder or investor. If Redis `SET deals:extract:{deal} 1 NX EX 5` succeeds, schedule Celery `deals.extract_terms(deal_id)` with `countdown=5` (debounce 5 s: later messages inside the window are picked up by the already-scheduled task). A deal not in status `open` is skipped without moving the pointer (NEGO-A8).
2. **Task `deals.extract_terms(deal_id)`**:
   1. Take a per-deal Redis lock (`deals:extractlock:{deal}` EX 120); exit if held.
   2. Read `deal.extracted_up_to_seq`; load up to 20 founder/investor messages with `seq` above it (hidden ones excluded, bodies cut at 1,000 chars) plus the 5 messages before them as context.
   3. Build `data_blocks`: `deal_messages` (the messages), `current_terms` (key, value, state), `allowed_keys` and their value formats generated from `TERM_SPECS` (so the prompt always matches the validators). **No other source: not positions, not agent outputs, not summaries** (module rule 4; the module imports nothing from `positions` or `agent`).
   4. `ai.structured(task="orchestrator_extract", prompt_id="orchestrator_extract", prompt_version="v1", schema_id="ai/term_candidates.v1", user=None, ...)`. Registry entry: `"orchestrator_extract": {"tier": "classify", "budget_class": "standard", "advisory_scope": null, "max_output_tokens": 1200, "streaming": false}` (Haiku by tier). Schema `term_candidates.v1`: `{candidates: [{term_key (enum of the 21 keys), value (any JSON), confidence (0–1), source_seq (int)}], mentions: [{seq (int), term_keys: [enum…]}]}`. Prompt file `apps/ai/prompts/orchestrator_extract/v1.md`: neutral assistant, extract only values explicitly stated by a party in the messages, never infer a limit or a preference, never invent numbers, money in minor units, percentages as numbers.
   5. Apply candidates (service `terms.upsert_from_orchestrator`, same validation and broadcast as F04, `proposed_by="orchestrator"`):
      - drop when `confidence < NEGO_EXTRACT_MIN_CONFIDENCE` (0.7), the key is not allowed (`template_only` filter), or `validate_value` fails (log `deals.extract_dropped` with key and reason only);
      - term missing → create `pending`, version 1;
      - term exists, `proposed_by == orchestrator`, both agreed versions null, state not confirmed, value differs → change it (version + 1, `under_discussion`);
      - anything else (human-proposed term, confirmed term, any agreement set) → leave untouched.
   6. Apply `mentions`: for each mention in a human message of the batch, `discussion_count += 1` for every listed key that exists as a term; a `pending` term reaching `discussion_count ≥ 2` becomes `under_discussion` and gets `discussion_started_at = now()` if null; confirmed terms are not counted. Counting happens in one DB transaction with the term updates.
   6b. After commit emit event `deal.terms_discussed {deal_id, term_keys}` with every key that received a mention (NEGO-F10 subscribes).
   7. If at least one term was created or changed, post **one** orchestrator message: "CrowdRaise noted these terms from your conversation: <labels, comma separated>. Check the values in the terms panel, then agree or change them." (`meta {"kind": "terms_extracted", "term_keys": [...]}`; labels only, no values).
   8. Move `extracted_up_to_seq` to the highest processed `seq` (only on success).
3. **Failures**: `ai_unavailable`/`ai_invalid_output`/budget pause → pointer not moved, Celery retries at 30 s, 120 s, 600 s, then stops (the next human message triggers again). Each failure logs `deals.extract_failed` `{deal_id, code}`.
4. **Orchestrator guarantees**: never sets `founder_agreed_version` or `investor_agreed_version`; never changes a term a human proposed; never acts while the deal is not `open`; its messages and notes never trigger extraction or the agent (the handlers ignore `sender_kind` orchestrator/system).
5. Orchestrator messages count as normal shared messages for `seq` but do not send `deal.message` notifications (F02).

### Business and validation rules
- Terms created by the orchestrator are `pending` proposals to be agreed by both parties like any other.
- The input contains only shared messages and shared terms (module rule 4, spec M5 item 5).
- Counters feed deadlock detection (F10); a confirmed term's counters are zero (F05).
- LLM output is untrusted: values pass `validate_value`; invalid ones are dropped, never repaired.

### Non-functional
- One extraction per deal at a time; a batch of 20 messages completes in < 10 s with the real model.
- AI budget: class `standard` (reducible only after `degrade_2` rules of PLAT-F21 as configured).

### Out of scope
- Deadlock handling (F10); summary extraction (F12).

## 4. Design
- **Pointer plus debounce** (instead of a per-message call) cuts model calls by ~5× in a chatty room and keeps ordering simple.
- **`user=None`** because the orchestrator acts for the platform, not a person; costs still go through the AI budget meter.
- **Never update human proposals**: silently changing what a person typed would break trust and the "two parties agree on the same version" model.
- **Labels only in the note** keeps the message free of numbers the formatter has not validated.

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant M as Human message
  participant H as deal.message handler
  participant T as extract_terms task
  participant L as ai.structured (Haiku)
  participant P as Terms panel
  M->>H: event
  H->>T: debounce 5 s
  T->>T: load unseen shared messages + terms
  T->>L: orchestrator_extract
  L-->>T: candidates + mentions
  T->>P: create pending / update own proposals
  T->>P: count mentions, start discussion
  T->>M: orchestrator note (labels only)
```

## 6. Implementation Steps
1. Registry entry, schema, prompt file; `extract.py` (builder, apply, counters).
2. Event handler, Celery task with retries, locks, pointer.
3. `terms.upsert_from_orchestrator` (reusing F04 validators and broadcast).
4. Run `make lint`, `make test`, manual checks (fake LLM); update architecture, progress and Section 9.

## 7. Done when
- [ ] `make lint`, `make test` and `make test-ai` pass (no new tests required).
- [ ] Manual check (FakeLLM scripted for `orchestrator_extract`): a message "I can offer 12.5% for 500k" produces a `pending` `equity_pct` and `investment_amount` with `proposed_by "orchestrator"`, one orchestrator note listing the two labels, a `term.updated` event each, and `Deal.extracted_up_to_seq` advanced.
- [ ] Manual check: a candidate with confidence 0.5, a key outside the template set, or an invalid value (`equity_pct` 150) is dropped (log line, no term).
- [ ] Manual check: an existing human-proposed term is never changed; an orchestrator-proposed unagreed term is updated when a newer value is extracted; once either party agrees it is left alone; a confirmed term is untouched.
- [ ] Manual check: three messages mentioning `equity_pct` raise its `discussion_count` by 3 and the state becomes `under_discussion` at the second mention with `discussion_started_at` set; confirming the term resets the counters.
- [ ] Manual check: the recorded FakeLLM prompt contains the shared messages and terms and nothing else (set a canary position and agent output beforehand and search the prompt); the deal in `summary_pending` skips extraction; orchestrator and system messages trigger no extraction or agent run.
- [ ] Failure check: script `ai_unavailable` → pointer unchanged, `deals.extract_failed` logged, a retry is scheduled.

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
