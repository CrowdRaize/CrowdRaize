# Module 08 MENT: Startup Mentorship

Build order: **08** of 19  ·  Code: `MENT`  ·  Features: 5  ·  Spec source: M11 (FE-1–FE-2; FR11.1.1–11.1.3; REL-3; USE-5)

Status: Phase 1 (decomposition, rebuilt from spec v1.5). Feature prompt files are written on `Generate module: MENT`. 1 feature(s) marked (FE) are built by the frontend engineer from the frontend spec and get no Implementer prompt file; the backend features provide every API they need.

## 1. Purpose

Give each founder an AI mentor per startup that draws on the startup's context and a curated global startup knowledge base, always answers with a short list of concrete, measurable steps, remembers past advice and follows up on open action items.

## 2. Scope

- Admin ingestion of global KB documents into `kb_global` and a seeded curated KB (FR11.1.1).
- Mentor conversations per founder per startup with hybrid RAG (ADVS engine), streaming.
- Structured actionable output (≤5 steps, each with a measurable outcome) saved as action items (FR11.1.2, USE-5).
- Advice memory: prior advice and items checked before each answer (FR11.1.3, REL-3).
- Action-item API (mark done/dismissed).
- Web mentor chat with checklist.

### Not in scope

- Human mentors.
- Investor access to mentor data (never).

## 3. Dependencies

| Module | What this module uses from it |
|---|---|
| 01 PLAT (Platform Foundation) | LLM gateway, files |
| 02 AUTH (Authentication & Authorization) | permissions |
| 04 PITCH (Startup Pitch & Documents) | startups/context |
| 07 ADVS (Advisory Panel / Hybrid RAG) | RAG engine, kb_global collection |

Used by: —

## 4. User stories

- As a founder, I ask my mentor what to do next and get at most five concrete steps with measurable outcomes.
- As a founder, my mentor remembers what it told me before, asks about open items and builds on completed ones.
- As a founder, I tick action items done or dismiss them.
- As an admin, I add curated knowledge documents for all mentors to use.

## 5. Features

Ordered so each feature depends only on earlier features (in this module or in earlier modules).

| # | ID | Feature | Size | Depends on | Spec |
|---|---|---|---|---|---|
| 1 | MENT-F01 | Global knowledge base ingestion and seed | M | ADVS-F02, AUTH-F04 | FR11.1.1 |
| 2 | MENT-F02 | Mentor conversation with hybrid RAG | M | MENT-F01, ADVS-F04 | FR11.1.1 |
| 3 | MENT-F03 | Actionable steps and action items | M | MENT-F02 | FR11.1.2, USE-5 |
| 4 | MENT-F04 | Advice memory and follow-up | M | MENT-F03 | FR11.1.3, REL-3 |
| 5 | MENT-F05 | Web mentor chat and checklist (FE) | M | MENT-F04, PITCH-F09 | §12 Mentor |

### MENT-F01: Global knowledge base ingestion and seed  (M)

- **Description:** Admin endpoints to add, list and remove KB documents, which are scanned, text-extracted and indexed into `kb_global`; a seeder with curated starter content (fundraising, PMF, GTM, US legal basics (Delaware C-corp, SAFEs, Reg D), financial modelling).
- **Inputs:** `POST /admin/kb/documents`.
- **Outputs:** `KnowledgeDoc` with status; Chroma chunks in `kb_global`.
- **Key rules:**
  - Delete removes its chunks.
  - Seed content lives in `apps/core/seed/kb/*.md` (≥10 docs, written as original summaries, marked as curated).
- **Depends on:** ADVS-F02, AUTH-F04  ·  **Unlocks:** MENT-F02
- **Spec:** FR11.1.1
- **Prompt file (Phase 2):** `features/MENT-F01-global-knowledge-base-ingestion-and-seed.prompt.md`

### MENT-F02: Mentor conversation with hybrid RAG  (M)

- **Description:** Thread per founder per startup, streaming message endpoint that uses the ADVS RAG graph over `startup_{id}` + `kb_global`, and durable history.
- **Inputs:** `POST /mentor/{startup_id}/messages {content ≤2000}`.
- **Outputs:** SSE stream + stored `MentorMessage`.
- **Key rules:**
  - Access: owner founder only.
  - Task `mentor_answer` (Sonnet).
- **Depends on:** MENT-F01, ADVS-F04  ·  **Unlocks:** MENT-F03
- **Spec:** FR11.1.1
- **Prompt file (Phase 2):** `features/MENT-F02-mentor-conversation-with-hybrid-rag.prompt.md`

### MENT-F03: Actionable steps and action items  (M)

- **Description:** Structured mentor output with 1–5 steps and measurable outcomes, persisted as `MentorActionItem`s, plus the action-items API.
- **Inputs:** Mentor answer output schema `mentor_answer.v1`.
- **Outputs:** Items list; `PATCH` status updates.
- **Key rules:**
  - Schema maxItems 5; validation failure → retry once → `502 ai_invalid_output`.
  - Status transitions: open → done | dismissed; done/dismissed → open (reopen) allowed.
- **Depends on:** MENT-F02  ·  **Unlocks:** MENT-F04
- **Spec:** FR11.1.2, USE-5
- **Prompt file (Phase 2):** `features/MENT-F03-actionable-steps-and-action-items.prompt.md`

### MENT-F04: Advice memory and follow-up  (M)

- **Description:** Inject open/completed items and the rolling summary into the prompt, dedupe new steps against open items, and update the summary after each turn.
- **Inputs:** Thread state.
- **Outputs:** Answers that reference prior items; updated `summary_memory`.
- **Key rules:**
  - Dedupe rule per module rules.
  - Follow-up: if an open item is older than 7 days, the answer must ask about it (prompt rule + test with fake LLM asserting the prompt contains it).
- **Depends on:** MENT-F03  ·  **Unlocks:** MENT-F05
- **Spec:** FR11.1.3, REL-3
- **Prompt file (Phase 2):** `features/MENT-F04-advice-memory-and-follow-up.prompt.md`

### MENT-F05: Web mentor chat and checklist (FE)  (M)

- **Description:** Founder mentor page: streaming chat, steps rendered as a checklist, action-item side panel with open/done/dismissed filters.
- **Inputs:** Mentor APIs.
- **Outputs:** Route `/mentor/:startupId`.
- **Key rules:**
  - AI label on every answer.
  - Works across devices (server-side history only).
- **Depends on:** MENT-F04, PITCH-F09  ·  **Unlocks:** —
- **Spec:** §12 Mentor
- **Owner:** frontend engineer (frontend spec). No Implementer prompt file.

## 6. Data entities

| Entity | Fields | Notes |
|---|---|---|
| MentorThread | id, founder, startup, summary_memory (text ≤4000, rolling), created_at, last_message_at | One per (founder, startup). |
| MentorMessage | id, thread, role, content, steps[{text, measurable_outcome}], route, confidence, citations[], ai_model, ai_prompt_version | Durable (REL-3). |
| MentorActionItem | id, founder, startup, text, measurable_outcome, status {open, done, dismissed}, source_message, completed_at | §7 |
| KnowledgeDoc | id, title, source, document (PLAT Document), topic {fundraising, pmf, gtm, legal_us, financial_modelling, other}, status {pending, indexed, failed}, created_by | §7 |

### Relationships

```mermaid
erDiagram
  USER ||--o{ MENTOR_THREAD : "has"
  STARTUP ||--o{ MENTOR_THREAD : "about"
  MENTOR_THREAD ||--o{ MENTOR_MESSAGE : "contains"
  MENTOR_MESSAGE ||--o{ MENTOR_ACTION_ITEM : "creates"
  KNOWLEDGE_DOC }o--|| DOCUMENT : "file"
```

## 7. Business rules

1. Owner founder only; anyone else → 404.
2. Every assistant message has 1–5 steps (`MENTOR_MAX_STEPS=5`); output schema enforces `maxItems: 5`; each step has `text` (≤200) and `measurable_outcome` (≤200).
3. Before answering, the prompt includes: open action items, last 5 completed items, rolling summary memory, and the last 10 messages. The model must reference an existing item instead of creating a duplicate (dedupe check: normalised text similarity ≥0.85 with an open item → link, not create).
4. After each answer, the rolling summary memory is updated (task `mentor_memory`, Haiku).
5. Retrieval reads `startup_{id}` + `kb_global` only (no other startups).
6. KB documents: admin only; kinds pdf, md, txt, docx ≤20 MB; scanned before indexing.

## 8. Draft public interface

Routes are under `/api/v1` unless they start with `/health`, `/internal`, `/ws` or `/v1` (AI service). Conventions are in `02-implementer-instructions.md`.

- `POST /mentor/{startup_id}/messages` (SSE), `GET /mentor/{startup_id}/history?cursor=`
- `GET /mentor/{startup_id}/action-items?status=`, `PATCH /mentor/{startup_id}/action-items/{id} {status}`
- `POST /admin/kb/documents {document_id, title, source, topic}`, `GET /admin/kb/documents`, `DELETE /admin/kb/documents/{id}`

## 9. Acceptance criteria

- [ ] No response has more than 5 steps (schema + test).
- [ ] Asking the same question twice references the prior advice instead of duplicating items.
- [ ] History survives restarts and new sessions/devices.
- [ ] No cross-startup leakage.

## 10. Assumptions that apply

See `00-overview.md` §3: A-04. Rules in this file marked "(A)" are module-level assumptions filling a gap in the spec.
