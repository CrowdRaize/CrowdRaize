# NEGO: Negotiation Room (module 09)

> Written from the code in `apps/core/crowdraise/deals/` and `apps/ai/app/graphs/deal_agent.py`, plus `docs/09-nego/`. Anything not read in code is marked **(unverified)**. No tests were run for this README.

## 1. Overview

NEGO is where a founder and an investor negotiate one deal. It gives them a shared chat room, a shared terms panel, a private AI agent each, a neutral orchestrator that turns chat into terms, and a final summary that both confirm. When both confirm, the deal becomes `agreed` and the contract modules take over.

**Django app:** `crowdraise.deals` (not `negotiation`; assumption NEGO-A1). **AI part:** the LangGraph deal agent in `apps/ai`. **Real-time:** room channel `room:{deal_id}` through the gateway in `apps/realtime`.

What this module guarantees:

| Rule | Where it shows |
|---|---|
| SEC-3: private positions and agent output never reach the other party | `PrivatePosition` and `AgentOutput` are per-party rows; shared endpoints and `room:{id}` never carry them |
| Overlap check returns one bit, never a number | `deadlock.compute_overlap` |
| LI-11: information only, no investment advice | agent guard regexes in `deals/constants.py` and the AI graph |
| Messages are immutable | only `moderation_hidden_at` can hide one |

## 2. Project status

From `docs/09-nego/progress.md`:

| Feature | What | Status |
|---|---|---|
| F01 | Deal lifecycle and entry points | built |
| F02 | Messages and history | built |
| F03 | Real-time room (typing, read, presence) | built |
| F04 | Shared terms panel | built |
| F05 | Term confirmation | built |
| F06 | Private positions | built |
| F07 | Deterministic term checks and benchmarks | built |
| F08 | Private deal agent | built |
| F09 | Orchestrator term extraction | built |
| F10 | Deadlock detection and overlap check | built |
| F11 | Live term sheet | built |
| F12 | Summary and confirmation | built |
| F13 | Final review | built |
| F14–F16 | Web deal room, agent panel, summary review | frontend engineer, not tracked here |

**Not finished:**

- Only a compact subset of `tests/README.md` was written. Reported result: 83 core tests and 78 AI tests passing (taken from progress.md, **not re-run here**). Not written: WebSocket and gateway tests (T24–T32), benchmarks (T59), agent limits and debounce (T61–T63), static admin scan (T50), the fee fuzz test and the curl smoke run.
- The `nego.module.prompt.md` pipeline checks are not done.
- Stubs: `matching` and `advisory` are only registry seams (see section 3), so investor-access and engagement rules from MATCH and ADVS are not real yet.
- CNTR, LEGAL and ADMN do not exist. Hooks they must call are listed in section 9.

## 3. System architecture

### 3.1 High-level architecture

```mermaid
flowchart TB
  subgraph Clients
    WEB[Web deal room - FE]
  end
  subgraph Gateway[apps/realtime - FastAPI]
    WS[WS /ws/room:deal_id]
  end
  subgraph Core[apps/core - Django + DRF]
    API[REST /api/v1/deals/...]
    INT[Internal /internal/deals/id/ws-event, sync]
    SVC[services, messages, room]
    TERMS[term_service, terms, termsheet]
    POS[positions, deadlock]
    AG[agent, auto]
    EX[extract - orchestrator]
    SUM[summary, review]
    ST[status.transition]
    OUT[(Outbox events)]
  end
  subgraph Workers[Celery]
    T1[run_agent, auto_agent]
    T2[extract_terms]
    T3[evaluate/scan_deadlocks]
    T4[review_llm]
  end
  AI[apps/ai - LLM gateway + LangGraph deal agent]
  PG[(Postgres)]
  RD[(Redis: presence, typing, debounce, rate limit)]
  WEB -->|REST| API
  WEB <-->|WS| WS
  WS -->|service JWT issuer realtime| INT
  API --> SVC & TERMS & POS & AG & SUM
  INT --> SVC
  SVC --> PG
  TERMS --> PG
  SVC -->|events.emit| OUT
  OUT -->|subscribers| T1 & T2 & T3
  T1 --> AG --> AI
  T2 --> EX --> AI
  T4 --> SUM
  SUM --> ST
  ST -->|rt.publish deal.updated| WS
  SVC --> RD
```

### 3.2 Layers

| Layer | Files (in `deals/`) | Job |
|---|---|---|
| API | `api/views.py`, `api/urls.py`, `api/internal.py` | DRF views (all `IsActiveUser`); internal views for the gateway only (service JWT, issuer `realtime`) |
| Status | `status.py` | the one place a deal changes status (row lock, table check, `version` bump, `deal.updated` publish) |
| Room | `services.py`, `messages.py`, `room.py`, `ratelimit.py` | deals, messages (gap-free `seq`, dedupe by `client_id`), typing, read pointers, 20 msgs / 10 s limit |
| Terms | `terms.py`, `term_service.py`, `required.py`, `termsheet.py`, `checks.py`, `benchmarks.py` | term catalogue and validation, versioned terms, agree, required-term rules, live term sheet, deterministic checks, market benchmarks |
| Private side | `positions.py`, `agent/`, `auto.py`, `deadlock.py` | private limits, private agent runs, auto trigger, deadlock episodes and overlap bit |
| Orchestrator | `extract.py` | reads new shared messages and proposes terms |
| Summary | `summary.py`, `review.py` | draft summary with fee maths, two confirmations, final review findings |
| Glue | `events.py`, `tasks.py`, `apps.py` | outbox subscribers and Celery tasks |

### 3.3 Data model

```mermaid
erDiagram
  DEAL ||--o{ DEAL_MESSAGE : contains
  DEAL ||--o{ TERM : tracks
  DEAL ||--o{ PRIVATE_POSITION : "private per party"
  DEAL ||--o{ AGENT_RUN : has
  DEAL ||--o{ AGENT_OUTPUT : "private per party"
  AGENT_RUN ||--o{ AGENT_OUTPUT : produces
  DEAL ||--o{ DEADLOCK_EPISODE : "per term"
  DEAL ||--o{ DEAL_SUMMARY : versions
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
  DEAL_MESSAGE {
    int seq
    string sender_kind
    uuid client_id
    datetime moderation_hidden_at
  }
  TERM {
    string key
    jsonb value
    string state
    int version
    int founder_agreed_version
    int investor_agreed_version
    int discussion_count
    datetime discussion_started_at
  }
  PRIVATE_POSITION {
    string party
    string term_key
    decimal limit_value
    string direction
  }
  AGENT_RUN {
    string party
    string trigger
    string status
  }
  AGENT_OUTPUT {
    string party
    string kind
    string status
  }
```

(`DEAL_SUMMARY` fields: status draft/confirmed/superseded, review status, `founder_confirmed_at`, `investor_confirmed_at`, `source_hash`, `review_findings`. Seen in `models.py`; not every column is shown.)

One deal per (startup, investor). `create_or_get` returns the existing deal of any status.

## 4. Request lifecycles

### 4.1 Deal status machine

`status.ALLOWED` is the whole table. Every change goes through `transition`.

```mermaid
stateDiagram-v2
  [*] --> open: investor opens deal on a published startup
  open --> summary_pending: summary created
  summary_pending --> open: term changed or changes requested
  summary_pending --> agreed: both confirm
  agreed --> contracting: deals.mark_contracting (CNTR)
  agreed --> open: reopen
  contracting --> contracted: deals.mark_contracted (CNTR)
  contracting --> open: reopen (LEGAL)
  open --> abandoned
  summary_pending --> abandoned
  agreed --> abandoned
  contracting --> abandoned
  contracted --> [*]
  abandoned --> [*]
```

Once `agreed` or later, terms, positions and agent runs return `409 deal_locked` (NEGO-A8). Illegal moves return `409 illegal_transition`.

### 4.2 Sending a message

```mermaid
sequenceDiagram
  participant U as Party (web)
  participant API as Core API or WS gateway
  participant DB as Postgres
  participant O as Outbox
  participant R as Room room:deal_id
  U->>API: POST /deals/id/messages {body, client_id}
  API->>API: rate limit 20 per 10 s (Redis, fails open)
  API->>DB: insert with next seq (unique deal+sender+client_id)
  API->>O: emit deal.message
  API->>R: rt.publish message
  O-->>API: subscribers: trigger_agent, trigger_extraction
  Note over API: offline recipient gets at most one notification per 10 min (NEGO-A3/A10)
```

A resend with the same `client_id` returns the stored message, which is how WebSocket and REST retries stay safe. History pages by `seq`, not by cursor (NEGO-A2). Typing is throttled to one event per 3 s and never stored.

### 4.3 Terms: propose, agree

```mermaid
sequenceDiagram
  participant A as Party A
  participant S as term_service
  participant DB as Postgres
  participant B as Party B
  A->>S: POST /terms {key, value, base_version}
  S->>S: validate by catalogue, check template_only set
  S->>DB: create or bump version, reset both agreed versions
  S-->>B: term.updated on room
  B->>S: POST /terms/key/agree {version}
  S->>DB: investor_agreed_version = version
  A->>S: POST /terms/key/agree {version}
  S->>DB: both equal current version, state = confirmed
```

A stale `base_version` is a conflict. Agreeing is separate from proposing (NEGO-A16). Any change resets agreement. `DELETE /terms/{key}` lets a party remove a term.

### 4.4 Orchestrator extraction

```mermaid
sequenceDiagram
  participant M as deal.message event
  participant X as extract.on_message
  participant T as extract_terms task
  participant AI as AI service
  participant TS as term_service
  M->>X: human message on an open deal
  X->>X: Redis key, one task per 5 s window
  X->>T: schedule after 5 s
  T->>AI: new + context messages, offered term keys
  AI-->>T: candidate terms with confidence
  T->>T: drop below NEGO_EXTRACT_MIN_CONFIDENCE (0.7)
  T->>TS: upsert_from_orchestrator, count mentions
  T->>T: post orchestrator note
  Note over T: failure retries after 30 s, 120 s, 600 s then stops
```

Skipped when the deal is not `open`. A per-deal lock keeps one extraction at a time. Orchestrator and system messages never count as exchanges (NEGO-A6).

### 4.5 Private agent

```mermaid
sequenceDiagram
  participant P as Party
  participant C as Core agent.request_run
  participant W as Celery run_agent
  participant AI as AI deal agent graph
  P->>C: POST /agent (or auto after opposing message)
  C->>C: lock deal, check limits, one run in flight
  C->>W: queue AgentRun
  W->>AI: own positions + shared state only
  AI-->>W: analysis, flags, suggestion
  W->>W: merge with deterministic checks (F07)
  W->>C: store AgentOutput for this party, push on private channel
```

Inside the AI graph (`deal_agent.py`): `prepare → generate → guard → (finish | generate again | sanitize) → finish`. If the output matches a recommendation pattern (for example "you should invest"), it is regenerated once; a second hit drops the offending flags and replaces the analysis with a safe text. Outputs are marked `ai_generated` and information-only.

Limits: 30 runs per party per UTC day, 20 of them automatic, one in flight (NEGO-A11, settings `NEGO_AGENT_DAILY_MAX`, `NEGO_AGENT_AUTO_DAILY_MAX`, `NEGO_AGENT_AUTO_ENABLED`). The automatic run is debounced **10 s** in code (`auto.DEBOUNCE_SECONDS`), latest message wins.

### 4.6 Deadlock and overlap check

```mermaid
flowchart TD
  A[Term under_discussion] --> B{6 exchanges or 48 h?}
  B -- no --> A
  B -- yes --> C[Open episode, once per term]
  C --> D{Both parties set a private position?}
  D -- yes --> E[compute_overlap]
  E -->|overlap| F["Shared note: positions overlap on TERM, keep negotiating"]
  E -->|no overlap| G["Shared note: no overlap on TERM"]
  D -- no --> H["Nudge: set private positions to check overlap"]
  F --> I[Episode closed when term confirmed, value changed or removed]
  G --> I
  H --> I
```

Triggered by the `deal.terms_discussed` event and by a beat scan every 15 minutes. At most one nudge and one overlap result per episode, so repeated limit changes cannot probe the other side (NEGO-A7). The audit log does not carry the bit.

### 4.7 Summary, review and confirmation

```mermaid
sequenceDiagram
  participant F as Founder
  participant I as Investor
  participant S as summary.create
  participant R as review
  participant ST as status
  F->>S: POST /summary
  S->>S: required terms confirmed? else 422 summary_invalid
  S->>S: compute fees, optional AI fill, insert draft v(n), deal summary_pending
  S->>R: deterministic review now, LLM review async (60 s limit)
  R-->>S: findings, high ones are blocking
  F->>S: POST /summary/n/confirm
  I->>S: POST /summary/n/confirm
  S->>ST: both confirmed, transition to agreed
  S->>S: audit, emit deal.summary_confirmed and deal.agreed, notify both
```

Rules from code: at most a fixed number of summaries per day per deal (`MAX_PER_DAY`, value not checked here **(unverified)**); same terms give the same draft (`source_hash`); confirm returns `409 review_pending` while the review runs and `422 summary_invalid` while blocking findings exist; any human term change supersedes the draft and returns the deal to `open`; `request-changes` also goes back to `open`. The summary shows the 1% investor and 1% founder platform fee from settings with exact amounts.

## 5. API surface

All under `/api/v1/`, authenticated, active users only. A non-participant gets `404`.

| Endpoint | Purpose |
|---|---|
| `GET, POST /deals` | list mine (with counterpart, last message, unread), open a deal |
| `GET /deals/{id}` | one deal |
| `POST /deals/{id}/abandon` | walk away, reason stored, note posted to room |
| `GET, POST /deals/{id}/messages` | history by `seq` (`after_seq`, `before_seq`), send |
| `POST /deals/{id}/read` | read pointer |
| `GET, POST /deals/{id}/terms`, `GET /terms/allowed`, `DELETE /terms/{key}`, `POST /terms/{key}/agree` | shared terms |
| `GET /deals/{id}/termsheet` | live term sheet |
| `GET, PUT /deals/{id}/positions` | **own** private limits only |
| `POST /deals/{id}/agent`, `GET /agent/outputs`, `POST /agent/outputs/{oid}/use` and `/dismiss` | own private agent; AI-throttled |
| `GET, POST /deals/{id}/summary`, `POST /summary/{v}/confirm`, `/request-changes` | summary |
| Internal: `POST /internal/deals/{id}/ws-event`, `/sync` | gateway only (`message.send`, `typing`, `read`) |

## 6. Events and background work

| Event or task | Consumer |
|---|---|
| `deal.message` | `trigger_agent` (other party's agent), `trigger_extraction` |
| `deal.abandoned` | posts one abandoned note |
| `deal.terms_discussed` | `evaluate_deadlocks` |
| `deal.agreed`, `deal.summary_confirmed` | emitted for CNTR and others (no consumer in this repo yet) |
| Celery | `deals.run_agent`, `auto_agent`, `extract_terms`, `evaluate_deadlocks`, `scan_deadlocks` (beat, 15 min), `review_llm` |

Notifications: `deal.created` (founder), `deal.message` (offline recipient), `deal.summary_ready` and `deal.summary_confirmed` (both).

## 7. Concept guide

- **Party:** `founder` or `investor`, taken from the deal row, never from the request.
- **seq:** a gap-free message number per deal. Clients fill gaps with `after_seq`.
- **Term version:** each change bumps it; agreeing means "I accept this exact version".
- **Required terms:** `required.py` decides what a summary needs (instrument-specific plus cooling-off days, governing law, currency, funding mode, milestones; `funding_phases` when phased).
- **Overlap vs number:** the system may say "overlap" or "no overlap", never a value.
- **template_only mode:** only terms the contract template can hold are offered; the final review flags others.

## 8. Running and checking

```bash
make test          # whole suite; deals tests in apps/core/crowdraise/deals/tests
```

Tests named in progress.md: `test_core_flow`, `test_privacy`, `test_pipeline` (core) and `test_deal_agent_graph` (AI). I did not run them.

## 9. Gaps and caveats

- **Hooks other modules must call (from the NEGO architecture doc, not wired yet):** `deals.mark_contracting`, `deals.mark_contracted`, `deals.reopen_for_changes`, `deals.register_abandon_guard`, `deals.hide_message`, `deals.message_for_report`, `deals.restore_message`. Whether each exists with exactly these names was not checked **(unverified)**.
- Gateway presence key `rt:presence:{channel}:{user_id}` (60 s TTL) is documented; the gateway side was not read for this README **(unverified)**.
- ADVS rag answers are not stubbed; the agent degrades to "no source" until ADVS exists (per architecture doc).
- Benchmarks and AI calls run against fake providers in dev **(unverified for production setup)**.
- Doc says the agent debounce is 10 s and extraction 5 s; both match the code.
