# CrowdRaise: Overview

Product: **CrowdRaise**  ·  Slug: `crowdraise`  ·  Source: `CrowdRaise_Product_Spec_v1.5.md` (referred to below as "the spec"; section numbers like §8 M5 point into it). v1.5 includes the Admin addendum (M15), the shared-runtime PoC (M16), the pilot rules (§1.3–§1.5), the US market and accredited-investor rules (`[US]`), the document quality system (`[QA]`, Appendix E) and held payments on Stripe Connect with a 1% + 1% platform fee (`[PAY]`, §16).
Prompt set version: Phase 1 (decomposition), rebuilt from spec v1.5 on 2026-12-02. Earlier plans are kept in `archive/v1.0/` and `archive/v1.3/` of the project files.

## 1. Product summary

CrowdRaise is an AI-powered startup investment and contract-management platform for US founders and **accredited investors** (SEC Regulation D Rule 506(c)), priced in USD (spec §1, §1.4). It covers the full lifecycle in one product:

registration → AI onboarding, identity verification and accredited-investor verification → conversational pitch → generated feasibility report, deck, proposal and executive summary → versioned project context file → live PoC on a shared runtime with a studio → matchmaking → hybrid-RAG advisory and due diligence → real-time negotiation with private AI agents → structured deal summary → legal risk review, briefings and multi-agent contract drafting → e-signature → nine-state contract state machine → held payment funding by ACH (lump-sum or phased) → cooling-off → milestone releases → P&L reports → investor distributions → live Jira/Notion progress monitoring → investor assistant → founder mentorship → agentic marketplace → Admin Panel with dispute resolution → Flutter mobile app.

The seven differentiators in spec §1.10 must all be demonstrable. Each maps to a module: AI pipeline (PITCH), multi-agent negotiation (NEGO), hybrid RAG with confidence routing (ADVS), state machine with tamper-evident audit (CNTR + PLAT), live progress via MCP (DASH), PoC to a public URL (POC), per-contract held-payment isolation (FUND: one Stripe Treasury financial account per contract, demonstrated on the fake payment provider and Stripe test mode in the FYP demo, spec §16).

## 2. Architecture decisions (confirmed by Abbas, 2026-11-30)

| # | Decision | Effect on the prompts |
|---|---|---|
| AD-1 | **New build** from the spec. The existing repo in spec Appendix A is not reused. | Every feature creates its code. Appendix A is information only. |
| AD-2 | **Chroma 0.6** vector store. Real-time through a **FastAPI WebSocket gateway + Redis Pub/Sub** (resolves spec D-6). | ADVS, MENT and NEGO use Chroma. The gateway is `apps/realtime`. |
| AD-3 | **Embedding provider is not decided** (spec D-7 stays open). | Code goes through an `EmbeddingProvider` interface with a deterministic fake. A real adapter is plugged in later by config (`EMBEDDING_PROVIDER`). |
| AD-4 | **Stripe is integrated later** (spec D-3/D-4). | All money flows go through a `PaymentProvider` interface with a full `FakePaymentProvider` (held payments per contract, ACH payment requests and returns, signed webhooks, refunds, connected accounts, transfers, manual payouts). The target is Stripe Connect + one Stripe Treasury financial account per contract (spec D-38); that adapter (test mode first) is a later, separate piece of work. CrowdRaise never holds money in an account of its own. |
| AD-5 | **React** frontend. Interpreted as **React 19 + Vite + TypeScript SPA** (not Next.js; the spec's "Next.js" reading of "React 15.3" is replaced). | `apps/web`. Each module ends with its own web UI features so it works end to end in a browser. |
| AD-6 | Test tooling: "best possible option". | pytest, pytest-django, factory_boy, time-machine, respx on real Postgres 17; pytest + httpx for FastAPI; Vitest + Testing Library + MSW; Playwright for E2E; flutter_test + integration_test + mocktail. |

## 2a. Pilot operating rules (spec §1.3, decided by Abbas 2026-11-30)

The build targets the FYP demo first, then a closed pilot, then public launch. These rules are platform settings (PLAT-F20), changed only by a Super Admin and audited (ADMN-F02). Every module honours them.

| Switch | Pilot value | Effect |
|---|---|---|
| `HELD_PAYMENTS_ENABLED` | `false` in the FYP demo; `true` in the pilot | Every contract is funded by ACH into its own held payment and released by milestone (FUND, MILE). Setting it `true` requires a Super Admin to record `stripe_approval_ref` and `counsel_opinion_ref` first (`422 launch_gate_not_met`, ADMN-F02). The pilot uses real money; the FYP demo uses the fake provider or Stripe test mode (spec §16). |
| `platform_fee_investor_pct` / `platform_fee_founder_pct` | `1.00` / `1.00` | Investor fee added to each payment; founder fee deducted from each milestone release. Copied into the contract at signing. Not controlled by `CHARGING_ENABLED` (D-35, D-39). |
| `accreditation_valid_days` | `90` | Investors need a current accreditation to sign or fund (ONBD-F13). |
| `payout_change_hold_hours` | `72` | Releases pause after a startup changes its payout account (MILE-F11). |
| `quality_thresholds` | weighted ≥ 3.5, no dimension < 3, grounding ≥ 4 | Document and PoC spec quality gate (PITCH-F12, POC-F15; D-32 open). |
| `LEGAL_DRAFTING_MODE` | `template_only` | Contracts come only from 2–3 lawyer-approved US templates; code fills placeholders, the AI writes only `free_text` placeholders (LEGAL-F02/F03, LI-10). |
| `CHARGING_ENABLED` | `false` | Marketplace, hosted runs and PoC credits are free with quotas (MKT, POC). The platform fee is still charged. |
| `AI_MONTHLY_BUDGET` | to be set (open) | Monthly cap with the degradation order of spec §10 COST-2 (PLAT-F21). |
| `UPGRADE_TIER_ENABLED` | `false` | PoC upgrade tier needs supervisor sign-off (D-19). |

Pilot staffing: at least 3 active Admins with no connection to any pilot party (ADMN-F01 warns otherwise). The build-now versus build-later split is deliberately not part of the spec or of this plan. Every module is in the plan; the order is the build order.

## 3. Assumptions

These fill gaps in the spec. They are binding for the Implementer until changed with `Revise`. Spec `[A]` items are adopted as stated unless listed here differently.

| ID | Assumption | Source |
|---|---|---|
| A-01 | Modules are re-coded for build order (see `01-module-map.md`). Spec M-numbers are kept in each module.md for traceability. M7 and M8 are mutually dependent in the spec; they are split into CNTR (state machine, holds, dispute records), FUND (ledger, held payments, funding, fees, refunds), MILE (milestones, releases) and DIST (P&L, distributions, payout holds) so every module depends only on earlier ones. M16 is POC, right after PITCH. M15 is split: admin roles, 2FA and the Admin Panel shell go into AUTH (so earlier admin screens such as KYC have them), the KYC console stays in ONBD, and everything else is ADMN after MKT. | §14 dependency order |
| A-02 | The contract state machine publishes a domain event `contract.state_changed` on every transition. Later modules (FUND, MILE, DIST) attach their side effects (create held payment, send ACH funding instructions, refund) as event handlers. The state machine itself never calls payment code. | §5.2 rule 3, §9 |
| A-03 | All external services sit behind provider interfaces with a fake implementation used by tests and by `PROVIDER_MODE=fake` in development: LLM, embeddings, web search (Tavily), payments (Stripe), e-sign (BoldSign), email (Resend), push (FCM), file malware scan (ClamAV), identity checks, PoC hosting, Jira/Notion MCP, OAuth (Google/LinkedIn/Atlassian/Notion). The planned real-provider set includes Tavily, BoldSign, Resend, FCM, ClamAV, MCP and OAuth providers. Stripe and embeddings are left as empty slots (AD-3, AD-4). | §5.2 rule 4 |
| A-04 | LLM: Anthropic Claude through LangChain (`langchain-anthropic`) and LangGraph. Model id is configured per task in `AI_MODEL_<TASK>` env vars with the spec §4 defaults (`claude-opus-5-5` long-form, `claude-sonnet-5-5` chat/agents, `claude-haiku-5-5` classification). Tests never call a real model. | §4, D-5 |
| A-05 | Currency is USD only; every contract has one ISO-4217 currency (LI-6). The FYP demo runs on the fake provider or Stripe test mode. | D-4, §16 |
| A-06 | Python 3.12, uv for dependency management, ruff + mypy. Node 22, pnpm 9. Flutter 3.3x stable, Riverpod + go_router + dio. | not in spec |
| A-07 | Web server state: TanStack Query 5. Client state: Zustand 5 (spec). | not in spec |
| A-08 | Contract states use the names in spec §9: `DRAFT, PENDING_SIGNATURES, AWAITING_FUNDING, PARTIALLY_FUNDED, COOLING_OFF, ACTIVE, DISPUTED, COMPLETED, TERMINATED`. | §9 [A] |
| A-09 | Platform fee 1% from the investor (added to each payment) and 1% from the founder (deducted from each milestone release), rounded half up, fixed at signing, charged in the pilot; the investor fee on refunded money is refunded and no founder fee is taken on it. Marketplace fee 10% and per-run fees only with `CHARGING_ENABLED=true`. Marketplace refund window 14 days. | D-35, D-39 |
| A-10 | Hosted marketplace runs are billed from **prepaid credits** (D-12 default) once charging is on; in the pilot they are free with a quota of 100 runs per user per month. | D-12, D-25 |
| A-11 | Identity verification: automated pre-checks behind `IdentityCheckProvider` (fake now) plus mandatory manual admin review path (D-8 default). | D-8 |
| A-12 | Unpaid installment past grace → contract `TERMINATED` and the held balance refunded (D-9 default). Cooling-off 14 days (D-10 default). A cooling-off cancellation opens a dispute that an Admin confirms (D-18). | D-9, D-10, D-18 |
| A-13 | Distribution formula per spec §8 M8.6 "simpler default" `investor_amount = distributable × equity_pct` for equity, `revenue × profit_share_pct` for revenue share; SAFE/convertible note contracts receive no distributions until converted (D-11 open). | D-11 |
| A-14 | PoCs run on one shared runtime (`apps/poc-runtime` + `apps/poc-web`) on a separate origin `POC_BASE_URL` (default `https://poc.crowdraise.app/<poc_id>`). The runtime reads published snapshots only and never touches the Core DB. The upgrade tier's containers go through `PocContainerProvider` (fake only now). | §8 M16 |
| A-15 | Users must be US residents and startups US-incorporated (`FINANCIAL_SUPPORTED_COUNTRIES = US`). Investors must hold a current accredited-investor verification (90 days) from an `AccreditationProvider` (fake now; D-36 open); self-certification is never accepted. The founder files Form D; CrowdRaise only reminds and records it. | LI-5, LI-9, §1.4 |
| A-16 | One Deal per (startup, investor); several investors per startup each get their own contract (D-1). Phased funding = investor installments and milestones = releases to the founder (D-2). | D-1, D-2 |
| A-17 | Prompt files live in the code repo at `docs/prompts/` so the Implementer can update architecture files, progress tables and Implementation Reports in place. | workflow |
| A-18 | Admin users are created only by a management command (`createadmin --super`) or by a Super Admin invite; there is no public admin registration. Every admin must enrol TOTP before using the Admin Panel. | §2 Admin, SEC-8 |
| A-19 | Each milestone release transfers `release_amount − founder fee` to the startup connected account and posts the fee to `platform_fees`, so Σ releases + Σ founder fees = investment and the held balance ends at exactly 0 (spec §8.5.4 invariant). | §8 M8.3, §8.5.4 |
| A-20 | Operating switches and thresholds live in `PlatformSetting` and are read only through `settings.get` (§2a). Tests run both drafting modes and both values of `HELD_PAYMENTS_ENABLED`. | §1.3 |
| A-21 | CNTR owns one generic `Dispute` record and a subject registry. MILE (`milestone`, `release`), DIST (`payout`) and MKT (`purchase`) register their subjects with window and freeze functions; ADMN owns the workflow and decisions. | §8 M7.7, M15.6 |
| A-22 | "On hold" is a flag (`on_hold`, `hold_source`), not a tenth state (D-13). | D-13 |
| A-23 | Every money movement (refund, payout, transfer, dispute application) is retried automatically **once**; a second failure waits for Admin confirmation (`MoneyRetryRequest`). This replaces the v1.0 plan's 5-attempt backoff. | D-17, REL-7 |
| A-24 | Removed in v1.5 (off-platform defaults; the off-platform mode no longer exists). See A-28. | — |
| A-25 | POC credits: POC defines a `CreditSpender` slot; MKT fills it. While charging is off, the free quotas are hard limits and upgrades go through Admin approval only. | D-20, D-22, D-25 |
| A-26 | A P&L consistency flag holds every allocation of that report's distribution; an investor challenge holds only that investor's allocation. | FR14.1.13 |
| A-27 | Admin permission areas: kyc, moderation, accounts, disputes, contracts, payouts, marketplace, poc, monitoring, audit. Super Admin has all and alone manages admins and settings. | SEC-7 |
| A-28 | Held payments: one `HeldPayment` per contract (Stripe Treasury financial account + one `transfer_group`), created on AWAITING_FUNDING. Investments are paid only by ACH Direct Debit (cards and PayPal are for marketplace purchases only); the investor bears processing costs. Only a succeeded charge counts; an ACH return reverses the postings; unmatched payments go to Admin monitoring and never change contract state. Releases go from the financial account to the startup connected account, then a manual payout. | D-37, D-38, §1.4 |
| A-29 | AI is information only (LI-11): advisory, assistant, mentor, matching and negotiation outputs never give personalized investment recommendations and show the `AiInfoDisclaimer`. Negotiation reports overlap or no overlap per deadlocked term, never numbers or a midpoint. | LI-11 |
| A-30 | Personal data (names, emails, SSN/EIN, bank details, ID numbers) never goes into the audit log; entries reference ids only. | §6 audit |
| A-31 | Work split (Abbas, 2026-12-02): the frontend engineer builds `apps/web` from the frontend spec; features marked (FE) in the module map get no Implementer prompt file. The Implementer builds Core, the AI service, the real-time gateway, workers, the PoC runtime and infrastructure, and never writes `apps/web` code. The API contract for the frontend is the OpenAPI 3 schema served at `GET /api/v1/schema` (drf-spectacular) plus the WebSocket message shapes in `02-implementer-instructions.md` §5.10. Shared UI texts (AI-generated label, LI-11 information-only disclaimer, legal disclaimer) are served by `GET /api/v1/config` so web and mobile show the same wording. | workflow |

## 4. Open questions (do not block Phase 1)

| # | Question | Default used until answered |
|---|---|---|
| Q-1 | Which embedding provider and model? (AD-3) | Fake provider; dimension configurable via `EMBEDDING_DIM` (default 1024). |
| Q-2 | Does the 1% + 1% transaction-based platform fee require SEC broker-dealer registration, or a fee change? (D-35, spec open question 3; deferred to counsel) | Fee built and charged as specified; counsel answer is a public-launch gate. |
| Q-3 | Distribution formula and supported instruments (D-11). | A-13; one formula per instrument. |
| Q-4 | Do held payments on Stripe Connect need a licensed escrow or custody provider or money-transmitter licensing? Does Stripe approve this use? (spec open questions 3, 5) | Not needed by the code; `stripe_approval_ref` and `counsel_opinion_ref` gate `HELD_PAYMENTS_ENABLED`. |
| Q-5 | Stripe holding and refund time limits for long milestones, and ACH limits and return windows (spec §16, D-37). | Fake provider has no limits; FUND keeps the limits as settings to fill in later. |
| Q-6 | KYC image deletion period after account closure (spec open question 1). | 90 days. |
| Q-7 | Monthly AI and hosting budget amount and currency (open question 2). | Unset; alerts off; the admin overview warns. |
| Q-8 | Quality checker thresholds, checker model, and whether a flagged document may be published (D-32, D-33, D-34). | Weighted ≥ 3.5, no dimension < 3, grounding ≥ 4; `claude-sonnet-5-5` for documents and `claude-haiku-5-5` for the PoC fit check (configurable); the founder may publish a flagged document after confirming the notes, and investors never see scores. |
| Q-9 | Which accreditation provider? (D-36) | `FakeAccreditationProvider`. |
| Q-10 | Which 2–3 instruments the pilot templates cover, and which US securities lawyer approves them; which pilot partner network. | Fixture templates for equity and SAFE in tests only. |
| Q-11 | Supervisor sign-off for the PoC upgrade tier (D-19). | Flag off. |
| Q-12 | Web hosting: Vercel (spec) still fine for a Vite SPA? | Yes, as a static build. |

## 5. Glossary

Terms follow spec §2. Additional terms used in these prompts:

| Term | Meaning |
|---|---|
| Core | The Django 5.2 + DRF API (`apps/core`). System of record. The only component that moves money or changes contract state. |
| AI service | The FastAPI service (`apps/ai`). Stateless for business data; never writes the Core DB. |
| RT gateway | The FastAPI WebSocket gateway (`apps/realtime`) fanning out Redis Pub/Sub channels. |
| Provider | An adapter behind an interface for an external service. Every provider has a `Fake…` twin. |
| Domain event | A row in the outbox (`outbox_event`) that Celery dispatches to registered handlers and to notifications. |
| Release authorization | A single-use token issued by CNTR for (contract, milestone, amount), or bound to a dispute decision. Required by every milestone release (§5.2 rule 3). |
| Held payment | The contract's funds held in its own Stripe Treasury financial account (fake: a per-contract ledger account) until a milestone release. Not legal escrow (spec §16). |
| Milestone release | A transfer of an approved milestone's amount, minus the founder fee, from the held payment to the startup's connected account, followed by a manual payout. |
| Platform fee | 1% from the investor on each payment plus 1% from the founder on each release (D-35). |
| Accreditation | Third-party verification that an investor is accredited under Rule 501(a); valid 90 days. |
| Quality gate | The Appendix E checks (rubric score, grounding, regression set) that documents and PoC specs must pass. |
| Admin Panel | The separate web-only route tree `/admin` (UI-8) for admins with 2FA. |
| PoC spec | The structured `poc_spec.v1` JSON the shared runtime renders. |
| Party | `founder` or `investor` within one Deal or Contract. |
| Implementer | The LLM that executes the feature prompt files one at a time. |
| Implementation Report | Section 9 of each feature file, filled in by the Implementer with what was really built. |
| ⬜ / 🟡 / ✅ | Planned / in progress / done (with all tests green). |
