# Module 09 NEGO: Assisted Chat Mode / Negotiation

Build order: **09** of 19  ·  Code: `NEGO`  ·  Features: 16  ·  Spec source: M5 (FE-1–FE-3; FR5.1.1–5.1.4; BO-5; UIFR6.1–6.3, UIFR7.2; PER-1; SEC-3; §1.10 #2; §8.5.4); LI-11 [PAY]

Status: Phase 1 (decomposition, rebuilt from spec v1.5). Feature prompt files are written on `Generate module: NEGO`. 3 feature(s) marked (FE) are built by the frontend engineer from the frontend spec and get no Implementer prompt file; the backend features provide every API they need.

## 1. Purpose

Give each (startup, investor) pair a Deal with a real-time chat room, a shared terms panel, a private AI deal agent per party, confidential private positions, an impartial orchestrator that extracts terms, detects deadlocks and reports overlap or no overlap on a deadlocked term without leaking limits, a live term sheet, and a final structured Deal Summary that both parties confirm before contracting.

## 2. Scope

- Deal lifecycle `open → summary_pending → agreed → contracting → contracted | abandoned` (one per (startup, investor)) (D-1).
- Persistent, ordered messages and real-time room over the RT gateway with reconnect gap-fill (FR5.1.1, PER-1).
- Shared terms panel with states pending / under_discussion / confirmed and two-party agreement (UIFR7.2).
- Private positions per party per term (A).
- Deterministic term checks and market benchmarks, private deal agent (LangGraph) with use/dismiss (FR5.1.2, BO-5, UIFR6.2–6.3).
- Impartial orchestrator: term extraction, deadlock detection, minimum-position resolution (§1.10).
- Real-time contract builder (live term sheet).
- Deal Summary extraction, versioning, two-party confirmation, invariants, final review agent (FR5.1.3–5.1.4).
- Wiring the pitch page Fund / Message buttons; engagement registry for MATCH; DD access rule for ADVS.
- Web deal room.

### Not in scope

- Legal risk panel (LEGAL-F01).
- Contract creation (CNTR-F01 consumes `deal.agreed`).
- Mobile deal room (MOB).

## 3. Dependencies

| Module | What this module uses from it |
|---|---|
| 01 PLAT (Platform Foundation) | RT gateway, LLM gateway, audit, notifications |
| 02 AUTH (Authentication & Authorization) | permissions, RT auth |
| 04 PITCH (Startup Pitch & Documents) | published startups, context |
| 06 MATCH (Matchmaking & Discovery) | engagement registry |
| 07 ADVS (Advisory Panel / Hybrid RAG) | RAG for market benchmarks, DD access rule |

Used by: CNTR, LEGAL, DIST, DASH, ADMN, MOB

## 4. User stories

- As an investor, I open a deal from a published startup's page and chat with the founder in real time.
- As either party, I see the shared terms with their states and agree to terms; a term is confirmed only when both agree on the same version.
- As either party, I set confidential limits that the other side never sees.
- As either party, my private agent analyses the terms, flags below-market or risky ones and suggests a reply that I can insert and edit, or dismiss.
- As both parties, when we are stuck on a term the orchestrator tells us only whether our private positions overlap on that term, never a number or either limit.
- As both parties, we see a live term sheet as terms change.
- As either party, I finalise the deal; we both confirm the extracted summary; any change resets both confirmations.

## 5. Features

Ordered so each feature depends only on earlier features (in this module or in earlier modules).

| # | ID | Feature | Size | Depends on | Spec |
|---|---|---|---|---|---|
| 1 | NEGO-F01 | Deal lifecycle and entry points | M | PITCH-F08, MATCH-F04, ADVS-F04 | §8 M5.1, UIFR5.1 |
| 2 | NEGO-F02 | Deal messages and history | M | NEGO-F01, PLAT-F05 | FR5.1.1 |
| 3 | NEGO-F03 | Real-time room behaviour | M | NEGO-F02, AUTH-F08 | FR5.1.1, PER-1 |
| 4 | NEGO-F04 | Shared terms panel | M | NEGO-F02 | UIFR7.2, §8.5.4 |
| 5 | NEGO-F05 | Term confirmation | S | NEGO-F04 | §8 M5.7 |
| 6 | NEGO-F06 | Private positions | S | NEGO-F04 | §8 M5.4 [A], SEC-3 |
| 7 | NEGO-F07 | Deterministic term checks and benchmarks | M | NEGO-F04, ADVS-F03 | FR5.1.2 (b) |
| 8 | NEGO-F08 | Private deal agent | L | NEGO-F06, NEGO-F07, NEGO-F03 | FR5.1.2, BO-5, UIFR6.2–6.3 |
| 9 | NEGO-F09 | Impartial orchestrator: term extraction | M | NEGO-F05, NEGO-F03 | §1.10, UIFR7.2 |
| 10 | NEGO-F10 | Deadlock detection and overlap check | M | NEGO-F09, NEGO-F06 | §1.10, §8 M5.5 |
| 11 | NEGO-F11 | Real-time contract builder (live term sheet) | S | NEGO-F05 | §1.10 |
| 12 | NEGO-F12 | Deal summary extraction and confirmation | M | NEGO-F11, NEGO-F09 | FR5.1.3–5.1.4, §8.5.4 |
| 13 | NEGO-F13 | Final review agent | S | NEGO-F12 | §8 M5.9 |
| 14 | NEGO-F14 | Web deal room: chat and shared terms (FE) | M | NEGO-F11, PITCH-F11 | UIFR6.1, UIFR7.2 |
| 15 | NEGO-F15 | Web private agent panel and positions (FE) | M | NEGO-F14, NEGO-F08, NEGO-F10 | UIFR6.2–6.3 |
| 16 | NEGO-F16 | Web deal summary review (FE) | S | NEGO-F15, NEGO-F13 | FR5.1.3–5.1.4 |

### NEGO-F01: Deal lifecycle and entry points  (M)

- **Description:** Deal model, create/list/get/abandon, participant helpers, founder notification, and registrations: MATCH engagement provider (`contracted`/`abandoned`), ADVS DD access rule (investor with a deal).
- **Inputs:** `POST /deals {startup_id}`.
- **Outputs:** Deal JSON `{id, startup, founder, investor, status, version}`.
- **Key rules:**
  - Rules per module rules; `deal.created` notification to founder.
  - Abandon only by a participant while not `contracted`; audit.
- **Depends on:** PITCH-F08, MATCH-F04, ADVS-F04  ·  **Unlocks:** NEGO-F02
- **Spec:** §8 M5.1, UIFR5.1
- **Prompt file (Phase 2):** `features/NEGO-F01-deal-lifecycle-and-entry-points.prompt.md`

### NEGO-F02: Deal messages and history  (M)

- **Description:** Persist messages with per-deal monotonic `seq`, REST send (idempotent by `client_id`) and history pagination, publish to the shared room channel, and register the `room:` RT authorizer.
- **Inputs:** `POST /deals/{id}/messages {body, client_id}`.
- **Outputs:** `{id, seq, sender_kind, body, created_at}`; WS `message.new`.
- **Key rules:**
  - `client_id` (UUID) dedupes retries per sender.
  - Offline recipient (no open socket in 60 s) gets `deal.message` notification (I, P).
  - Audit metadata only (`deal.message_sent` with seq, no body).
  - Adds `moderation_hidden_at` and `deals.hide_message` (used by ADMN-F05).
- **Depends on:** NEGO-F01, PLAT-F05  ·  **Unlocks:** NEGO-F03, NEGO-F04, ADMN-F04
- **Spec:** FR5.1.1
- **Prompt file (Phase 2):** `features/NEGO-F02-deal-messages-and-history.prompt.md`

### NEGO-F03: Real-time room behaviour  (M)

- **Description:** WS send path through the gateway (gateway forwards `message.send` to Core), typing and read indicators, reconnect gap-fill protocol by `last_seq`, and a latency test.
- **Inputs:** WS `{type: message.send, body, client_id}`, `{type: typing}`, `{type: read, seq}`.
- **Outputs:** Broadcast events; on connect `{type: sync.required, latest_seq}`.
- **Key rules:**
  - Typing events are not persisted and throttled to 1/3 s.
  - Read receipts stored as `last_read_seq` per participant.
  - p95 delivery <1 s measured in an integration test with 100 messages.
- **Depends on:** NEGO-F02, AUTH-F08  ·  **Unlocks:** NEGO-F08, NEGO-F09
- **Spec:** FR5.1.1, PER-1
- **Prompt file (Phase 2):** `features/NEGO-F03-real-time-room-behaviour.prompt.md`

### NEGO-F04: Shared terms panel  (M)

- **Description:** Term model with typed validation per §8.5.4 key, propose/update by either party, versioning and state changes, and broadcasts `term.updated`.
- **Inputs:** `POST /deals/{id}/terms {key, value}`.
- **Outputs:** Terms list with `{key, value, state, version, founder_agreed, investor_agreed}`.
- **Key rules:**
  - Type validation per key (enum, decimal ranges 0–100 for pct, positive minor units, arrays for phases/milestones).
  - Change rules per module rules.
  - In `template_only` mode only terms from the matching approved template are offered (LEGAL-F02 data is read through `legal.template_terms(instrument)` once LEGAL exists; before that, the configured default term list).
- **Depends on:** NEGO-F02  ·  **Unlocks:** NEGO-F05, NEGO-F06, NEGO-F07
- **Spec:** UIFR7.2, §8.5.4
- **Prompt file (Phase 2):** `features/NEGO-F04-shared-terms-panel.prompt.md`

### NEGO-F05: Term confirmation  (S)

- **Description:** Each party agrees to a specific term version; confirmed when both agree on the current version; any change returns it to under_discussion.
- **Inputs:** `POST /deals/{id}/terms/{key}/agree {version}`.
- **Outputs:** Updated term.
- **Key rules:**
  - Stale version → `409 version_conflict`.
  - Audit `deal.term_agreed`.
- **Depends on:** NEGO-F04  ·  **Unlocks:** NEGO-F09, NEGO-F11
- **Spec:** §8 M5.7
- **Prompt file (Phase 2):** `features/NEGO-F05-term-confirmation.prompt.md`

### NEGO-F06: Private positions  (S)

- **Description:** Each party sets, reads and clears confidential numeric limits per term; strictly party-scoped.
- **Inputs:** `PUT /deals/{id}/positions {positions: [{term_key, limit_value, direction}]}`.
- **Outputs:** Own positions only.
- **Key rules:**
  - Only numeric term keys (investment_amount, pre_money_valuation, equity_pct, valuation_cap, discount_pct, profit_share_pct, distribution_ratio_pct, cooling_off_days).
  - Other party's positions are never readable (test both directions).
- **Depends on:** NEGO-F04  ·  **Unlocks:** NEGO-F08, NEGO-F10
- **Spec:** §8 M5.4 [A], SEC-3
- **Prompt file (Phase 2):** `features/NEGO-F06-private-positions.prompt.md`

### NEGO-F07: Deterministic term checks and benchmarks  (M)

- **Description:** Rule-based checks that flag risky or below-market terms with severity and reason, and a benchmark lookup (KB route via ADVS, then web) for valuation/equity norms by stage and industry.
- **Inputs:** Current terms, startup stage/industry, party.
- **Outputs:** `flags[{term_key, severity: low|medium|high, reason, source}]`, `benchmarks{...}`.
- **Key rules:**
  - Examples: equity_pct >30 at idea/mvp → high for founder; liquidation_preference >1x → medium for founder; discount_pct <10 → medium for investor; missing milestones with phased funding → high both; cooling_off_days <7 → medium for investor.
  - Rules in `negotiation/checks.py` as a table so tests enumerate them.
- **Depends on:** NEGO-F04, ADVS-F03  ·  **Unlocks:** NEGO-F08
- **Spec:** FR5.1.2 (b)
- **Prompt file (Phase 2):** `features/NEGO-F07-deterministic-term-checks-and-benchmarks.prompt.md`

### NEGO-F08: Private deal agent  (L)

- **Description:** LangGraph agent per party producing analysis, flags (deterministic + LLM) and a suggested reply; on-demand and debounced auto triggers; delivery only on the party channel; use/dismiss tracking.
- **Inputs:** Context, last 50 messages, terms, own positions, benchmarks.
- **Outputs:** `AgentOutput` rows; WS `agent.output` on `room:{id}:party:{role}`.
- **Key rules:**
  - Prompt for party X never contains party Y's positions or agent outputs (assert in test by inspecting the fake LLM's received prompt).
  - Task `deal_agent` (Sonnet); schema `deal_agent_output.v1` {analysis, flags[], suggestion}.
  - Trigger limits per module rules.
  - Applies LI-11 (`advisory_scope=information_only`, disclaimer on screen).
- **Depends on:** NEGO-F06, NEGO-F07, NEGO-F03  ·  **Unlocks:** NEGO-F15
- **Spec:** FR5.1.2, BO-5, UIFR6.2–6.3
- **Prompt file (Phase 2):** `features/NEGO-F08-private-deal-agent.prompt.md`

### NEGO-F09: Impartial orchestrator: term extraction  (M)

- **Description:** After each shared message, extract candidate terms from recent chat into the terms panel (as `pending` or updates), increment discussion counters, and post system notes; never reads private data.
- **Inputs:** New messages (debounced 5 s), current terms.
- **Outputs:** Term upserts with `proposed_by=orchestrator`; `term.updated` broadcasts.
- **Key rules:**
  - Task `orchestrator_extract` (Haiku); schema `term_candidates.v1`.
  - Orchestrator never sets agreement flags.
  - Input contains only shared messages and terms.
- **Depends on:** NEGO-F05, NEGO-F03  ·  **Unlocks:** NEGO-F10, NEGO-F12
- **Spec:** §1.10, UIFR7.2
- **Prompt file (Phase 2):** `features/NEGO-F09-impartial-orchestrator-term-extraction.prompt.md`

### NEGO-F10: Deadlock detection and overlap check  (M)

- **Description:** Periodic and event-driven deadlock detection per term, and resolution that reports only overlap or no overlap per deadlocked term, as orchestrator messages to both parties, without revealing limits.
- **Inputs:** Terms with counters/timestamps, both parties' positions.
- **Outputs:** Orchestrator `DealMessage` + `orchestrator.proposal` event; private `deadlock_note` AgentOutput to each party.
- **Key rules:**
  - Rules per module rules; one proposal per term per deadlock episode.
  - Message templates (spec v1.5, no numbers): "Your positions overlap on <term>, keep negotiating." / "No overlap on <term>."
  - Tests assert neither limit value appears in any shared message or shared API response.
  - Overlap rule per module rules; payloads to each party contain no numbers from the other party.
- **Depends on:** NEGO-F09, NEGO-F06  ·  **Unlocks:** NEGO-F15
- **Spec:** §1.10, §8 M5.5
- **Prompt file (Phase 2):** `features/NEGO-F10-deadlock-detection-and-overlap-check.prompt.md`

### NEGO-F11: Real-time contract builder (live term sheet)  (S)

- **Description:** Build a live term-sheet view from the terms panel (grouped sections, confirmed vs open) and push `termsheet.updated` on every term change.
- **Inputs:** Terms.
- **Outputs:** `GET /deals/{id}/termsheet` → `{sections[{title, items[{key, label, value_display, state}]}], completeness_pct}`.
- **Key rules:**
  - Deterministic (no LLM); money formatted with currency.
- **Depends on:** NEGO-F05  ·  **Unlocks:** NEGO-F12, NEGO-F14
- **Spec:** §1.10
- **Prompt file (Phase 2):** `features/NEGO-F11-real-time-contract-builder-live-term-sheet.prompt.md`

### NEGO-F12: Deal summary extraction and confirmation  (M)

- **Description:** "Finalise deal" extracts a structured Deal Summary from confirmed terms plus chat (LLM fills only missing optional fields, flagged), validates required terms and invariants, versions it, and runs two-party confirmation.
- **Inputs:** `POST /deals/{id}/summary`.
- **Outputs:** `DealSummary{version, terms, status, confirmations}`; deal status `summary_pending` → `agreed`.
- **Key rules:**
  - Confirmed term values win over LLM extraction; any conflict is reported, not resolved silently.
  - Validation and confirmation rules per module rules.
  - Emits `deal.summary_ready`, `deal.summary_confirmed`, `deal.agreed`.
  - Summary shows both platform fees (investor 1% on top, founder 1% from releases) with exact amounts (rates from settings until FUND stores them per contract).
- **Depends on:** NEGO-F11, NEGO-F09  ·  **Unlocks:** NEGO-F13, CNTR-F01, LEGAL-F01
- **Spec:** FR5.1.3–5.1.4, §8.5.4
- **Prompt file (Phase 2):** `features/NEGO-F12-deal-summary-extraction-and-confirmation.prompt.md`

### NEGO-F13: Final review agent  (S)

- **Description:** Before confirmation is enabled, an AI + deterministic check for missing or inconsistent terms, shown to both parties as `review_findings`.
- **Inputs:** Summary version.
- **Outputs:** `review_findings[{severity, message, term_keys[]}]`.
- **Key rules:**
  - Deterministic invariants always run; LLM findings are advisory only.
  - High-severity deterministic findings block confirmation (`422 summary_invalid`).
  - Flags agreed terms with no template placeholder.
- **Depends on:** NEGO-F12  ·  **Unlocks:** NEGO-F16, MOB-F05
- **Spec:** §8 M5.9
- **Prompt file (Phase 2):** `features/NEGO-F13-final-review-agent.prompt.md`

### NEGO-F14: Web deal room: chat and shared terms (FE)  (M)

- **Description:** Deals list, deal room with real-time chat (history, reconnect, typing, read), shared terms panel with states and agree buttons, live term sheet; enables Fund/Make offer and Message founder buttons on the pitch page.
- **Inputs:** Deal, message, term, termsheet APIs and WS.
- **Outputs:** Routes `/deals`, `/deals/:id`.
- **Key rules:**
  - Optimistic send with `client_id`; reconcile on `message.new`.
  - Term states shown with labels Pending / Under discussion / Confirmed.
- **Depends on:** NEGO-F11, PITCH-F11  ·  **Unlocks:** NEGO-F15, DIST-F08
- **Spec:** UIFR6.1, UIFR7.2
- **Owner:** frontend engineer (frontend spec). No Implementer prompt file.

### NEGO-F15: Web private agent panel and positions (FE)  (M)

- **Description:** Private side panel: Ask agent, analysis, flags with severity, suggestion with Use (insert into composer) and Dismiss, private positions editor, orchestrator proposals highlighted in chat.
- **Inputs:** Agent, positions APIs, party WS channel.
- **Outputs:** Components in `/deals/:id`.
- **Key rules:**
  - Panel labelled "Only you can see this" and AI-generated.
  - Use never sends; it fills the composer.
  - Applies LI-11 (`advisory_scope=information_only`, disclaimer on screen).
- **Depends on:** NEGO-F14, NEGO-F08, NEGO-F10  ·  **Unlocks:** NEGO-F16
- **Spec:** UIFR6.2–6.3
- **Owner:** frontend engineer (frontend spec). No Implementer prompt file.

### NEGO-F16: Web deal summary review (FE)  (S)

- **Description:** Finalise deal action, summary view with review findings, confirm / request changes, confirmation status for both parties.
- **Inputs:** Summary APIs.
- **Outputs:** Route `/deals/:id/summary`.
- **Key rules:**
  - Confirm disabled while blocking findings exist.
  - Shows when a new version reset confirmations.
- **Depends on:** NEGO-F15, NEGO-F13  ·  **Unlocks:** CNTR-F08
- **Spec:** FR5.1.3–5.1.4
- **Owner:** frontend engineer (frontend spec). No Implementer prompt file.

## 6. Data entities

| Entity | Fields | Notes |
|---|---|---|
| Deal | id, startup, founder, investor, status {open, summary_pending, agreed, contracting, contracted, abandoned}, abandoned_by, abandoned_reason, version, created_at | Unique (startup, investor). |
| DealMessage | id, deal, sender (user or null for orchestrator), sender_kind {founder, investor, orchestrator, system}, body (≤4000), seq (per-deal monotonic), created_at | Immutable (no edit/delete). |
| Term | id, deal, key (§8.5.4 keys), value:jsonb, state {pending, under_discussion, confirmed}, proposed_by, version, founder_agreed_version, investor_agreed_version, discussion_count, discussion_started_at | Unique (deal, key). |
| PrivatePosition | id, deal, party {founder, investor}, term_key, limit_value:numeric, direction {min, max} | Private (SEC-3). |
| AgentOutput | id, deal, party, kind {analysis, flag, suggestion, deadlock_note}, content:jsonb, status {shown, used, dismissed}, ai_model, ai_prompt_version | Private (SEC-3). |
| DealSummary | id, deal, version, terms:jsonb (schema §8.5.4), founder_confirmed_at, investor_confirmed_at, status {draft, confirmed, superseded}, review_findings[] | Unique (deal, version). |

### Relationships

```mermaid
erDiagram
  STARTUP ||--o{ DEAL : "has"
  USER ||--o{ DEAL : "investor in"
  DEAL ||--o{ DEAL_MESSAGE : "contains"
  DEAL ||--o{ TERM : "tracks"
  DEAL ||--o{ PRIVATE_POSITION : "private per party"
  DEAL ||--o{ AGENT_OUTPUT : "private per party"
  DEAL ||--o{ DEAL_SUMMARY : "versions"
```

## 7. Business rules

1. Only an active investor opens a deal, only on a `published` startup, one per (startup, investor): a second request returns the existing deal with 200.
2. Participants are exactly the deal's founder and investor; anyone else → 404 on REST and denied on WS.
3. Messages: 1–4,000 chars; flood limit 20 messages / 10 s per user (`429 rate_limited`); `seq` assigned under row lock on the deal; history `GET /deals/{id}/messages?after_seq=&limit=` (max 200).
4. RT channels: shared `room:{deal_id}` (both parties); private `room:{deal_id}:party:{founder|investor}` (that party only). Private data (AgentOutput, PrivatePosition, legal briefings) is never written to the shared channel, never returned by shared endpoints, and never included in the other party's AI prompts (SEC-3).
5. Term keys and types are the §8.5.4 schema (instrument, investment_amount, currency, pre_money_valuation, equity_pct, valuation_cap, discount_pct, profit_share_pct, funding_mode, funding_phases, milestones, distribution_frequency, distribution_ratio_pct, board_seat, information_rights, pro_rata_rights, liquidation_preference, vesting, cooling_off_days, governing_law, other_terms). Money terms are minor units in the deal currency.
6. Any value change bumps `term.version`, sets state `under_discussion` and clears both agreements. A term is `confirmed` when `founder_agreed_version == investor_agreed_version == version`.
7. Deadlock: a term `under_discussion` with `discussion_count ≥ 6` exchanges (messages mentioning the term per orchestrator extraction) or for ≥48 h without convergence (`NEGO_DEADLOCK_EXCHANGES`, `NEGO_DEADLOCK_HOURS`).
8. Agent triggers: on demand (`POST /deals/{id}/agent`) and automatically after an opposing message, debounced 10 s per party, max 30 agent runs per party per day.
9. "Use" puts the suggestion text into the composer only; the client never auto-sends.
10. Summary: required terms `instrument, investment_amount, currency, funding_mode, milestones, cooling_off_days, governing_law` plus instrument-specific (`equity`: pre_money_valuation, equity_pct; `safe`/`convertible_note`: valuation_cap or discount_pct; `revenue_share`: profit_share_pct, distribution_frequency, distribution_ratio_pct). Invariants: Σ phase amounts = investment_amount (phased); Σ milestone release_amount = investment_amount (the 1% founder fee is deducted at each release, A-09, A-19); one currency. Violations → `422 summary_invalid` with details.
11. Confirmation is bound to a summary version; a new version supersedes the old and resets both confirmations. Both confirmed → summary `confirmed`, deal `agreed`, event `deal.agreed`.
12. Either party may abandon while not `contracted`; abandoned deals are read-only.
13. Moderation hook: `deals.hide_message(message, actor, reason)` sets `moderation_hidden_at`; hidden messages are returned to both parties as `{hidden: true, reason: 'removed by CrowdRaise'}`; private panels and positions are never reportable (SEC-9).
14. LI-11: output is information only (no advice on which startup to back, whether or how much to invest); the LI-11 disclaimer "AI output is informational only and is not investment advice." shown on the screen (shared `AiInfoDisclaimer` component, PLAT-F17).
15. Deadlock overlap check (replaces the midpoint): when both parties set positions for a deadlocked term, the orchestrator tells both only "your positions overlap on <term>, keep negotiating" or "no overlap on <term>"; it never reveals or proposes numbers.
16. Template term set: in `template_only` mode the terms panel and summary offer only terms the matching template can hold (its placeholders); the final review agent flags any agreed term outside that set before confirmation.

## 8. Draft public interface

Routes are under `/api/v1` unless they start with `/health`, `/internal`, `/ws` or `/v1` (AI service). Conventions are in `02-implementer-instructions.md`.

- `POST /deals {startup_id}`, `GET /deals?role=&status=`, `GET /deals/{id}`, `POST /deals/{id}/abandon {reason}`
- `GET /deals/{id}/messages?after_seq=`, `POST /deals/{id}/messages {body, client_id}`
- `WS /ws/room:{deal_id}` and `WS /ws/room:{deal_id}:party:{role}` — message types `message.new`, `typing`, `read`, `term.updated`, `termsheet.updated`, `agent.output`, `orchestrator.proposal`, `summary.updated`
- `GET /deals/{id}/terms`, `POST /deals/{id}/terms {key, value}`, `POST /deals/{id}/terms/{key}/agree {version}`
- `GET /deals/{id}/positions`, `PUT /deals/{id}/positions {positions[]}` (own party only)
- `POST /deals/{id}/agent`, `GET /deals/{id}/agent/outputs`, `POST /deals/{id}/agent/outputs/{id}/use|dismiss`
- `GET /deals/{id}/termsheet`
- `POST /deals/{id}/summary`, `GET /deals/{id}/summary`, `POST /deals/{id}/summary/{version}/confirm`, `POST /deals/{id}/summary/{version}/request-changes`
- Python: `deals.for_participant(user, deal_id)`, `deals.party_of(user, deal)`, `deals.confirmed_summary(deal)`
- Events: `deal.created`, `deal.message`, `deal.summary_ready`, `deal.summary_confirmed`, `deal.agreed`, `deal.abandoned`
- Python: `deals.hide_message(...)`

## 9. Acceptance criteria

- [ ] Two browsers (founder, investor) exchange messages in real time with p95 <1 s on the local stack.
- [ ] A reconnect restores history and fills gaps by `seq`.
- [ ] Each side sees only its own agent output and positions (verified by API and WS tests with both users).
- [ ] A deadlock triggers an orchestrator proposal that does not contain either limit value.
- [ ] A changed summary invalidates both confirmations.
- [ ] A deadlock reports overlap or no overlap without revealing either party's limit (test inspects both parties' payloads).

## 10. Assumptions that apply

See `00-overview.md` §3: A-09, A-16. Rules in this file marked "(A)" are module-level assumptions filling a gap in the spec.
