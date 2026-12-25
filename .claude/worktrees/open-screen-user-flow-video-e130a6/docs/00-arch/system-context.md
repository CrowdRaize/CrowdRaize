# CrowdRaise: System Context

Source: spec §5 (architecture), §5.2 (hard boundary rules), §5.3 (inter-service communication), §13 (external interfaces), with decisions AD-1 to AD-5 and the pilot rules (§2a) from `00-overview.md`. Spec v1.5.

## 1. System context

Who and what talks to CrowdRaise.

```mermaid
flowchart LR
  F([Founder]) --> WEB
  I([Investor]) --> WEB
  E([Automation engineer]) --> WEB
  A([Admin / Super Admin]) --> ADM
  V([PoC visitor]) --> PW
  F --> MOB
  I --> MOB
  subgraph CR[CrowdRaise]
    WEB[Web app<br/>React 19 + Vite]
    ADM[Admin Panel<br/>/admin, web only, 2FA]
    PW[PoC frontend<br/>poc origin]
    PR[PoC runtime<br/>FastAPI]
    MOB[Mobile app<br/>Flutter]
    CORE[Core API<br/>Django 5.2 + DRF]
    AI[AI service<br/>FastAPI + LangGraph]
    RT[Real-time gateway<br/>FastAPI WS]
    WK[Workers<br/>Celery + beat]
  end
  PW --> PR
  CORE --> PAY[(Payments<br/>PaymentProvider: fake now;<br/>Stripe Connect + Treasury<br/>account per contract later)]
  CORE --> ACC[(Accreditation<br/>provider TBD)]
  CORE --> ESIGN[(BoldSign)]
  CORE --> MAIL[(Resend)]
  CORE --> FCM[(FCM)]
  AI --> LLM[(Anthropic Claude)]
  AI --> EMB[(Embeddings<br/>provider TBD)]
  AI --> TAV[(Tavily)]
  AI --> MCP[(Jira MCP / Notion MCP)]
  CORE --> OAUTH[(Google, LinkedIn,<br/>Atlassian, Notion OAuth)]
  PAY -. webhooks .-> CORE
  DS -. webhooks .-> CORE
```

## 2. Containers and data stores

```mermaid
flowchart TB
  WEB[Web app] -- HTTPS REST /api/v1 --> NGINX[Nginx]
  MOB[Mobile app] -- HTTPS REST --> NGINX
  NGINX --> CORE[Core API]
  WEB -- WSS + JWT subprotocol --> RT[RT gateway]
  MOB -- WSS --> RT
  RT -- authorize channel --> CORE
  CORE -- publish --> REDIS[(Redis 8<br/>cache, broker,<br/>pub/sub, rate limits)]
  REDIS -- subscribe --> RT
  CORE -- service JWT, HTTPS/SSE --> AI[AI service]
  CORE --> PG[(PostgreSQL 17)]
  WK[Celery workers + beat] --> PG
  WK --> REDIS
  WK --> AI
  AI --> CHROMA[(Chroma 0.6)]
  CORE --> S3[(S3 / MinIO)]
  WK --> S3
  CORE --> CLAM[ClamAV]
  PR[PoC runtime] -- snapshots --> S3
  PR -- sandboxes --> REDIS
  CORE -- refresh snapshot --> PR
```

## 3. Module dependencies

Modules are built in number order. Arrows point from a module to the modules that depend on it.

```mermaid
flowchart LR
  PLAT[01 PLAT] --> AUTH[02 AUTH] --> ONBD[03 ONBD] --> PITCH[04 PITCH]
  PITCH --> POC[05 POC]
  PITCH --> MATCH[06 MATCH]
  PITCH --> ADVS[07 ADVS] --> MENT[08 MENT]
  MATCH --> NEGO[09 NEGO]
  ADVS --> NEGO
  NEGO --> CNTR[10 CNTR] --> LEGAL[11 LEGAL]
  CNTR --> FUND[12 FUND] --> MILE[13 MILE] --> DIST[14 DIST]
  DIST --> DASH[15 DASH] --> ASST[16 ASST]
  FUND --> MKT[17 MKT]
  POC --> MKT
  MKT --> ADMN[18 ADMN]
  DASH --> ADMN
  LEGAL --> ADMN
  ADMN --> MOB[19 MOB]
```

(Simplified: every module also depends on PLAT and AUTH. The full edge list is in `01-module-map.md` §2.)

## 4. Contract lifecycle (owned by CNTR, driven by LEGAL, FUND, MILE, DIST)

```mermaid
stateDiagram-v2
  [*] --> DRAFT
  DRAFT --> PENDING_SIGNATURES: send_for_signature (LEGAL)
  DRAFT --> TERMINATED: cancel
  PENDING_SIGNATURES --> AWAITING_FUNDING: envelope_completed (LEGAL webhook)
  PENDING_SIGNATURES --> TERMINATED: envelope_failed
  AWAITING_FUNDING --> COOLING_OFF: lump_sum_paid (FUND)
  AWAITING_FUNDING --> PARTIALLY_FUNDED: phase_paid (FUND)
  AWAITING_FUNDING --> TERMINATED: funding_defaulted
  PARTIALLY_FUNDED --> PARTIALLY_FUNDED: phase_paid
  PARTIALLY_FUNDED --> COOLING_OFF: final_phase_paid
  PARTIALLY_FUNDED --> TERMINATED: funding_defaulted
  COOLING_OFF --> ACTIVE: cooling_off_elapsed
  COOLING_OFF --> DISPUTED: dispute_raised (incl. cancellation request)
  ACTIVE --> ACTIVE: milestone_approved / distribution_completed
  ACTIVE --> COMPLETED: completed (MILE)
  ACTIVE --> DISPUTED: dispute_raised
  ACTIVE --> TERMINATED: terminated_mutual / terminated_admin
  DISPUTED --> ACTIVE: dispute_resolved_continue (ADMN)
  DISPUTED --> COOLING_OFF: dispute_resolved_continue (timer not elapsed)
  DISPUTED --> TERMINATED: dispute_resolved_terminate (ADMN)
  COMPLETED --> [*]
  TERMINATED --> [*]
```

Admin termination (`terminated_admin`) is allowed from every non-terminal state (CNTR-F06). Holds are a flag, not a state: `on_hold` blocks send-for-signature, cooling-off expiry, releases and payouts in any non-terminal state (CNTR-F09).

**Money path** (every contract): AWAITING_FUNDING creates the contract's held payment (FUND-F03); each phase is paid by ACH into it, with the 1% investor fee (FUND-F04/F05/F06); a verified succeeded charge drives the funding transition; an approved milestone with a CNTR authorization is released from the financial account to the startup connected account minus the 1% founder fee, then paid out manually (MILE-F05); refunds come from the held balance (FUND-F09). CrowdRaise never holds money in an account of its own (spec §16).

## 5. Hard boundary rules (spec §5.2), and where each is enforced

| Rule | Enforced in |
|---|---|
| AI output is untrusted; it never triggers payments, releases, signatures or transitions directly. | PLAT-F14 (schema validation); every AI-using feature persists output only after validation; transitions only via human action or deterministic rule. |
| Private-agent isolation (SEC-3). | NEGO-F06/F08/F10, LEGAL-F01/F05; party-scoped channels `room:{id}:party:{role}`. |
| The state machine is the only release authority. | CNTR-F07 tokens (incl. dispute-bound ones), consumed in MILE-F05 and MILE-F10. |
| Admins never see private agent or legal data (SEC-9). | ADMN rules; response-walk test in ADMN-F07. |
| Only accredited investors sign or fund; all investment money goes through the held payment (LI-9). | ONBD-F13 `require_accreditation`, LEGAL-F08, FUND-F04; PLAT-F20 / ADMN-F02 gate on `HELD_PAYMENTS_ENABLED`. |
| AI gives information only (LI-11). | PLAT-F14 tagging, PLAT-F17 `AiInfoDisclaimer`, ADVS, NEGO, ASST, MATCH rules. |
| PoC runtime isolated from Core data (SEC-PoC). | POC-F06 (snapshots only, no DB credentials), POC-F07 CSP. |
| External calls behind circuit breakers with timeouts. | PLAT-F09 provider registry. |
| Money is integer minor units; double-entry append-only ledger. | PLAT-F04, FUND-F01. |
| Inbound webhooks verified, replay-windowed, deduplicated. | LEGAL-F07, FUND-F05. |
