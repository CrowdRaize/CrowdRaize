# ADVS-F04: Advisory sessions and streaming messages

Module: ADVS (Advisory Panel / Hybrid RAG)   Order: 4 of 7   Size: M
Depends on: ADVS-F03   Unlocks: ADVS-F05, MENT-F02, NEGO-F01

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/advs-module.md` (including "Rules from spec v1.5", "Module assumptions" ADVS-A7 to A12, A16 and "Assumptions about other modules") and the Implementation Reports of ADVS-F03, PITCH-F01 (`visible_to`, `get_owned`), PITCH-F02 (how the existing SSE endpoint and Redis lock are built, reuse the pattern), AUTH-F04 (permissions), PLAT-F04 (pagination) and PLAT-F10 (throttles). Reuse `rag.answer`, `ai.call_stream` and the SSE helper if PITCH-F02 made one. Do not duplicate them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All ADVS tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Let an investor hold a due-diligence conversation about one startup, and a founder hold an advisor conversation about their own startup, with history kept, answers streamed, and every answer labelled with where it came from (spec M4 items 2, 3 and 6, FR4.1.3, FE-1, FE-2). This feature owns who may talk about which startup, the stored conversation, and the Server-Sent Events endpoint that the web chat uses. Under LI-11 everything it returns is information only.

## 2. Context From Earlier Work
- ADVS-F03: `rag.answer(user, startup, mode, question, history) -> Iterator[RagEvent]` (`RagToken`, `RagMeta`, `RagDone`), `ai.call_stream` errors (`ai_unavailable`, `ai_paused`, `ai_quota_exceeded`), `FakeAIClient` defaults for `/v1/rag/answer`.
- PITCH-F01: `startups.visible_to(user)`, `startups.get_owned(user, id)`, `Startup.moderation_state`, `status`. AUTH-F04: `IsActiveUser`, `HasRole`, `get_object_for_user`. PLAT-F04: `CursorPagination`. PLAT-F10: `AIUserThrottle`, `GlobalUserThrottle`. PLAT-F16 is not used (no notifications).
- If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional (spec M4 items 2, 3, 6, FR4.1.3)
1. **Models** in `crowdraise/advisory/models.py` (both inherit `BaseModel`):
   - `AdvisorySession`: `user` FK, `startup` FK, `mode` choices `investor_dd, founder_advisor` (the `mentor` mode belongs to MENT, ADVS-A7), `title` char(80) default `"New conversation"`, `last_message_at` null. Index `(user, startup, -created_at)`.
   - `AdvisoryMessage`: `session` FK, `role` choices `user, assistant`, `content` text, `route` choices `kb, web, none` null (assistant only), `confidence` decimal(4,3) null, `citations` jsonb default `[]`, `ai_generated` bool (true for assistant), `ai_model` char(80) blank, `ai_prompt_version` char(80) blank, `usage` jsonb default `{}`. Index `(session, created_at)`. Check constraint: assistant rows have a `route`.
2. **Access** `crowdraise/advisory/access.py`:
   - `require_session_access(user, startup, mode)`: role first: `investor_dd` needs an active **investor**, `founder_advisor` an active **founder**, any other role (engineer, admin) → `403 forbidden_role`. Then the object: `founder_advisor` → `startups.get_owned(user, startup_id)` or `404 not_found`; `investor_dd` → the startup is in `startups.visible_to(user)` (published and visible) **or** any registered rule returns true; else `404 not_found`. A startup with `moderation_state == "removed"` is always `404` (rules cannot override it). Accreditation is not required (ADVS-A10).
   - `register_access_rule(fn)` where `fn(user, startup) -> bool`; exported as `crowdraise.advisory.register_access_rule`. Rules run only for `investor_dd`; an exception in a rule is logged `advisory.access_rule_failed` and counts as false.
3. **Endpoints** (all `IsActiveUser`, `GlobalUserThrottle`; messages also `AIUserThrottle`; responses expose `advisory_scope: "information_only"`):
   - `POST /api/v1/advisory/sessions` body `{startup_id, mode}` → `201` session `{id, startup_id, startup: {id, name}, mode, title, created_at, last_message_at, advisory_scope}` (ADVS-A16). `mode: "mentor"` or any other value → `400 validation_error` (`details.fields.mode`). More than 100 sessions of this user for this startup → `409 session_limit_reached`.
   - `GET /api/v1/advisory/sessions?startup_id=&cursor=&limit=` → the caller's own sessions, PLAT cursor shape `{results, next_cursor}`, newest first by `created_at` (PLAT pagination order; `last_message_at` is returned so the UI can show it). With `startup_id`, the same access check as creating (so a lost access gives `404`); without it, all of the caller's sessions whose startups they can still access.
   - `GET /api/v1/advisory/sessions/{id}` → the session plus `messages[{id, role, content, route, confidence, citations, ai_generated, ai_model, ai_prompt_version, created_at}]` ascending, the last 200 only, with `messages_truncated` (ADVS-A8). Another user's session or lost access → `404 not_found`. `confidence` is a number with 3 decimals.
   - `POST /api/v1/advisory/sessions/{id}/messages` body `{content}` (1–2000 characters after strip, else `400 validation_error`) → `200 text/event-stream`. Sequence: load the session of the caller (`404` otherwise) → re-check access (`404` if lost) → acquire the Redis lock `advisory:lock:{session_id}` (`SET NX EX 120`; busy → `409 message_in_progress`; always released) → history = the last 10 stored messages (ascending, `{role, content}`) → `rag.answer(...)`; **pull the first event before sending the response headers**, so errors raised before the stream (`503 ai_unavailable`, `503 ai_paused`, `429 ai_quota_exceeded`, `429 rate_limited`, `502 ai_invalid_output`) are ordinary JSON error responses and nothing is stored. Then stream:
     ```
     event: token  data: {"text": "..."}          (zero or more)
     event: meta   data: {"route","confidence","citations","advisory_scope","mode","retrieved","web_results"}
     event: done   data: {"message_id","session_id","title","route","confidence","ai_generated":true,"advisory_scope":"information_only","ai_model","ai_prompt_version","usage"}
     ```
     The AI event `done` is replaced by this `done` after the messages are stored. A failure after streaming has started sends `event: error data: {"code","message"}` and ends the stream; nothing is stored (ADVS-A9). A client disconnect closes the upstream stream and stores nothing.
   - Headers: `Content-Type: text/event-stream; charset=utf-8`, `Cache-Control: no-cache, no-transform`, `X-Accel-Buffering: no`. Check that `infra/nginx.conf` does not buffer these paths; add a `location` with `proxy_buffering off` for `/api/v1/advisory/sessions/` if PITCH-F02 has not already covered all SSE routes.
4. **Persistence** when the AI stream finishes: in one transaction create the user message (`content` as sent, `ai_generated=false`) and the assistant message (`content` = the concatenated tokens, `route`, `confidence`, `citations` from `meta`, `ai_generated=true`, `ai_model` = `done.model` or `""` when no model ran, `ai_prompt_version` = `"<prompt_id>@<prompt_version>"`, `usage`); set `last_message_at = now()`; on the first exchange set `title` to the first 60 characters of the question with whitespace collapsed and `…` appended when cut (ADVS-A8). Then send the final `done` event. If the transaction fails send `error {code: "internal_error"}` and store nothing.
5. **LI-11** (spec M4 item 2, module rule 11): every session, message list and `done`/`meta` payload carries `advisory_scope: "information_only"`; assistant messages have `ai_generated: true`. The disclaimer text is not stored; the frontend shows `texts.ai_info_disclaimer` from `GET /config`. Do not add recommendation wording anywhere in this feature.
6. **Logging** (module rule 8): per answered message log INFO `advisory.answered {session_id, user_id, startup_id, mode, route, confidence, input_tokens, output_tokens, duration_ms}`; never the question, the answer or citations. No audit entries (informational feature, A-30).

### Business and validation rules
- investor_dd: published startup (or a registered rule such as a Deal); founder_advisor: owner only; otherwise `404` (module rule 7).
- Questions, answers and history are never sent to anyone except the AI service (and Tavily through F03's rules).
- Nothing is stored when the AI service is down (module F04 key rule).
- A session belongs to one user; there is no sharing and no deletion in this feature.

### Non-functional
- Core overhead per message (excluding the AI call) < 50 ms; the first SSE byte is sent as soon as the first AI event arrives; list < 100 ms for 100 sessions.

### Out of scope
- Founder classification and web merge (F05). Mentor sessions (MENT). Deleting or renaming sessions, export, and the web chat (FE).

## 4. Design
- **Pull the first AI event before answering** so clean JSON errors are possible; once bytes are sent only an `error` event is possible.
- **Store only completed exchanges**: history never shows half answers or questions that got no reply (ADVS-A9).
- **Access in one function** (`require_session_access`) used at create, list-with-filter, read and every message, so a lost deal or a moderation change takes effect immediately.
- **`register_access_rule`** keeps ADVS independent of NEGO, which registers "has a Deal with this startup" later.

```python
# NEGO-F01 will do, at app ready():
advisory.register_access_rule(lambda user, startup: Deal.objects.filter(investor=user, startup=startup).exists())
```

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant C as Client
  participant V as POST /messages
  participant A as access + lock
  participant R as rag.answer
  participant AI as AI /v1/rag/answer
  participant DB as Postgres
  C->>V: {content}
  V->>A: role, ownership/visibility, lock
  V->>R: history (last 10)
  R->>AI: stream (first event pulled)
  AI-->>V: token… meta done
  V-->>C: SSE token… meta
  V->>DB: user + assistant message, title
  V-->>C: done {message_id}
```

## 6. Implementation Steps
1. Add models and migration; write `access.py` and `register_access_rule`.
2. Write the services (`create_session`, `list_sessions`, `get_session`, `send_message` generator) and the SSE helper (reuse PITCH's if present).
3. Write serializers, views, URLs and OpenAPI docs with examples for SSE and for `ai_unavailable`, `ai_paused`, `ai_quota_exceeded`, `rate_limited`, `message_in_progress`, `session_limit_reached`, `forbidden_role`, `not_found`, `validation_error`.
4. Export `register_access_rule` from `crowdraise.advisory`; check the nginx buffering note.
5. Run `make lint`, `make test`; run the manual checks.
6. Update `architecture/advs-module.md`, `progress.md` and Section 9.

## 7. Done when
- [ ] `make lint` is clean and `make test` passes (no new tests are required for this feature); migrations apply.
- [ ] Manual check (demo investor, a published demo startup, fake providers): `POST /advisory/sessions {startup_id, mode: "investor_dd"}` → `201`; `POST …/messages {"content":"What does it do?"}` with `curl -N` shows `token`, `meta`, `done`; `GET /advisory/sessions/{id}` shows two messages, the assistant one with `route`, `confidence`, `ai_generated: true`, and the title is the question.
- [ ] Manual check: a founder who owns the startup creates `founder_advisor`; another founder gets `404`; an engineer gets `403 forbidden_role`; `mode: "mentor"` gives `400 validation_error`; an investor on a draft startup gets `404`; after `startups.set_moderation(..., "hidden", ...)` the investor's next message gets `404`.
- [ ] Manual check: register a rule in the shell returning true for a draft startup; the investor can create a session and ask; with `moderation_state="removed"` it is `404` regardless.
- [ ] Manual check: stop the AI service (or script `FakeAIClient` to raise): the message call returns `503 ai_unavailable` as JSON and `GET /advisory/sessions/{id}` shows no new messages.
- [ ] Manual check: two parallel messages on one session: the second gets `409 message_in_progress`; a `content` of 2,001 characters gives `400 validation_error`; after 11 exchanges the AI call receives exactly the last 10 stored messages as `history` (check `FakeAIClient.calls`).
- [ ] Manual check: the AI daily token quota exhausted (set `AI_DAILY_TOKEN_QUOTA` low) gives `429 ai_quota_exceeded`; logs show `advisory.answered` with route and confidence and no question text.
- [ ] `/api/v1/schema` lists the four endpoints; the SSE endpoint's description names the three events.

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/advs-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] `progress.md` updated
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report (left blank; the Implementer fills this in)
- Files created/modified (with one-line purpose each)
- Public interface as actually built (signatures/routes), including any deviations from Section 4 and why
- Commands run and real results (`make lint`, `make test` summary line, manual checks, nginx note)
- Notes for the next engineer: how NEGO registers its access rule; how MENT can reuse the SSE helper
- Known limitations and follow-ups

### Report (2026-12-24)

Built: models, access.py, services.py, serializers.py, views.py, urls.py. No nginx.conf exists in infra/. An EventStreamRenderer lets clients send Accept: text/event-stream; errors before the stream are still application/json.

Checks run: see `architecture/progress.md`.
