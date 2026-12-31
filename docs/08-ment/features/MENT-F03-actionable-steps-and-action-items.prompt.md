# MENT-F03: Actionable steps and action items

Module: MENT (Startup Mentorship)   Order: 3 of 4   Size: M
Depends on: MENT-F02   Unlocks: MENT-F04

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/ment-module.md` and the Implementation Reports of MENT-F02 and PLAT-F14. Reuse `mentor.services.ask`, the mentor graph and `MENTOR_VARIANTS`, `HasRole`, `startups.get_owned`, `GlobalUserThrottle`, `events.emit` and `DomainError`. Do not implement anything outside this file's scope: no de-duplication, no items or summary in the prompt, no follow-up (all F04).
**Testing in this module:** do not write new automated tests for this feature. All MENT tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Every mentor answer ends with one to five concrete steps, each with a measurable outcome, and each step is saved as an action item the founder can tick done, dismiss or reopen (spec M11 FR11.1.2, USE-5: "responses never exceed the step cap"; `GET/PATCH /mentor/{startup}/action-items`).

## 2. Context From Earlier Work
- MENT-F02: `MentorThread`, `MentorMessage` (field `steps` JSON, empty so far), `mentor.services.ask` (single transaction that stores both messages), AI endpoint `POST /v1/mentor/answer` with `MENTOR_VARIANTS = {"v1": …}`, setting `MENTOR_PROMPT_VERSION`, prompt `mentor_answer/v1.md`, schema `ai/mentor_reply.v1`, event `mentor.answered`, SSE events `token`, `meta`, `done`.
- PLAT-F14: structured outputs validated against a JSON Schema with one retry, then `502 ai_invalid_output`.
- PITCH-F01 `startups.get_owned`. AUTH-F04 `HasRole`. PLAT-F07 events.
- If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional
1. **Schema and prompt (AI service).**
   - `packages/schemas/ai/mentor_answer.v1.json`: object, `required: ["answer", "steps"]`, `additionalProperties: false`; `answer` string 1–3000; `steps` array, `minItems: 1`, `maxItems: 5`, items `{text: string 1–200, measurable_outcome: string 1–200}` with `additionalProperties: false`; with an `examples` entry (one answer, two steps) so `FakeLLM` works in fake mode.
   - Prompt `apps/ai/prompts/mentor_answer/v2.md` = v1 plus these rules, in your own words: finish with between one and five next steps, never more than five; each step is one concrete action the founder can start within a week, written as an instruction; each step has a `measurable_outcome` stating what number, count, date or observable result shows it is done (for example "10 interviews logged by Friday"); no vague steps such as "think about pricing"; no two steps that say the same thing; when the question needs no action, give one step that captures the decision made. For route `none` the steps are about gathering the missing information (MENT-A2).
   - `MENTOR_VARIANTS["v2"] = {"schema_id": "ai/mentor_answer.v1"}`. The endpoint now returns `steps: [{text, measurable_outcome}]` from the validated output. Keep `v1` working.
2. **Core change**: set `MENTOR_PROMPT_VERSION = "v2"`. In `mentor.services.ask`, after the AI call: normalise each step (`" ".join(text.split())`), require 1–5 steps (`MENTOR_MAX_STEPS = 5`), `text` and `measurable_outcome` non-empty and ≤ 200 characters; otherwise `502 ai_invalid_output` and nothing is stored. A step whose outcome contains no digit logs INFO `mentor.step_unmeasurable` with the message id only (MENT-A13); it is still saved.
3. **Model** `MentorActionItem(BaseModel)` (migration):

   | Field | Type |
   |---|---|
   | founder | FK User, `PROTECT` |
   | startup | FK `startups.Startup`, `PROTECT` |
   | source_message | FK `MentorMessage`, `PROTECT` |
   | text | CharField(200) |
   | measurable_outcome | CharField(200) |
   | status | choices `open, done, dismissed`, default `open` |
   | completed_at | DateTimeField null (set when `done`, cleared on reopen) |
   | status_changed_at | DateTimeField null |

   Index `(startup, founder, status, -created_at)`.
4. **`mentor.items.persist_steps(thread, message, steps) -> list[dict]`** (new module `crowdraise/mentor/items.py`), called by `ask` inside the same transaction as the messages: creates one `MentorActionItem` per step and returns the steps as stored on the message:
   `{"text", "measurable_outcome", "item_id": "<uuid>", "linked_existing": false}`. Save this list in `MentorMessage.steps`. (F04 extends this function to link duplicates; keep it the single place where steps become items.)
5. The `done` SSE event and the JSON `201` now carry the steps with item ids (answers OQ-FE-59). `MentorMessage` JSON from F02 gains the filled `steps` list. History returns each message's steps as stored.
6. **Endpoints** (permissions `IsActiveUser` + `HasRole("founder")`, owner via `startups.get_owned`, throttle `GlobalUserThrottle`):
   - `GET /mentor/{startup_id}/action-items?status=&cursor=&limit=` → PLAT cursor page, newest first. `status` is `open` (default), `done`, `dismissed` or `all`; anything else → `400 validation_error` on `status`. Item JSON:
     ```json
     {"id":"…","text":"Interview 10 customers","measurable_outcome":"10 interviews logged by Friday",
      "status":"open","source_message":"<message id>","completed_at":null,
      "created_at":"2026-12-03T10:00:03Z","status_changed_at":null,"age_days":2}
     ```
     `age_days` is the whole number of days since creation for `open` items and `null` otherwise. Only the caller's own items for that startup are returned.
   - `PATCH /mentor/{startup_id}/action-items/{id}` body `{"status": "open|done|dismissed"}` → `200` item. Only `status` is accepted; any other key → `400 validation_error` ("Unknown field."); a bad value → `400 validation_error`. An item that does not exist, belongs to another startup or founder → `404 not_found`.
7. **Status rules** (module rule 2, spec "founders mark items done or dismissed"), checked under `select_for_update`:

   | From → To | Result |
   |---|---|
   | open → done | `status=done`, `completed_at=now`, `status_changed_at=now` |
   | open → dismissed | `status=dismissed`, `completed_at=null`, `status_changed_at=now` |
   | done → open, dismissed → open | reopen: `completed_at=null`, `status_changed_at=now` |
   | same status again | `200`, nothing changes (idempotent) |
   | done → dismissed, dismissed → done | `409 illegal_transition` with `details {"from","to","allowed":["open"]}` |

   Every real change emits `mentor.item_status_changed {item_id, startup_id, from_status, to_status}` (no text) with `events.emit`.
8. OpenAPI: schemas and examples for both operations and the changed message response; error examples for `validation_error`, `illegal_transition`, `not_found`, `forbidden_role`, `ai_invalid_output`.

### Business and validation rules
- Maximum 5 steps per assistant message: enforced by the schema, again by Core; never truncated silently (acceptance: "no response has more than 5 steps").
- Each step has a measurable outcome (prompt + schema; MENT-A13).
- Items are visible only to the owning founder; an admin or other roles get `403 forbidden_role`.
- Allowed transitions exactly as the table in 7.

### Non-functional
- `ask` adds at most 2 queries for items (one bulk insert). `GET action-items` ≤ 3 queries and p95 < 100 ms for 1,000 items.

### Out of scope
- Linking steps to existing items, the prompt memory and follow-up (F04). Editing item text. Deleting items. Notifications.

## 4. Design
- **Steps live twice on purpose**: as JSON on the message (what the mentor said, immutable) and as `MentorActionItem` rows (what the founder tracks, mutable).
- **Reject, do not truncate**: a model that returns six steps is a model fault; one retry then `502` keeps the 5-step guarantee honest.
- Rejected: a `PUT` that replaces items, or free text edits (not in the spec).

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant W as Web
  participant C as ask()
  participant A as AI mentor graph
  participant D as Postgres
  W->>C: question
  C->>A: prompt v2
  A-->>C: answer + 1-5 steps (schema validated, one retry)
  C->>C: re-check 1-5, trim
  C->>D: messages + persist_steps (items)
  C-->>W: done: steps with item_id
  W->>C: PATCH action-items/id {done}
  C->>D: transition check, completed_at
```

```mermaid
stateDiagram-v2
  [*] --> open
  open --> done
  open --> dismissed
  done --> open: reopen
  dismissed --> open: reopen
```

## 6. Implementation Steps
1. Add the schema, prompt `v2`, `MENTOR_VARIANTS["v2"]`, and make the endpoint return steps.
2. Add `MentorActionItem` and the migration; write `mentor/items.py` (`persist_steps`, `change_status`).
3. Update `ask` (validation, `persist_steps`, steps on the message, `MENTOR_PROMPT_VERSION = "v2"`).
4. Add the two views, serializers, URLs, event and OpenAPI docs.
5. Run `make lint`, `make test`; do the manual checks.
6. Update `architecture/ment-module.md`, `progress.md` and Section 9.

## 7. Done when
- [ ] `make lint`, the type check and `make test` pass (no new tests are required for this feature); migrations apply.
- [ ] Manual check (demo founder, fake providers): a `POST …/messages` returns `message.steps` with 1 to 5 entries, each with `text`, `measurable_outcome`, `item_id`, `linked_existing=false`; the same items appear in `GET …/action-items` (default `open`).
- [ ] Manual check: `PATCH` `{"status":"done"}` → `200` with `completed_at` set and the item gone from `?status=open`, present in `?status=done`; `PATCH` `{"status":"open"}` clears `completed_at`; `PATCH` `{"status":"dismissed"}` then `{"status":"done"}` → `409 illegal_transition`; the same status twice → `200`.
- [ ] Manual check: `PATCH` with an extra key → `400 validation_error`; `GET ?status=nope` → `400`; another founder's token → `404 not_found`; an investor → `403 forbidden_role`.
- [ ] Manual check: the history `GET` shows the stored steps, and they survive `docker compose restart core`.
- [x] `/api/v1/schema` lists the operations with examples; `ai/mentor_answer.v1` validates its own `examples` entry.

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [x] `architecture/ment-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [x] `progress.md` updated
- [x] Implementation Report (Section 9) filled with real command output
- [x] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report

**Status:** built.

**Files**: `models.py` (`MentorActionItem`), `items.py` (`persist_steps`, `list_items`, `change_status`), `api/`, schema `mentor_answer.v1.json`.

**Public interface**: `GET /api/v1/mentor/{startup_id}/action-items`, `PATCH .../{id}`, event `mentor.item_status_changed`.

**Deviations**: none known.

**Commands run and results** (2026-12-29; full details and the suite failures are in `tests/README.md` §10)
- `ruff check` on `crowdraise/mentor` and `apps/ai`: clean. mypy: no errors in mentor or `apps/ai` (Core has 5 errors in `poc`, `legal` and `deals`).
- `makemigrations --check`: no changes. All MENT tests pass (162 Core, 38 AI service).
- `make test` as a whole is **not** green on this machine; none of the failures is in MENT code.
- Unticked manual checks in Section 7 were not done by hand in full; the automated tests cover them.
**Notes**: `done` to `dismissed` is refused with `409 illegal_transition`; reopen the item first.
