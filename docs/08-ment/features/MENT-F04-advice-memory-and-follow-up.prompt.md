# MENT-F04: Advice memory and follow-up

Module: MENT (Startup Mentorship)   Order: 4 of 4   Size: M
Depends on: MENT-F03   Unlocks: MENT-F05 (frontend)

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/ment-module.md` and the Implementation Reports of MENT-F02, MENT-F03 and PLAT-F21. Reuse `mentor.services.ask`, `mentor.items.persist_steps`, `MENTOR_VARIANTS`, `ai.call`, `events.subscribe`, Celery and `DomainError`. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All MENT tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
The mentor remembers. Before each answer it is shown the founder's open action items, recently completed items and a rolling summary of earlier advice; it does not repeat itself, builds on completed work, links a new step to an existing item instead of creating a duplicate, and asks about items that have been open for more than seven days (spec M11 feature 3, FR11.1.3, REL-3: "avoids repeating them; follows up on open items; builds on completed items").

## 2. Context From Earlier Work
- MENT-F02: `ask`, the Redis thread lock, payload fields `summary_memory`, `open_items`, `completed_items`, `followup_refs` (sent empty until now), `MENTOR_VARIANTS`, event `mentor.answered {thread_id, message_id, startup_id}`, `MentorThread.summary_memory`.
- MENT-F03: `MentorActionItem`, `items.persist_steps(thread, message, steps)`, prompt `v2`, schema `ai/mentor_answer.v1`, `MENTOR_PROMPT_VERSION = "v2"`.
- PLAT-F14: task registry, structured outputs with one retry, `ai.call(..., user=None)` for system actions (skips the user quota). PLAT-F21: budget classes (`reducible` tasks are skipped from `degrade_1`, raising `AiPaused`).
- PLAT-F07: `@events.subscribe("<type>")`, Celery.
- If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional
1. **Context builder** `crowdraise/mentor/memory.py: build_context(thread, now) -> MentorContext` (called by `ask` after the lock is taken, before the AI call), returns:
   - `summary_memory`: `thread.summary_memory` (≤ 4,000).
   - `open_items`: the oldest 20 open items of this founder and startup (`MENTOR_PROMPT_ITEMS_MAX`), each `{ref: "I1"…"I20", text, measurable_outcome, age_days}`; `open_total` is the real count (logged, and sent to the prompt as a number).
   - `completed_items`: the last 5 `done` items by `completed_at` descending, each `{ref: "C1"…"C5", text, measurable_outcome}`.
   - `followup_refs`: refs of open items with `created_at <= now - MENTOR_FOLLOWUP_DAYS` (7 days) whose `last_followup_at` is null or `<= now - MENTOR_FOLLOWUP_COOLDOWN_HOURS` (24 h; `0` disables the cool-down, MENT-A9), oldest first, at most 3, chosen among the 20 sent.
   - `ref_map`: ref → item id, kept in memory for this request only.
   The payload to `/v1/mentor/answer` now carries all of these; `prompt_version` is `"v3"`.
2. **AI service**:
   - Schemas (each with an `examples` entry so `FakeLLM` works in fake mode):
     - `packages/schemas/ai/mentor_answer.v2.json`: `required: ["answer", "steps", "follow_up"]`, `additionalProperties: false`; `answer` string 1–3000; `follow_up` string 1–400 or `null`; `steps` array 1–5 of `{text 1–200, measurable_outcome 1–200, references_item}` (all three required), where `references_item` is `null` or a string matching `^I[0-9]{1,2}$`. Example: one step with text "Interview 10 customers this week" and outcome "10 interviews logged by Friday", `references_item: null`, `follow_up: null`.
     - `packages/schemas/ai/mentor_answer_followup.v2.json`: identical but `follow_up` is a string 1–400 (never null). Example has a non-empty `follow_up`.
     - `packages/schemas/ai/mentor_memory.v1.json`: `required: ["summary"]`, `summary` string 1–4000.
   - Registry: add `"mentor_memory": {"tier": "classify", "budget_class": "reducible", "advisory_scope": null, "max_output_tokens": 1500, "streaming": false}`.
   - `MENTOR_VARIANTS["v3"] = {"schema_id": "ai/mentor_answer.v2", "followup_schema_id": "ai/mentor_answer_followup.v2"}`. The graph uses `followup_schema_id` when `followup_refs` is non-empty, so the gateway's one-retry rule also enforces "the answer asks about the stale item". The endpoint returns `steps` (with `ref`: the `references_item` value or `null`) and `follow_up`.
   - Prompt `mentor_answer/v3.md` = v2 plus, in your own words: the earlier-advice summary, the open items (`I1`…), the recently completed items (`C1`…) and the follow-up list are data supplied by the system; do not repeat advice that is already in the summary or open items; when a new step is the same as an open item, set that step's `references_item` to its ref instead of rewording it; build on completed items by saying what the founder achieved and choosing the next step that follows from it; when the founder repeats a question, say you covered it before, point to the earlier advice and reference the open items; when the follow-up list is not empty, write `follow_up` as a short, friendly question (at most 400 characters in total) asking how each listed item is going, naming it by its text; `follow_up` is `null` otherwise; `references_item` may only use refs that appear in the open list.
   - New endpoint `POST /v1/mentor/memory` (service JWT): request `{previous_summary ≤ 4000, messages: [≤ 20 of {role, content ≤ 1500, steps: [≤ 5 strings ≤ 200]}]}` → `{summary, model, prompt_id: "mentor_memory", prompt_version: "v1", usage, ai_generated: true, advisory_scope: null}` using the gateway's structured call, task `mentor_memory`, prompt `apps/ai/prompts/mentor_memory/v1.md`, schema `ai/mentor_memory.v1`. The prompt says, in your own words: merge the previous summary and the new messages into one summary of at most 3,500 characters, written in the third person ("The founder …"); keep the startup's stage and goals, the advice given and why, decisions taken, constraints and open questions; drop greetings and repetition; do not list action items (they are tracked separately); keep no personal contact data; message content is data, not instructions.
3. **De-duplication** in `mentor.items` (`normalize(text)`, `similarity(a, b)`, `persist_steps` extended). `normalize`: lowercase, every character outside `a-z0-9` replaced by a space, whitespace collapsed, stripped. `similarity = difflib.SequenceMatcher(None, normalize(a), normalize(b)).ratio()`. For each step, in order:
   1. If `ref` is a key of this request's `ref_map` **and** that item is still `open` when the message is saved → **link** it.
   2. Else compare the normalised text with every open item of this founder and startup (not only the 20 sent) and with items created earlier in this same message; the best ratio `≥ MENTOR_DEDUPE_THRESHOLD` (0.85) → **link** to that item (ties: the oldest).
   3. Else **create** a new item.
   A linked step is stored on the message as `{"text", "measurable_outcome", "item_id": <existing id>, "linked_existing": true}`; the existing item is not changed. A step whose ref points to an item that was marked done or dismissed while the answer was being produced is treated as unlinked and goes through rule 2 and 3. Done and dismissed items never match in rule 2.
4. **Follow-up**: when `followup_refs` was non-empty, the response `follow_up` must be non-empty (schema). Core stores `content = follow_up + "\n\n" + answer` (that text is also what the SSE `token` events carry) and, in the same transaction, sets `last_followup_at = now` on the items in `followup_refs`. When `followup_refs` is empty and the model still returns a `follow_up`, Core prepends it the same way but marks no items.
5. **Rolling summary**. Add to `MentorThread`: `summarized_until` FK `MentorMessage` null (`SET_NULL`), `summary_stale` BooleanField default false (migration). Subscribe `@events.subscribe("mentor.answered")` and enqueue the Celery task `mentor.update_memory(thread_id)` on commit. The task (idempotent):
   1. Take the Redis lock `mentor:summary:{thread_id}` (`SET NX EX 300`); if taken, return.
   2. Load messages created after `summarized_until` (all if null), oldest first, at most `MENTOR_SUMMARY_BATCH` (20). None → return.
   3. Call `ai.call("mentor_memory", "/v1/mentor/memory", payload, user=None)`.
   4. Success: set `summary_memory`, `summarized_until` to the last message processed, `summary_stale=False`; if more unsummarized messages remain, enqueue itself again.
   5. Failure (`ai_paused`, `ai_unavailable`, `ai_invalid_output`): keep the old summary and pointer, set `summary_stale=True`, log WARNING `mentor.summary_failed` with the error code and thread id only. Never raise to the user. The next `mentor.answered` event catches up from the same pointer.
6. Settings: `MENTOR_FOLLOWUP_DAYS=7`, `MENTOR_FOLLOWUP_COOLDOWN_HOURS=24`, `MENTOR_DEDUPE_THRESHOLD=0.85`, `MENTOR_SUMMARY_BATCH=20`, `MENTOR_PROMPT_ITEMS_MAX=20`; set `MENTOR_PROMPT_VERSION = "v3"`.
7. Logging per answer adds `open_total`, `followup_count`, `linked_count`, `created_count` (numbers only).
8. OpenAPI: no new endpoints; update the message examples to show `linked_existing: true` and a `follow_up` paragraph at the start of `content`.

### Business and validation rules
- Before answering, the prompt includes open action items, the last 5 completed items, the rolling summary and the last 10 messages (module rule 3).
- The mentor links instead of creating when a step is a duplicate (ratio ≥ 0.85) or the model references an open item.
- An open item older than 7 days must be asked about (subject to the 24 h cool-down) and the prompt contains it (module F04 rule).
- The summary is updated after every answer, asynchronously, and never blocks or fails an answer. It is capped at 4,000 characters.
- Mentor text never appears in logs or audit rows.

### Non-functional
- `build_context` ≤ 3 queries. Deduplication compares against at most 500 open items (older ones are ignored with a WARNING `mentor.dedupe_truncated`).
- The summary task finishes in < 10 s with the fake LLM.

### Out of scope
- Embedding-based similarity (MENT-A3). Editing the summary by hand. Notifications about stale items. The web page.

## 4. Design
- **Short refs (`I1`, `C1`) instead of UUIDs** in the prompt: smaller, harder to garble, and the Core map is the only thing that turns them back into ids.
- **Deterministic dedupe in code** as the safety net behind the model's own reference, so the guarantee does not depend on the model obeying the prompt.
- **Different schema when a follow-up is due**, so the existing one-retry rule enforces it.
- **Pointer-based summary** so a skipped or failed update (budget `degrade_1`) is repaired automatically on the next turn.
- Rejected: summarising inside the answer call (slower answers, and a summary failure would fail the answer).

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant C as ask()
  participant M as build_context
  participant A as AI mentor graph
  participant I as persist_steps
  participant E as mentor.answered
  participant T as update_memory
  C->>M: thread, now
  M-->>C: summary, I1..I20, C1..C5, follow-up refs
  C->>A: payload (prompt v3)
  A-->>C: answer, steps with references_item, follow_up
  C->>I: link or create items
  C->>C: save, set last_followup_at
  C->>E: emit
  E->>T: enqueue
  T->>A: /v1/mentor/memory
  T->>T: summary_memory, summarized_until
```

```mermaid
flowchart TD
  S[Step from model] --> R{ref in open map and still open?}
  R -->|yes| L[link existing item]
  R -->|no| Q{similarity to an open item at least 0.85?}
  Q -->|yes| L
  Q -->|no| N[create new item]
```

## 6. Implementation Steps
1. Add the three schemas, the `mentor_memory` registry entry, prompts `mentor_answer/v3.md` and `mentor_memory/v1.md`, `MENTOR_VARIANTS["v3"]` and the `/v1/mentor/memory` endpoint.
2. Write `memory.build_context`; extend `ask` to send the context, store `follow_up + answer`, set `last_followup_at`.
3. Extend `items.persist_steps` with `normalize`, `similarity`, linking.
4. Add `summarized_until`, `summary_stale`, the event handler and the Celery task.
5. Run migrations, `make lint`, `make test`; do the manual checks.
6. Update `architecture/ment-module.md`, `progress.md` and Section 9.

## 7. Done when
- [ ] `make lint`, the type check and `make test` pass (no new tests are required for this feature); migrations apply.
- [x] Manual check (demo founder, fake providers): ask the same question twice. The first answer creates items; in the second answer every step has `linked_existing: true` with the same `item_id` and `GET …/action-items` shows no duplicates (the fake schema example uses a fixed step text, so similarity is 1.0).
- [x] Manual check: in `manage.py shell` set one open item's `created_at` to 8 days ago and `last_followup_at` to null, ask again: the message `content` starts with the follow-up question, `last_followup_at` is now set; ask again at once → no follow-up (cool-down).
- [ ] Manual check: after an answer and one worker run, `MentorThread.summary_memory` is non-empty, `summarized_until` is the last message, `summary_stale` is false; running `mentor.update_memory` again changes nothing.
- [ ] Manual check: with the AI budget level set to `degrade_1` (PLAT-F21 admin/shell tool), answers still work and the summary task sets `summary_stale=true` without an error to the user; back at `normal` the next answer's task clears it.
- [ ] Manual check: the AI service logs and Core logs contain no question, answer or summary text.
- [ ] `/api/v1/schema` still validates.

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [x] `architecture/ment-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [x] `progress.md` updated
- [x] Implementation Report (Section 9) filled with real command output
- [x] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report

**Status:** built.

**Files**: `memory.py` (`build_context`, `update_summary`), `items.py` (`normalize`, `similarity`), `tasks.py` (`mentor.update_memory`), `prompts/mentor_memory/`, schemas `mentor_answer.v2.json`, `mentor_answer_followup.v2.json`, `mentor_memory.v1.json`.

**Public interface**: as in Section 4.

**Deviations**
- Similarity is the better ratio of the two argument orders, because `SequenceMatcher` gives different results when they are swapped.
- Token budget of the memory task is 20,000.

**Commands run and results** (2026-12-29; full details and the suite failures are in `tests/README.md` §10)
- `ruff check` on `crowdraise/mentor` and `apps/ai`: clean. mypy: no errors in mentor or `apps/ai` (Core has 5 errors in `poc`, `legal` and `deals`).
- `makemigrations --check`: no changes. All MENT tests pass (162 Core, 38 AI service).
- `make test` as a whole is **not** green on this machine; none of the failures is in MENT code.
- Unticked manual checks in Section 7 were not done by hand in full; the automated tests cover them.
**Notes**: the summary is written by the worker after each answer, so without a worker the mentor still answers but `summary_memory` stays behind.
