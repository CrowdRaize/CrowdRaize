# Module: Assisted Chat Mode / Negotiation (NEGO)

## 0. Instructions to the Implementer
All features of this module are implemented and tested. Do not add features. Run the end-to-end pipeline checks, finalise the architecture file and write the module report.
Before starting, confirm every backend feature in `progress.md` is ✅ **and** the NEGO test README row is ✅ with its gate met (NEGO-T01 … NEGO-T96 passing). Rows marked FE are the frontend engineer's. If anything is missing, stop and report.
The module's tests live in `tests/README.md` (A-33). This file adds only the cross-feature pipeline checks in Section 4.

## 1. Module Overview
NEGO gives each (startup, investor) pair a Deal with a real-time room, a shared terms panel, confidential positions, a private AI deal agent per party, an impartial orchestrator (term extraction, deadlock detection, overlap check without numbers), a live term sheet, and a versioned Deal Summary that both parties confirm. AI output is information only (LI-11); private data never crosses parties (SEC-3) and is never visible to admins (SEC-9).

### Final public interface
- **HTTP (`/api/v1`)**: `POST/GET /deals`, `GET /deals/{id}`, `POST /deals/{id}/abandon`, `GET/POST /deals/{id}/messages`, `POST /deals/{id}/read`, `GET/POST/DELETE /deals/{id}/terms[/{key}]`, `GET /deals/{id}/terms/allowed`, `POST /deals/{id}/terms/{key}/agree`, `GET/PUT /deals/{id}/positions`, `POST /deals/{id}/agent`, `GET /deals/{id}/agent/outputs`, `POST …/outputs/{id}/use|dismiss`, `GET /deals/{id}/termsheet`, `POST/GET /deals/{id}/summary`, `POST …/summary/{v}/confirm|request-changes`.
- **WebSocket**: `room:{deal_id}` (`message.new`, `message.ack`, `typing`, `read`, `term.updated`, `term.removed`, `termsheet.updated`, `orchestrator.proposal`, `summary.updated`, `deal.updated`, `message.hidden`, `sync.required`, `error`) and `room:{deal_id}:party:{role}` (`agent.output`, `agent.failed`, `positions.updated`).
- **Python**: `deals.for_participant`, `party_of`, `confirmed_summary`, `mark_contracting`, `mark_contracted`, `reopen_for_changes`, `register_abandon_guard`, `hide_message`, `restore_message`, `message_for_report`, `required.*`, `terms.validate_value`.
- **Events**: `deal.created`, `deal.message`, `deal.summary_ready`, `deal.summary_confirmed`, `deal.agreed`, `deal.abandoned`, `deal.terms_discussed`. **Notifications**: `deal.created`, `deal.message`, `deal.summary_ready`, `deal.summary_confirmed`.
- **AI**: tasks `deal_agent`, `orchestrator_extract`, `deal_summary_extract`, `deal_review`; AI service `POST /v1/deals/agent`.

### How other modules consume it
CNTR-F01 consumes `deal.agreed` and `confirmed_summary`, calls `mark_contracting`/`mark_contracted` and registers an abandon guard; LEGAL uses `reopen_for_changes`; ADMN-F04/F05 use `hide_message`, `restore_message`, `message_for_report`; MATCH and ADVS already use the registrations from F01. The frontend builds NEGO-F14–F16 from the OpenAPI schema and the WS shapes.

## 2. Feature Index

| Order | ID | Feature | Prompt file |
|---|---|---|---|
| 1 | NEGO-F01 | Deal lifecycle and entry points | [features/NEGO-F01-deal-lifecycle-and-entry-points.prompt.md](features/NEGO-F01-deal-lifecycle-and-entry-points.prompt.md) |
| 2 | NEGO-F02 | Deal messages and history | [features/NEGO-F02-deal-messages-and-history.prompt.md](features/NEGO-F02-deal-messages-and-history.prompt.md) |
| 3 | NEGO-F03 | Real-time room behaviour | [features/NEGO-F03-real-time-room-behaviour.prompt.md](features/NEGO-F03-real-time-room-behaviour.prompt.md) |
| 4 | NEGO-F04 | Shared terms panel | [features/NEGO-F04-shared-terms-panel.prompt.md](features/NEGO-F04-shared-terms-panel.prompt.md) |
| 5 | NEGO-F05 | Term confirmation | [features/NEGO-F05-term-confirmation.prompt.md](features/NEGO-F05-term-confirmation.prompt.md) |
| 6 | NEGO-F06 | Private positions | [features/NEGO-F06-private-positions.prompt.md](features/NEGO-F06-private-positions.prompt.md) |
| 7 | NEGO-F07 | Deterministic term checks and benchmarks | [features/NEGO-F07-deterministic-term-checks-and-benchmarks.prompt.md](features/NEGO-F07-deterministic-term-checks-and-benchmarks.prompt.md) |
| 8 | NEGO-F08 | Private deal agent | [features/NEGO-F08-private-deal-agent.prompt.md](features/NEGO-F08-private-deal-agent.prompt.md) |
| 9 | NEGO-F09 | Impartial orchestrator: term extraction | [features/NEGO-F09-impartial-orchestrator-term-extraction.prompt.md](features/NEGO-F09-impartial-orchestrator-term-extraction.prompt.md) |
| 10 | NEGO-F10 | Deadlock detection and overlap check | [features/NEGO-F10-deadlock-detection-and-overlap-check.prompt.md](features/NEGO-F10-deadlock-detection-and-overlap-check.prompt.md) |
| 11 | NEGO-F11 | Real-time contract builder (live term sheet) | [features/NEGO-F11-real-time-contract-builder-live-term-sheet.prompt.md](features/NEGO-F11-real-time-contract-builder-live-term-sheet.prompt.md) |
| 12 | NEGO-F12 | Deal summary extraction and confirmation | [features/NEGO-F12-deal-summary-extraction-and-confirmation.prompt.md](features/NEGO-F12-deal-summary-extraction-and-confirmation.prompt.md) |
| 13 | NEGO-F13 | Final review agent | [features/NEGO-F13-final-review-agent.prompt.md](features/NEGO-F13-final-review-agent.prompt.md) |
| — | NEGO-F14 | Web deal room: chat and shared terms (FE) | frontend engineer |
| — | NEGO-F15 | Web private agent panel and positions (FE) | frontend engineer |
| — | NEGO-F16 | Web deal summary review (FE) | frontend engineer |
| — | Tests | NEGO test README | [tests/README.md](tests/README.md) |

## 3. Final Architecture
Update `architecture/nego-module.md` so every backend node is ✅ and matches the code, then copy its component and ER diagrams here. Main flow:

```mermaid
sequenceDiagram
  title Flow: chat to agreed deal
  participant I as Investor
  participant F as Founder
  participant R as Room (Core + RT)
  participant O as Orchestrator
  participant S as Summary
  I->>R: messages (WS/REST)
  R->>O: shared messages only
  O->>R: pending terms, notes, overlap result
  I->>R: agree terms (both)
  F->>S: Finalise deal
  S-->>I: summary + review findings
  I->>S: confirm
  F->>S: confirm
  S->>R: deal agreed, deal.agreed to CNTR
```

## 4. Full-Pipeline Checks
Write as `apps/core/crowdraise/deals/tests/test_nego_pipeline.py` (real Postgres and Redis, FakeLLM, fake providers). Use test IDs `NEGO-P01…`.

| ID | Scenario | Expected |
|---|---|---|
| NEGO-P01 | Publish startup -> investor opens deal -> 5 chat messages (some over WS) -> orchestrator extracts equity and amount -> both agree base and equity terms -> Finalise -> both confirm | deal `agreed`, `deal.agreed` emitted once, `confirmed_summary` returns the summary, termsheet 100 % |
| NEGO-P02 | Deadlock: six mentions of `equity_pct`, both set positions with no overlap | one shared "No overlap" message, canary numbers absent from every shared and party payload |
| NEGO-P03 | Summary with a template-set violation | confirm blocked, DELETE term, Finalise again, confirm works |
| NEGO-P04 | Term change while `summary_pending` | summary superseded, deal `open`, confirmations reset |
| NEGO-P05 | Agent for both parties on the same deal with canaries | each prompt holds only its own limit; outputs are party-scoped |
| NEGO-P06 | CNTR hand-off simulation: `mark_contracting`, abandon guard blocks, `reopen_for_changes` returns the deal to `open` and supersedes the summary | as specified |
| NEGO-P07 | AI budget at `essential_only` | agent and summary AI fill still run, extraction (standard) is refused without breaking chat |

## 5. Module Definition of Done
- [ ] All backend features ✅, test README gate met, P01–P07 pass, `make test`/`make lint`/mypy clean.
- [ ] Architecture file final; progress table complete.
- [ ] Module report: what was built, deviations, follow-ups (CNTR/LEGAL/ADMN call-site names, open questions).

## 6. Module Report (left blank; the Implementer fills this in)
