# ONBD-F03: AI onboarding interview

Module: ONBD (Profile Onboarding & User Verification)   Order: 3 of 10   Size: M
Depends on: ONBD-F02, PLAT-F14   Unlocks: —

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/onbd-module.md` and the Implementation Reports of ONBD-F01, ONBD-F02, PLAT-F10, PLAT-F11, PLAT-F14 and PLAT-F21. Reuse `ai.complete`, `ai.stream`, `ai.structured`, `ai.label_fields`, `AIUserThrottle`, `EncryptedJSONField` and `profiles.validate_fields`. Do not duplicate them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All ONBD tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Some users would rather talk than fill in forms. The AI interviewer chats with them, asks role-specific questions one at a time, and turns their answers into suggested profile fields. Nothing is saved to the profile until the user accepts a suggestion. The interview can be left and resumed later (spec BO-1, module rule 6).

## 2. Context From Earlier Work
- PLAT-F14: Core `ai.complete(task, prompt_id, prompt_version, *, user, input, data_blocks)`, `ai.stream(...) -> Iterator[AIStreamEvent]` (events `token`, `done`, `error`), `ai.structured(task, prompt_id, prompt_version, schema_id, *, user, input, data_blocks)`, `ai.label_fields(result)`; task registry `packages/schemas/ai/tasks.v1.json`; prompts in `apps/ai/prompts/<prompt_id>/<version>.md`; schemas in `packages/schemas/`; `FakeLLM.script(task, [...])`.
- PLAT-F10: `AIUserThrottle`, AI quota (`429 ai_quota_exceeded`). PLAT-F21: budget pre-call hook (`503 ai_paused` when a task's budget class is paused).
- PLAT-F11: `EncryptedJSONField`.
- ONBD-F01: field names per role, `profiles.validate_fields(role, data)`, `profiles.get_profile(user)`. ONBD-F02: wizard state (the interview does not complete steps).
- If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional (spec BO-1, module rule 6)
1. Model `OnboardingInterview(BaseModel)`: `user` FK CASCADE, `role` CharField, `turns` `EncryptedJSONField` (list of `{"role": "user"|"assistant", "content", "ts"}`), `extracted_fields` `EncryptedJSONField` dict default {}, `user_turns` PositiveSmallIntegerField default 0, `status` choices `active, completed, abandoned` default `active`, `last_activity_at` DateTimeField, `ai_generated` bool default True, `ai_model` CharField blank, `ai_prompt_version` CharField blank. At most one `active` interview per user (partial unique constraint on `user` where `status='active'`).
2. Interview scope: all of the caller's role fields from ONBD-F01 **except** `phone` and `date_of_birth`, which are only entered in the basics form (A: keep the most sensitive data out of AI prompts).
3. AI tasks added to `packages/schemas/ai/tasks.v1.json`:

   | Task | tier | budget_class | advisory_scope | max_output_tokens | streaming |
   |---|---|---|---|---|---|
   | `onboarding_interview` | chat | standard | null | 600 | true |
   | `onboarding_extract` | classify | standard | null | 2000 | false |

   Prompt files `apps/ai/prompts/onboarding_interview/v1.md` and `apps/ai/prompts/onboarding_extract/v1.md`:
   - Interviewer: friendly, one question at a time, plain English, ≤ 80 words per reply; covers the listed missing fields first, in the role's step order; never asks for date of birth, phone, ID numbers, bank or financial account details; never gives investment advice; when all fields are covered, thanks the user and tells them to review the suggestions. Inputs: `role`, `fields` (names + one-line descriptions), `missing_fields`, `turn_number`, `max_turns`.
   - Extractor: reads the transcript and returns only facts the user stated, mapped to the schema; never invents values; returns `interview_complete=true` when every field in `fields` has been answered or explicitly declined.
   Schemas `packages/schemas/ai/profile_suggestion.founder.v1.json`, `.investor.v1.json`, `.engineer.v1.json`: object `{"suggested_fields": {<role fields except phone/date_of_birth, each optional, types and limits from ONBD-F01>}, "interview_complete": boolean}`, `additionalProperties: false`, with an `examples[0]`. ONBD-F04 reuses these schemas.
4. Endpoints under `/api/v1/onboarding/` (roles founder, investor, engineer; allowed for non-active users; throttle `AIUserThrottle`):
   - `POST /interview` body `{"interview_id"?: uuid, "message": str}` (message 1–2,000 chars after trim, else `400 validation_error`).
     - No `interview_id`: continue the caller's `active` interview if there is one, else create a new one.
     - With `interview_id`: must be the caller's (else `404 not_found`); `status` must be `active` (else `409 interview_closed`).
     - `user_turns` already 40 → `409 interview_turn_limit` ("This interview has reached 40 messages. Review your suggestions to finish.").
     - Without `?stream=1`: `200 {"interview_id","reply","suggested_fields","done","turn","max_turns":40,"ai_generated":true,"ai_model","ai_prompt_version","extraction_error":null}`.
     - With `?stream=1`: `text/event-stream` (headers `Cache-Control: no-cache`, `X-Accel-Buffering: no`). Events: `token` `{"text"}` for each reply chunk, then one `done` with exactly the JSON body above, or one `error` `{"code","message"}` and the stream ends.
   - `GET /interview/current` → the caller's `active` interview (same shape as below) or `404 not_found` (lets clients resume without storing the id; answers FE open question OQ-FE-40).
   - `GET /interview/{id}` → `200 {"id","status","turns":[{"role","content","ts"}],"extracted_fields","user_turns","max_turns":40,"ai_generated":true,"ai_model","ai_prompt_version","created_at"}` (owner only, else 404).
   - `POST /interview/{id}/finish` → sets `status=completed`; idempotent; returns the interview.
5. Turn processing (`crowdraise/onboarding/interview.py`):
   1. Build input: `role`, `fields`, `missing_fields` (from `profiles.get_profile`, minus phone/date_of_birth), `turn_number = user_turns + 1`, `max_turns = 40`. Data blocks: `interview.transcript` (previous turns as `User: …` / `Interviewer: …` lines, newest last, trimmed from the oldest so it stays ≤ 24,000 chars), and `interview.new_message` (the new message). Never pass phone, date of birth or document data.
   2. Reply: `ai.stream("onboarding_interview", "onboarding_interview", "v1", ...)` for `?stream=1`, else `ai.complete(...)` with the same arguments.
   3. Extraction: `ai.structured("onboarding_extract", "onboarding_extract", "v1", f"ai/profile_suggestion.{role}.v1", ...)` over the full transcript including the new exchange.
   4. Clean the suggestions: validate each suggested field on its own with `profiles.validate_fields(role, {name: value})`; drop invalid ones (log `onboarding.suggestion_dropped` with field names only). Merge the valid ones into `extracted_fields` (newer values win).
   5. Persist in one transaction: append the user turn and the assistant turn, `user_turns += 1`, `last_activity_at`, `ai_model`/`ai_prompt_version` from the reply result (`ai.label_fields`), and `status=completed` when `interview_complete` is true or `user_turns` reaches 40. `done` in the response = `status == completed`.
   - If step 2 fails (`ai_quota_exceeded`, `ai_paused`, `ai_unavailable`, or a stream `error`), nothing is persisted and the error is returned (JSON error envelope, or an SSE `error` event once streaming has started).
   - If step 3 fails (`ai_invalid_output`, `ai_unavailable`, `ai_paused`), the reply is still persisted and returned; `suggested_fields` keeps the previous merged values and `extraction_error` is the error code.
6. Applying suggestions is **not** done here: the client sends accepted values through `PATCH /onboarding/profile` (ONBD-F01), which emits `profile.updated` with `source="user"`. (The interview never writes the profile.)
7. Abandonment: a daily beat task `onboarding.abandon_stale_interviews` (03:30 UTC) sets `status=abandoned` on `active` interviews with `last_activity_at` older than 30 days (A).

### Business and validation rules
- Task `onboarding_interview` (chat tier, Sonnet); schema `profile_suggestion.<role>.v1.json`.
- Max 40 user messages per interview; message ≤ 2,000 chars.
- Suggestions are stored in `extracted_fields` and are never saved to the profile without an explicit `PATCH` by the user (module rule 6).
- Every reply is labelled AI-generated (`ai_generated: true` plus model and prompt version) (LI-7).
- Interview text is user content: wrapped in `<data>` blocks, encrypted at rest, never logged.

### Non-functional
- Streaming: first `token` event leaves Core as soon as the AI service sends its first token (no buffering in Core).
- One interview turn costs two AI calls (reply + extraction); document this in the report for AI budget planning.

### Out of scope
- Voice input. Applying suggestions server-side. Completing wizard steps from the interview.

## 4. Design
- **Reply and extraction as two calls**: the reply can stream naturally, and extraction runs on the cheap classify tier with a strict schema and the gateway's retry-once validation. Rejected: one structured call returning `{reply, suggested_fields}` (cannot stream the reply, and a schema failure would lose the reply too).
- **Validate each suggestion separately** so one bad value does not discard the rest.
- Example (non-streaming):
```json
POST /api/v1/onboarding/interview
{"message":"I'm an angel investor, mostly fintech and SaaS, cheques between 25k and 100k dollars."}
200 {"interview_id":"6b0c...","reply":"Thanks! Which stages do you usually invest in: idea, MVP, early revenue or growth?","suggested_fields":{"investor_type":"angel","industries":["fintech","saas"],"ticket_min_minor":2500000,"ticket_max_minor":10000000,"currency":"USD"},"done":false,"turn":1,"max_turns":40,"ai_generated":true,"ai_model":"claude-sonnet-5-5","ai_prompt_version":"onboarding_interview@v1","extraction_error":null}
```
- SSE example:
```
event: token
data: {"text":"Thanks! Which stages"}

event: done
data: {"interview_id":"6b0c...","reply":"Thanks! Which stages ...","suggested_fields":{...},"done":false,"turn":1,"max_turns":40,"ai_generated":true,"ai_model":"claude-sonnet-5-5","ai_prompt_version":"onboarding_interview@v1","extraction_error":null}
```

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant C as Client
  participant V as InterviewView
  participant I as interview.turn
  participant AI as ai.stream / ai.structured
  participant DB as Postgres
  C->>V: POST /onboarding/interview?stream=1
  V->>I: user, message
  I->>AI: onboarding_interview (transcript + message as data)
  AI-->>C: token events (relayed)
  I->>AI: onboarding_extract (schema profile_suggestion.<role>.v1)
  AI-->>I: suggested_fields, interview_complete
  I->>I: validate each field, merge
  I->>DB: append turns, update extracted_fields, status
  I-->>C: done event
```

```mermaid
stateDiagram-v2
  [*] --> active
  active --> completed: extractor says complete, 40 messages, or finish
  active --> abandoned: 30 days idle
```

## 6. Implementation Steps
1. Add the model and migration (encrypted JSON fields, partial unique constraint).
2. Add the two tasks to `tasks.v1.json`, the two prompt files and the three suggestion schemas (with examples so FakeLLM defaults work).
3. Write `interview.py` (input building, transcript trimming, reply, extraction, cleaning, persistence, error handling).
4. Add the endpoints, including the SSE response (Django `StreamingHttpResponse`), and OpenAPI docs with the event shapes.
5. Add the beat task for abandonment.
6. Run `make lint` and `make test`; do the manual checks with FakeLLM scripted responses.

## 7. Done when
- [ ] Migration applies; `make lint` clean; `make test` passes (including the PLAT task-registry schema check with the two new tasks).
- [ ] Manual check with `PROVIDER_MODE=fake` and a scripted FakeLLM: `POST /onboarding/interview` returns a reply, `suggested_fields` and `turn = 1`; a second call without `interview_id` continues the same interview; `GET /interview/current` returns it.
- [ ] Manual check: `curl -N ...?stream=1` shows `token` events followed by one `done` event.
- [ ] Manual check: the profile is unchanged after a turn (`GET /onboarding/profile` before and after).
- [ ] Manual check: `turns` and `extracted_fields` are `v1:` ciphertext in Postgres.

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/onbd-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] `progress.md` updated
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report (left blank; the Implementer fills this in)
- Files created/modified (with one-line purpose each)
- Public interface as actually built (signatures/routes), including any deviations from Section 4 and why
- Commands run and real results (`make lint`, `make test` summary line, manual checks)
- Notes for the next engineer: how to call and extend this feature, pitfalls
- Known limitations and follow-ups
