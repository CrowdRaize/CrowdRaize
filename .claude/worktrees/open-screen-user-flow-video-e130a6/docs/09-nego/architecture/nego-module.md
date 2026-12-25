# NEGO module architecture (living document)

The Implementer updates this file after every feature: change the feature's node from `⬜ planned` to `✅ built`, add components, edges and data that really exist, and correct anything that differs from the plan. NEGO-F14, F15 and F16 (web deal room, agent panel, summary review) are built by the frontend engineer (A-31) and are shown for context only.

## Test pattern for this module

NEGO feature files do **not** ask for new automated tests (A-33). Each feature ends with a short "Done when" checklist (Section 7): the code is built as specified, migrations apply, `make lint` passes, the existing suite (`make test`) stays green, and a few manual checks work. After the last backend feature (NEGO-F13) the Implementer receives `tests/README.md`, which writes and runs the tests for all NEGO features together. Then `nego.module.prompt.md` runs the pipeline checks.

## Rules from spec v1.5 that shape this module

| Rule | What it means here |
|---|---|
| SEC-3 private-agent isolation | Positions and agent outputs are party-owned rows. They never appear in shared endpoints, in the shared channel `room:{id}`, in the other party's AI prompts, in logs or in the audit log. The tests plant a canary number in one party's position and search every shared payload and the other party's FakeLLM prompts for it. |
| SEC-9 admins never see private data | No admin endpoint, Django admin registration or export covers `PrivatePosition` or `AgentOutput`. `deals.hide_message` and `deals.message_for_report` touch shared messages only. |
| LI-11 information only | Agent output explains terms, market data and risks and drafts messages the party edits. It never tells an investor whether or how much to invest. Tasks `deal_agent`, `deal_summary_extract` and `deal_review` carry `advisory_scope = information_only`; responses carry `advisory_scope: "information_only"` and `ai_generated: true`; the UI shows `texts.ai_info_disclaimer` from `GET /api/v1/config`. |
| Overlap check, no numbers (v1.4 `[US]`, A-29) | The orchestrator tells both parties only "your positions overlap on <term>, keep negotiating" or "no overlap on <term>". It never proposes or reveals a value computed from limits. |
| Template-defined terms (LI-10, `template_only`) | In `template_only` mode the terms panel offers only terms the matching template can hold; the final review flags any agreed term outside that set. |
| US market, USD only (A-05, A-15) | Currency term accepts `USD` only. Governing law is a US state code. |
| Platform fee (D-35, A-09, A-19) | The deal summary shows the investor 1% on top of each payment and the founder 1% deducted from each release, with exact amounts, using `settings.get("platform_fee_investor_pct")` and `settings.get("platform_fee_founder_pct")`. |
| Messages immutable (spec M5) | No edit or delete of a message. Admin moderation only hides it (`moderation_hidden_at`). |

## Module assumptions (NEGO-A1 …)

They fill gaps in the spec or in other modules' plans and are local to NEGO (not in `00-overview.md`).

| ID | Assumption | Why |
|---|---|---|
| NEGO-A1 | The Django app is `crowdraise.deals` (the implementer layout name). `module.md` mentions `negotiation/checks.py`; the file is `crowdraise/deals/checks.py`. | Layout in `02-implementer-instructions.md` §4. |
| NEGO-A2 | `GET /deals/{id}/messages` pages by `seq`, not by PLAT cursor: no param → latest `limit` (default and max 200) ascending; `after_seq=N` → next `limit` after N; `before_seq=N` → the `limit` before N. Response `{results, latest_seq, has_more_before}`. `seq` is gap-free per deal, so a cursor adds nothing. | OQ-FE-61 default plus module rule 3. |
| NEGO-A3 | NEGO-F02 depends on PLAT-F05 in the plan, but message sends dedupe on `(deal, sender, client_id)` with a DB unique constraint, which also covers WebSocket retries. `Idempotency-Key` is not required or read on message endpoints. | Retry safety for both REST and WS. |
| NEGO-A4 | Term value types beyond §8.5.4: `board_seat`, `information_rights`, `pro_rata_rights` are booleans; `liquidation_preference` is a decimal multiple 0–10 (2 dp); `vesting` is free text ≤500; `governing_law` is a two-letter US state or DC code; `cooling_off_days` is an integer 0–90; `other_terms` is up to 20 strings ≤500 chars (not allowed in `template_only` mode, it has no placeholder). | OQ-FE-62 defaults; gaps in §8.5.4. |
| NEGO-A5 | Realising module rule 10: `POST /summary` returns `422 summary_invalid` only when required terms are missing or not confirmed (nothing to summarise). Invariant breaks (sums, currency, funding mode vs phases) and template-set violations are stored as blocking `high` review findings (NEGO-F13) and make `confirm` return `422 summary_invalid`; the parties see them and keep negotiating. Conditional requirement added: `funding_phases` when `funding_mode = phased`. | The parties need to see what is wrong, not an empty error. |
| NEGO-A6 | An "exchange" for deadlock purposes (`NEGO_DEADLOCK_EXCHANGES = 6`) is one founder or investor message that the orchestrator extraction maps to the term (orchestrator and system messages never count). The 48 h clock (`NEGO_DEADLOCK_HOURS`) starts when the term first becomes `under_discussion`. A value change or confirmation resets counters and closes the episode. | Spec leaves "exchange" open. |
| NEGO-A7 | Deadlock episodes are stored in `DealDeadlockEpisode`. Each episode produces at most one nudge ("set private positions to check for overlap") and at most one overlap result, so repeated limit changes cannot be used to probe the other party's limit. | Overlap results leak one bit; limit it. |
| NEGO-A8 | While a deal is `summary_pending` the orchestrator extraction is paused. Any human term change supersedes the draft summary, resets both confirmations and returns the deal to `open`. Terms, positions and agent runs are locked (`409 deal_locked`) once the deal is `agreed`, `contracting`, `contracted` or `abandoned`; messages stay open except when `abandoned`. | "Anything that changes resets confirmations" (spec M5.8). |
| NEGO-A9 | Status changes owned by other modules go through NEGO services: `deals.mark_contracting(deal, contract_id)` (CNTR-F01), `deals.mark_contracted(deal)` (CNTR, first time the contract is ACTIVE), `deals.reopen_for_changes(deal, actor, reason)` (LEGAL request-changes), `deals.register_abandon_guard(fn)` (CNTR blocks abandon once the contract is past DRAFT). If CNTR or LEGAL were built with other names, adapt and report. | CNTR/LEGAL plans only say "deal status → contracting". |
| NEGO-A10 | Presence for offline notifications: the gateway writes Redis key `rt:presence:{channel}:{user_id}` (TTL 60 s, refreshed on each pong) for room sockets (NEGO-F03). NEGO-F02 reads it. A recipient with no key gets at most one `deal.message` notification per deal per 10 minutes. | Spec: notify when no open socket in 60 s. |
| NEGO-A11 | Agent limits: 30 runs per party per UTC day (`NEGO_AGENT_DAILY_MAX`), of which automatic runs may use 20 (`NEGO_AGENT_AUTO_DAILY_MAX`); one run in flight per party; automatic runs debounced 10 s. No per-user auto-run toggle; `NEGO_AGENT_AUTO_ENABLED` is a deployment switch. | Spec says SHOULD, debounced. |
| NEGO-A12 | Core speaks to the LangGraph agent through the AI client `post("/v1/deals/agent")`. After the call Core applies the same AI quota and budget bookkeeping that `ai.structured` applies (use the helper PLAT-F14/F21 exposes; if none is public, call `ai_quota.check/charge` and the registered post-call hooks and note it in the report). | PLAT-F14 only wraps `/v1/llm/*`. |
| NEGO-A13 | `deal.created` notifies the founder; `deal.message` the offline recipient; `deal.summary_ready` both parties; `deal.summary_confirmed` both parties when both have confirmed. A single party's confirmation sends only the WS event `summary.updated`. No new catalogue entries are added to PLAT. | Catalogue mirrors spec §11. |
| NEGO-A14 | `deals.message_for_report(user, message_id)` and `deals.restore_message(message, actor, reason)` are provided for ADMN-F04/F05 (reports and appeals). If ADMN was written with other names, ADMN adapts. | ADMN plan lists `deals.hide_message` only. |
| NEGO-A15 | The WS type `deal.updated` (status changes) and `message.hidden`, `agent.failed` are added to the module list of WS types so clients do not need to poll. | Needed by FE; additive. |
| NEGO-A16 | Proposing or changing a term does not count as agreeing to it; each party must call agree on the current version. | Keeps "both agree on the same version" literal. |
| NEGO-A17 | Module-local entities added: `AgentRun` (F08, bookkeeping for runs and limits) and `DealDeadlockEpisode` (F10). `AgentOutput.run` is nullable (deadlock notes). | Needed for limits and one-check-per-episode. |

## Assumptions about other modules (not final when these prompts were written)

AUTH, ONBD, PITCH, POC and MATCH prompts exist; ADVS and MENT were written in parallel. NEGO relies on the names in their `module.md` §8. If a module was built with different names, adapt the call sites and record the difference in your Implementation Report; do not change another module's code to fit NEGO unless a NEGO feature file says so. If something NEGO needs does not exist at all, stop and report.

| NEGO uses | Expected from | Used by |
|---|---|---|
| `JWTAuthentication`, `IsActiveUser`, `HasRole(*roles)`, `get_object_for_user` | AUTH-F04 | all REST features |
| Gateway `WS /ws/{channel}`, `rt.publish(channel, type, data)`, `rt.register_authorizer(prefix, fn)`, gateway `register_client_handler(type, fn)`, `/internal/rt/authorize` with `tv` | PLAT-F15, AUTH-F08 | F02, F03 |
| `ServiceJWTAuthentication` for `/internal/*` (issuer `realtime`) | PLAT-F13 | F03 |
| `events.emit`, `@events.subscribe`, `jobs`, Celery | PLAT-F07/F08 | F02, F08–F10, F12 |
| `notify(user_id, event_type, payload, dedupe_key)` with catalogue entries `deal.created`, `deal.message`, `deal.summary_ready`, `deal.summary_confirmed` | PLAT-F16 | F01, F02, F12 |
| `audit.record(actor, action, target_type, target_id, data)` | PLAT-F06 | all |
| `settings.get(key)` incl. `LEGAL_DRAFTING_MODE`, `platform_fee_investor_pct`, `platform_fee_founder_pct` | PLAT-F20 | F04, F12 |
| `ai.structured(task, prompt_id, prompt_version, schema_id, *, user, input, data_blocks)`, `ai.label_fields`, AI client `post(path, json, user_id, task)`, task registry `packages/schemas/ai/tasks.v1.json`, `FakeLLM`, `FakeAIClient` | PLAT-F13/F14 | F07–F09, F12, F13 |
| `startups.visible_to(user)`, `Startup` fields (`owner`, `name`, `industry`, `stage`, `status`, `moderation_state`), `startups.get_context(startup_id)` | PITCH-F01/F03/F08 | F01, F07, F08 |
| `matching.register_engagement_provider(fn)` (stub seam in `crowdraise.matching` until MATCH is built; provider returns `contracted`/`abandoned`/`none`) | MATCH-F04 | F01 |
| `advisory.register_access_rule(fn)` (stub seam in `crowdraise.advisory` until ADVS is built; `rag.answer` is not stubbed, F07 degrades to `source none`; investor DD access when the investor has a deal), AI endpoint `POST /v1/rag/answer` with `{collections, question, history, mode, threshold}` returning `{answer, route, confidence, citations}` | ADVS-F03/F04 | F01, F07 |
| `legal.template_terms(instrument)` (optional until LEGAL exists; falls back to `DEFAULT_TEMPLATE_TERMS`) | LEGAL-F02 | F04, F13 |
| Consumers of NEGO: `deal.agreed`, `deal.abandoned`, `deals.confirmed_summary`, `deals.mark_contracting/mark_contracted/reopen_for_changes`, `deals.hide_message`, `deals.message_for_report` | CNTR-F01/F06, LEGAL-F01, ADMN-F04/F05, ASST | — |

## Deviations from `module.md` (by design)

- Module rule 10 is realised as described in NEGO-A5 (findings block confirmation; creation fails only on missing required terms).
- `GET /deals/{id}/terms/allowed?instrument=` is added (OQ-FE-90 default).
- `POST /deals/{id}/read {seq}` is added next to the WS `read` event so mobile and HTTP clients can mark messages read.
- `GET /deals` also returns counterpart, startup, last message preview, unread count and `contract_id` (OQ-FE-60 default).
- `DELETE /deals/{id}/terms/{key}?base_version=` is added so parties can remove a term the final review flags.
- `module.md` F10 and the user story said the orchestrator "proposes a compromise"; they were changed to the v1.5 overlap-only wording (rule 15).

## Component diagrams

Room, terms and term sheet:

```mermaid
flowchart TB
  EARLIER[Earlier modules: PLAT rt/events/notify, AUTH, PITCH, MATCH, ADVS]
  F01[F01 Deal lifecycle ✅ built]
  F02[F02 Messages + room authorizer ✅ built]
  F03[F03 WS handlers, gap-fill, presence ✅ built]
  F04[F04 Terms panel ✅ built]
  F05[F05 Term agree ✅ built]
  F06[F06 Private positions ✅ built]
  F11[F11 Live term sheet ✅]
  WEB[F14-F16 web, frontend engineer]
  EARLIER --> F01 --> F02 --> F03
  F02 --> F04 --> F05 --> F11
  F04 --> F06
  WEB -.REST + WS.-> F03
```

AI, orchestrator and summary:

```mermaid
flowchart TB
  F04[F04 Terms] --> F07[F07 Checks + benchmarks ✅ built]
  F06[F06 Positions] --> F08[F08 Private deal agent ✅]
  F07 --> F08
  F08 --> AI[AI service: deal agent graph]
  F05[F05 Agree] --> F09[F09 Orchestrator extraction ✅]
  F09 --> F10[F10 Deadlock + overlap ✅]
  F06 --> F10
  F09 --> F12[F12 Summary + confirmation ✅]
  F11[F11 Term sheet] --> F12
  F12 --> F13[F13 Final review ✅]
  F12 --> CNTR[CNTR-F01 via deal.agreed]
```

## Data model (planned)

```mermaid
erDiagram
  DEAL ||--o{ DEAL_MESSAGE : "contains"
  DEAL ||--o{ TERM : "tracks"
  DEAL ||--o{ PRIVATE_POSITION : "private per party"
  DEAL ||--o{ AGENT_OUTPUT : "private per party"
  DEAL ||--o{ DEAL_SUMMARY : "versions"
  DEAL ||--o{ DEADLOCK_EPISODE : "per term"
  DEAL {
    uuid id PK
    uuid startup_id FK
    uuid founder_id FK
    uuid investor_id FK
    string status
    int version
    int last_message_seq
    int founder_last_read_seq
    int investor_last_read_seq
    int extracted_up_to_seq
    uuid contract_id
  }
  TERM {
    uuid id PK
    uuid deal_id FK
    string key
    jsonb value
    string state
    int version
    int founder_agreed_version
    int investor_agreed_version
    int discussion_count
  }
  PRIVATE_POSITION {
    uuid id PK
    uuid deal_id FK
    string party
    string term_key
    decimal limit_value
    string direction
  }
```

## Public interface summary (update as built)

| Feature | Exposes |
|---|---|
| F01 | `Deal`, `POST/GET /deals`, `GET /deals/{id}`, `POST /deals/{id}/abandon`, `deals.for_participant`, `deals.party_of`, `deals.mark_contracting/mark_contracted/reopen_for_changes`, `deals.register_abandon_guard`, MATCH provider and ADVS access rule, events `deal.created`, `deal.abandoned` |
| F02 | `DealMessage`, `GET/POST /deals/{id}/messages`, `deals.send_message`, `deals.post_system_message`, `deals.hide_message`, `deals.restore_message`, `deals.message_for_report`, `room:` authorizer, notification `deal.message` |
| F03 | gateway handlers `message.send`, `typing`, `read`; `sync.required`; `POST /deals/{id}/read`; `/internal/deals/...` endpoints; presence keys |
| F04 | `Term`, `GET/POST /deals/{id}/terms`, `GET /deals/{id}/terms/allowed`, `deals.terms.validate_value`, `DEFAULT_TEMPLATE_TERMS`, `TERM_SPECS` |
| F05 | `POST /deals/{id}/terms/{key}/agree` |
| F06 | `PrivatePosition`, `GET/PUT /deals/{id}/positions` |
| F07 | `deals.checks.run_checks`, `deals.benchmarks.lookup/cached` |
| F08 | `AgentOutput`, `POST /deals/{id}/agent`, `GET /deals/{id}/agent/outputs`, use/dismiss, AI `POST /v1/deals/agent`, WS `agent.output` |
| F09 | task `deals.extract_terms` (`deals.extract`), `term_service.upsert_from_orchestrator` and `count_mentions`, AI task `orchestrator_extract` with schema `ai/term_candidates.v1`, event `deal.terms_discussed`, `Deal.extracted_up_to_seq`, counters on `Term` |
| F10 | `DealDeadlockEpisode`, `deals.deadlock` (`compute_overlap`, `evaluate`, `scan`), tasks `deals.evaluate_deadlocks` and `deals.scan_deadlocks` (beat, 15 min), private `deadlock_note` outputs, WS `orchestrator.proposal` |
| F11 | `GET /deals/{id}/termsheet`, `deals.termsheet.build`, `deals.required` (`required_keys`, `missing_required`), `deals.format.format_money`, `terms.US_STATE_NAMES`, WS `termsheet.updated` |
| F12 | `DealSummary`, `deals.summary` (`create`, `confirm`, `request_changes`, `register_review_hooks`, `compute_fees`), `POST/GET /deals/{id}/summary`, `/summary/{version}/confirm`, `/request-changes`, `deals.confirmed_summary`, `deals.summary_for`, AI task `deal_summary_extract`, events `deal.summary_ready`, `deal.summary_confirmed`, `deal.agreed`, WS `summary.updated` |
| F13 | `deals.review` (`deterministic` NEGO-R01..R10, `run_llm`, `sort_findings`), task `deals.review_llm`, AI task `deal_review` with schema `ai/deal_review_findings.v1`, `review_findings`, confirm gate |
