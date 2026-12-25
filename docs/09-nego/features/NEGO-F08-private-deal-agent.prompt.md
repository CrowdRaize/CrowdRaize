# NEGO-F08: Private deal agent

Module: NEGO (Assisted Chat Mode / Negotiation)   Order: 8 of 13   Size: L
Depends on: NEGO-F06, NEGO-F07, NEGO-F03   Unlocks: NEGO-F15

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/nego-module.md` (assumptions NEGO-A1 …, rules, planned design) and the Implementation Reports of NEGO-F03, NEGO-F06, NEGO-F07, PLAT-F13/F14/F21 (AI client, task registry, FakeLLM, quota and budget hooks), PITCH-F03 (context file), PLAT-F15 (party channel). Reuse what they built; do not duplicate it. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All NEGO tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Build the private AI deal agent per party (FR5.1.2, BO-5, UIFR6.2–6.3): a LangGraph agent in the AI service that, from the shared room and that party's own private positions, produces an analysis of the terms, flags (deterministic plus model) and a suggested reply the party can insert and edit. Output goes only to that party; the other party's data never enters its prompt (SEC-3); the agent gives information, never investment advice (LI-11).

## 2. Context From Earlier Work
- NEGO-F06: `positions.for_party(deal, party)`; NEGO-F07: `run_checks(deal, party)`, `benchmarks.lookup/cached`, `FORBIDDEN_WORDING`; NEGO-F03: `deal.message` events (F02) and the party channel `room:{id}:party:{role}` with its authorizer (F02).
- PLAT-F14: task registry `packages/schemas/ai/tasks.v1.json`, prompts in `apps/ai/prompts/<id>/<version>.md`, schemas in `packages/schemas/<schema_id>.json`, `FakeLLM.script(task, [...])` and `FakeLLM.calls` (records system prompt and messages), `ai.label_fields(result)`, hooks `ai.register_pre_call/post_call`. PLAT-F13: `ai_client.post(path, json, user_id=..., task=...)`, `FakeAIClient`. PLAT-F21: `essential` budget class stays allowed at 100 % budget ("negotiation agents in open deals").
- PITCH-F03: `startups.get_context(startup_id)` returns the project context (JSON + Markdown). PLAT-F10: per-user AI throttle and daily token quota (NEGO-A12).
- If any of these is missing or named differently, adapt the call site and say so in your report; if something is missing entirely, stop and report.

## 3. Requirements
### Functional (FR5.1.2, BO-5, UIFR6.2–6.3, spec M5 item 3, module rules 4, 8, 9, 14)
1. **Models** (module-local entity `AgentRun` is added, see architecture): `AgentRun(deal, party, trigger ∈ on_demand|auto, status ∈ queued|running|succeeded|failed, error_code, focus text null (≤500), requested_by FK User, finished_at)`; `AgentOutput(BaseModel)`: `deal`, `party`, `run` FK (nullable: F10's `deadlock_note` rows have no run), `kind` ∈ analysis|flag|suggestion|deadlock_note, `content` jsonb, `status` ∈ shown|used|dismissed, `used_at`, `ai_generated` bool, `ai_model` text null, `ai_prompt_version` text null. **Neither model is registered in the Django admin** and no admin/export serializer exists (SEC-9). All reads go through `agent.outputs_for_party(deal, party)`.
2. **`POST /api/v1/deals/{id}/agent`** `{focus?}` — participant, deal `open` or `summary_pending` (else `409 deal_locked`). `focus` optional text ≤500. Rules: one run in flight per (deal, party) (a `queued`/`running` run younger than 120 s → `409 agent_busy`; older ones are marked `failed` with `error_code="timeout"`); at most `NEGO_AGENT_DAILY_MAX` (30) runs per party per UTC day across both triggers (`429 agent_daily_limit`, with `Retry-After` until 00:00 UTC); also the PLAT AI throttle scope. Creates an `AgentRun(trigger=on_demand)` and enqueues Celery task `deals.run_agent(run_id)`; responds `202 {"run_id", "status": "queued"}`.
3. **Automatic trigger** (spec: on each new opposing message, debounced): a handler for the event `deal.message` (F02) where `sender_kind` is founder or investor, for the **other** party only, when `NEGO_AGENT_AUTO_ENABLED` is true (default) and the deal is `open`/`summary_pending`: set Redis `deals:agentdebounce:{deal}:{party}` = `seq` (EX 60) and schedule `deals.auto_agent(deal_id, party, seq)` with `countdown=10`. When the task runs and the key no longer equals its `seq` it exits (a newer message rescheduled it). Auto runs stop after `NEGO_AGENT_AUTO_DAILY_MAX` (20) per party per day and skip while a run is in flight.
4. **Context builder** `agent.context.build(deal, party)` — **the privacy boundary**. It returns exactly:
   - `startup`: `{name, industry, stage, tagline, funding_ask_minor, currency}` and `context_excerpt` (the project context's summary text truncated to 6,000 chars);
   - `messages`: the last 50 shared messages `{seq, sender_kind, body}` (bodies cut at 1,000 chars; hidden messages become `"[removed]"`);
   - `terms`: `{key, value, state, version, founder_agreed, investor_agreed}`;
   - `own_positions`: `positions.for_party(deal, party)` only;
   - `previous_outputs`: this party's last 3 `suggestion` rows `{text, status}` only;
   - `deterministic_flags`: `run_checks(deal, party)`;
   - `benchmarks`: `benchmarks.lookup(stage, industry, BENCHMARK_TERMS ∩ present term keys)`;
   - `focus`.
   It must never read the other party's positions or outputs; add `assert_party_scoped(payload, deal, party)` that raises if any key or string from the other party's private rows is present (used in the builder before sending). The builder lives in one file with a comment stating the rule.
5. **AI service graph** `apps/ai/app/graphs/deal_agent.py` (LangGraph `StateGraph`), endpoint `POST /v1/deals/agent` (service JWT, aud `ai`) with body `{party, deal_context}` (the builder output) → `{output: {analysis, flags[], suggestion}, model, prompt_id, prompt_version, usage, ai_generated: true, advisory_scope: "information_only"}`. Nodes and edges: `prepare → generate → guard → (generate once more | finish)`.
   - `prepare`: validate with Pydantic; wrap messages, startup context, terms, positions, benchmarks, flags, previous outputs and focus each in a `<data source="…">` block (sources `deal_messages`, `startup_context`, `deal_terms`, `own_positions`, `benchmarks`, `rule_flags`, `previous_suggestions`, `user_focus`); if the estimated input exceeds 24,000 tokens drop the oldest messages first.
   - `generate`: one LLM gateway structured call, task `deal_agent`, prompt `deal_agent` version `v1`, schema `ai/deal_agent_output.v1`.
   - `guard`: scan `analysis`, every flag `reason` and `suggestion.text` against `RECOMMENDATION_PATTERNS` (regexes such as `\byou should (invest|back|fund|accept the deal)\b`, `\bI (recommend|advise)\b`, `\bworth investing\b`, `\bdo not invest\b`, `\binvest (more|less)\b`). One hit and no retry yet → go back to `generate` with a reminder message "Remove investment advice; give information only." Second hit → `sanitize`: drop the suggestion, replace `analysis` with "I can explain the terms, market data and risks, but I can't tell you whether or how much to invest.", keep flags that pass the scan.
   - `finish`: return output plus usage (sum of attempts).
   - Register in `packages/schemas/ai/tasks.v1.json`: `"deal_agent": {"tier": "chat", "budget_class": "essential", "advisory_scope": "information_only", "max_output_tokens": 1800, "streaming": false}`. Schema `deal_agent_output.v1`: `analysis` string ≤2,000; `flags` array ≤8 of `{term_key (term key enum or null), severity low|medium|high, reason ≤400}`; `suggestion` object or null `{text ≤1,500, rationale ≤300}`. Prompt file `apps/ai/prompts/deal_agent/v1.md`: role (private assistant of one named party, sees only the data blocks), tasks (a, b, c above), style (plain English, concise, neutral about the counterpart), the rule that the suggestion is a draft message the party edits and may contain only terms already visible to both sides **or the party's own limit as a negotiating stance only if the party wrote it in `focus`** (never volunteer limits), data-block rule and LI-11 rule.
6. **Task `deals.run_agent(run_id)`**: set `running`; build context; call the graph through the AI client (`ai_client.post("/v1/deals/agent", json, user_id=<requesting party user>, task="deal_agent")`) and then apply the same quota/budget bookkeeping `ai.structured` applies (NEGO-A12); validate `output` again in Core against `deal_agent_output.v1`; **merge** flags: deterministic flags first (`source "rule"`, `ai_generated false`), then model flags (`source "llm"`) skipping a model flag when a deterministic flag for the same `term_key` has equal or higher severity; cap at 10. Persist rows in one transaction: 1 `analysis`, N `flag`, 0–1 `suggestion` (content shapes: analysis `{text}`; flag `{term_key, severity, reason, source, rule_id?}`; suggestion `{text, rationale}`), model rows carry `ai_generated true`, `ai_model`, `ai_prompt_version` (`ai.label_fields`). Mark the run `succeeded`; after commit `rt.publish(f"room:{id}:party:{party}", "agent.output", {"run_id", "outputs": [...]})`.
   - AI failure (`ai_unavailable`, `ai_invalid_output`, budget pause): no rows, run `failed` with `error_code`, publish `agent.failed {run_id, code}` on the party channel only.
7. **`GET /api/v1/deals/{id}/agent/outputs?run_id=&kind=&status=&cursor=&limit=`** — the caller's own rows, newest first, PLAT cursor pagination. Item: `{id, run_id, kind, content, status, ai_generated, ai_model, ai_prompt_version, advisory_scope: "information_only", created_at, used_at}`. Header `Cache-Control: private, no-store`.
8. **`POST /api/v1/deals/{id}/agent/outputs/{output_id}/use`** → `200 {id, status: "used", text}` (only kind `suggestion`; other kinds → `409 output_not_actionable`; already `used` → same 200; `dismissed` → `409 illegal_transition`). Records `used_at`. It **never sends a message**; the client puts `text` in the composer (module rule 9). **`…/dismiss`** → `200 {id, status: "dismissed"}` for kinds `suggestion` and `flag` (`used` → `409 illegal_transition`). Both only for the caller's own rows (other party's id → 404).

### Business and validation rules
- Prompt for party X never contains party Y's positions, agent outputs or deadlock notes (module rule 4, SEC-3). The test inspects the FakeLLM's received system and user messages for a canary.
- Delivery only on the party channel; nothing about agent runs, counts or errors is published on the shared channel, in shared endpoints or in audit entries (SEC-9). No audit entry for runs or outputs.
- LI-11 (module rule 14): every output response has `advisory_scope: "information_only"`; the UI shows `texts.ai_info_disclaimer`; the system prompt carries the LI-11 rule through the task's `advisory_scope`; the guard node enforces it.
- Triggers and limits per module rule 8 and NEGO-A11; "Use" fills the composer only (rule 9).
- Untrusted content (chat, context file, focus) is always inside data blocks (PLAT-F14).

### Non-functional
- Run time p95 < 20 s with the real model; the HTTP call to start a run < 100 ms. Redis debounce keys expire on their own.
- Core never calls the Anthropic API directly.

### Out of scope
- The orchestrator's deadlock notes (F10 writes `deadlock_note` rows with this model); web panel (NEGO-F15).

## 4. Design
- **LangGraph with a guard loop** earns its keep as a small state machine: generate, check LI-11, retry once, sanitize. Rejected: a single prompt with "please do not recommend" and no check.
- **Builder-side `assert_party_scoped`** plus the AI service having no database makes the privacy rule enforceable in one place.
- **Deterministic flags merged in Core** keeps severity and rule ids reliable even when the model is down or wrong.
- **Run table and 202** because model calls take seconds and websockets already exist for delivery.

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant P as Party client
  participant C as Core
  participant W as Celery task
  participant A as AI service graph
  participant R as party channel
  P->>C: POST /deals/id/agent {focus}
  C-->>P: 202 {run_id}
  C->>W: run_agent
  W->>W: build context (own party only)
  W->>A: POST /v1/deals/agent
  A->>A: prepare, generate, guard
  A-->>W: analysis, flags, suggestion
  W->>W: merge rule flags, persist rows
  W->>R: agent.output
  R-->>P: outputs
```

```mermaid
flowchart LR
  PR[prepare] --> GE[generate]
  GE --> GU{guard: LI-11}
  GU -- clean --> FI[finish]
  GU -- hit, first time --> GE
  GU -- hit again --> SA[sanitize] --> FI
```

## 6. Implementation Steps
1. Core models, migration, `agent.context`, merge logic, repository `outputs_for_party`.
2. AI service: task registry entry, schema file, prompt file, graph, endpoint, fake responses for `FakeLLM`/`FakeAIClient`.
3. Celery tasks, debounced auto trigger, limits, endpoints (run, list, use, dismiss), party-channel publishing.
4. Serializers and OpenAPI examples (all error codes above).
5. Run `make lint`, `make test`, `make test-ai`; manual checks; update architecture, progress and Section 9.

## 7. Done when
- [ ] Migrations apply; `make lint`, `make test` and `make test-ai` pass (no new tests required).
- [ ] Manual check (fake mode): `POST /deals/{id}/agent` as the investor → 202; within seconds `GET /agent/outputs` lists one `analysis`, the deterministic flags (e.g. NEGO-C01 for equity 35% at MVP, only on the founder's side) and a `suggestion`, all with `advisory_scope: "information_only"`; the founder's `GET /agent/outputs` shows only the founder's rows.
- [ ] Manual check: a WS client on `room:{id}:party:investor` gets `agent.output`; the founder's party channel and the shared channel get nothing; the founder token on the investor party channel is refused (4403).
- [ ] Manual check: `use` on the suggestion → 200 with `text` and no new message in the room; `use` twice → 200; `dismiss` after `use` → 409; `use` on a flag → 409 `output_not_actionable`; the other party's output id → 404.
- [ ] Manual check: second `POST /agent` while one is running → 409 `agent_busy`; after 30 runs in a day → 429 `agent_daily_limit`; deal in `agreed` → 409 `deal_locked`.
- [ ] Manual check: send a message as the founder; after ~10 s (debounce) the investor gets an automatic run, and three messages in 5 s produce one run; the sender gets none.
- [ ] Privacy check in `manage.py shell`: set the investor position `pre_money_valuation` max 7,654,321 USD; run the founder's agent; inspect `FakeLLM.calls[-1]` and confirm the number 7654321 (and "7,654,321") does not occur in any system or user message; run the investor's agent and confirm it does occur.
- [ ] Guard check: script the FakeLLM to answer "You should invest in this startup." twice → the stored analysis is the fixed safe sentence and no suggestion row exists; once then clean → a clean output is stored.
- [ ] AI failure: script `ai_unavailable` → run `failed`, `agent.failed` on the party channel, no rows. The AI-service request logs contain no message bodies or positions.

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
