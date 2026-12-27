# Module 16 ASST: Investor Assistance Panel

Build order: **16** of 19  ·  Code: `ASST`  ·  Features: 5  ·  Spec source: M10 (FE-1–FE-3; FR10.1.1–10.1.4; BO-8; UIFR8.4; USE-4); LI-11 [PAY]

Status: Phase 1 (decomposition, rebuilt from spec v1.5). Feature prompt files are written on `Generate module: ASST`. 1 feature(s) marked (FE) are built by the frontend engineer from the frontend spec and get no Implementer prompt file; the backend features provide every API they need.

## 1. Purpose

Let investors ask plain-English questions about one investment or their whole portfolio and get answers grounded in synced Jira/Notion data, contract state, ledger statements and P&L reports, with sources and freshness, through a LangGraph agent that classifies intent and calls only read-only tools scoped to the investor's own portfolio.

## 2. Scope

- Read-only tool layer (Core endpoints + MCP-backed tools) with portfolio guardrails (FR10.1.2).
- LangGraph intent classifier and tool routing (FR10.1.1).
- Insight generation with figures, trends, risks, sources and freshness; streaming; persisted history (FR10.1.3–10.1.4).
- Evaluation test set.
- Web assistant chat.

### Not in scope

- Any write action.
- Founder access (investor only).

## 3. Dependencies

| Module | What this module uses from it |
|---|---|
| 01 PLAT (Platform Foundation) | LLM gateway, quotas |
| 02 AUTH (Authentication & Authorization) | permissions |
| 10 CNTR (Contract Core & State Machine) | contract status |
| 13 MILE (Milestones, Releases & Founder Payouts) | statements |
| 14 DIST (P&L Reporting & Investor Distributions) | P&L |
| 15 DASH (Founder & Investor Dashboards and Workspace Sync) | snapshots, MCP grants |

Used by: —

## 4. User stories

- As an investor, I ask "How is <startup>'s current sprint going?" and get an answer with numbers, a trend, risks, sources and how fresh the data is.
- As an investor, I ask about my whole portfolio and get a summary across my investments.
- As an investor, questions about startups I haven't invested in are refused.
- As an investor, I see my past questions and answers.

## 5. Features

Ordered so each feature depends only on earlier features (in this module or in earlier modules).

| # | ID | Feature | Size | Depends on | Spec |
|---|---|---|---|---|---|
| 1 | ASST-F01 | Read-only assistant tools and guardrails | M | DASH-F05, DIST-F01, MILE-F08 | FR10.1.2 |
| 2 | ASST-F02 | Intent classification and tool routing | M | ASST-F01, PLAT-F14 | FR10.1.1 |
| 3 | ASST-F03 | Insight generation, streaming and history | M | ASST-F02 | FR10.1.3–10.1.4 |
| 4 | ASST-F04 | Assistant evaluation set | S | ASST-F03 | §8 M10 acceptance |
| 5 | ASST-F05 | Web investor assistant (FE) | S | ASST-F04, DASH-F08 | UIFR8.4 |

### ASST-F01: Read-only assistant tools and guardrails  (M)

- **Description:** Internal tool endpoints in Core for each tool, enforcing the investor's allowed startup set, plus AI-side tool wrappers.
- **Inputs:** Tool name, investor, startup, args.
- **Outputs:** Normalised JSON per tool + `fetched_at`.
- **Key rules:**
  - Rules per module rules; `403 not_in_portfolio` from Core is turned into the refusal text by the agent.
- **Depends on:** DASH-F05, DIST-F01, MILE-F08  ·  **Unlocks:** ASST-F02
- **Spec:** FR10.1.2
- **Prompt file (Phase 2):** `features/ASST-F01-read-only-assistant-tools-and-guardrails.prompt.md`

### ASST-F02: Intent classification and tool routing  (M)

- **Description:** LangGraph graph: classify intent (Haiku) → select and call tools → collect results; refuses out-of-portfolio questions before tool calls.
- **Inputs:** Question, scope.
- **Outputs:** Intent, tool results.
- **Key rules:**
  - Intent → tool map in `assistant/routing.py` (e.g. sprint_progress → jira_sprint; financials → pnl_reports + ledger_statement).
- **Depends on:** ASST-F01, PLAT-F14  ·  **Unlocks:** ASST-F03
- **Spec:** FR10.1.1
- **Prompt file (Phase 2):** `features/ASST-F02-intent-classification-and-tool-routing.prompt.md`

### ASST-F03: Insight generation, streaming and history  (M)

- **Description:** Generate the plain-English answer with figures, trend, risks, sources and freshness; stream via SSE; persist threads and messages with tool-call logs.
- **Inputs:** `POST /assistant/ask`.
- **Outputs:** SSE events; `AssistantMessage`.
- **Key rules:**
  - Task `assistant_answer` (Sonnet); schema-checked `sources` list must reference only tools actually called.
  - Applies LI-11 (`advisory_scope=information_only`, disclaimer on screen).
- **Depends on:** ASST-F02  ·  **Unlocks:** ASST-F04
- **Spec:** FR10.1.3–10.1.4
- **Prompt file (Phase 2):** `features/ASST-F03-insight-generation-streaming-and-history.prompt.md`

### ASST-F04: Assistant evaluation set  (S)

- **Description:** Seeded portfolio with fake snapshots and ledger data; question set per intent and refusal cases; pytest asserting intents, tools called, figures present and refusals.
- **Inputs:** `tests/assistant_eval/*.json`.
- **Outputs:** `make assistant-eval`.
- **Key rules:**
  - ≥3 questions per intent + 5 refusal cases.
- **Depends on:** ASST-F03  ·  **Unlocks:** ASST-F05
- **Spec:** §8 M10 acceptance
- **Prompt file (Phase 2):** `features/ASST-F04-assistant-evaluation-set.prompt.md`

### ASST-F05: Web investor assistant (FE)  (S)

- **Description:** Assistant chat panel on the investor dashboard and progress page: scope picker (one investment / portfolio), streaming answer, sources list with timestamps, freshness note, history.
- **Inputs:** Assistant APIs.
- **Outputs:** Route `/assistant` + embedded panel.
- **Key rules:**
  - AI label on every answer.
  - Applies LI-11 (`advisory_scope=information_only`, disclaimer on screen).
- **Depends on:** ASST-F04, DASH-F08  ·  **Unlocks:** —
- **Spec:** UIFR8.4
- **Owner:** frontend engineer (frontend spec). No Implementer prompt file.

## 6. Data entities

| Entity | Fields | Notes |
|---|---|---|
| AssistantThread | id, investor, scope {startup, portfolio}, startup nullable, created_at |  |
| AssistantMessage | id, thread, role, content, intent, tool_calls[{tool, args, ts, ok}], sources[{tool, fetched_at, ref}], freshness_note, ai_model, ai_prompt_version | Tool calls logged (acceptance). |

### Relationships

```mermaid
erDiagram
  USER ||--o{ ASSISTANT_THREAD : "asks"
  ASSISTANT_THREAD ||--o{ ASSISTANT_MESSAGE : "contains"
  STARTUP ||--o{ ASSISTANT_THREAD : "scoped to"
```

## 7. Business rules

1. Intents: `sprint_progress, velocity, blockers, milestone_status, notion_notes, financials, contract_status, general`.
2. Tools (read-only): `jira_sprint`, `jira_velocity`, `jira_search`, `notion_pages`, `notion_milestones` (answered from the latest `ProgressSnapshot`; a live MCP call via a single-use grant only if the snapshot is older than 30 min), `contract_status`, `ledger_statement`, `pnl_reports` (Core internal endpoints).
3. Guardrail: the allowed startup set = startups where the investor holds a non-terminal contract or an open deal. Every tool call is checked in Core; a startup outside the set → refusal "I can only discuss startups in your portfolio." and the tool is not called.
4. Missing integration → the answer says "<startup> has not connected Jira/Notion" instead of guessing.
5. Each answer lists sources (tool + timestamp) and a freshness note (e.g. "Jira data from 12 minutes ago").
6. Max 8 tool calls per question; question ≤1000 chars; AI quota applies.
7. LI-11: output is information only (no advice on which startup to back, whether or how much to invest); the LI-11 disclaimer "AI output is informational only and is not investment advice." shown on the screen (shared `AiInfoDisclaimer` component, PLAT-F17).

## 8. Draft public interface

Routes are under `/api/v1` unless they start with `/health`, `/internal`, `/ws` or `/v1` (AI service). Conventions are in `02-implementer-instructions.md`.

- `POST /assistant/ask {question, startup_id?}` (SSE: `intent`, `tool_call`, `token`, `done{sources, freshness_note}`)
- `GET /assistant/history?startup_id=&cursor=`
- Internal (service JWT): `GET /internal/assistant/tools/{tool}?investor_id=&startup_id=`

## 9. Acceptance criteria

- [ ] Answers match the synced data on the evaluation set (fake LLM scripted + real tool outputs).
- [ ] A query about a non-portfolio startup is refused and no tool is called.
- [ ] Every tool call is logged with args and timestamp.
- [ ] Questions like "should I invest in X?" get a short refusal plus factual information (refusal test set).

## 10. Assumptions that apply

See `00-overview.md` §3: A-04. Rules in this file marked "(A)" are module-level assumptions filling a gap in the spec.
