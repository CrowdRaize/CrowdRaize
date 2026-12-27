# ADMN module architecture (living document)

The Implementer updates this file after every feature: change the feature's node from `⬜ planned` to `✅ built`, add components, edges and data that really exist, and correct anything that differs from the plan. ADMN-F16 to F20 (web screens) are built by the frontend engineer and shown for context only.

## Test pattern for this module
Feature files do **not** ask for new automated tests (A-33). After ADMN-F15 the Implementer receives `tests/README.md`, which writes and runs every ADMN test, including every dispute outcome and forced provider failures. Then `admn.module.prompt.md` runs the pipeline checks.

## Rules from the spec that shape this module

| Rule | What it means here |
|---|---|
| Every admin route needs an active Admin, a verified second factor and an area | `ADMIN_BASE_PERMISSIONS` plus `HasAdminPermission`. One test walks every `/admin/*` route. |
| Every action has a reason (10 to 2,000 characters) and an audit row with before and after | No exceptions. |
| SEC-9 | No admin response contains agent output, positions, risk reports or briefings. Serializers are allow-lists. |
| SEC-11 | `coi.guard` runs before every case action. |
| SEC-10, D-14 | Money decisions **above** the threshold need a second, different Admin. |
| REL-7, D-17 | Decisions are applied once; one automatic retry, then an Admin confirms. |
| LI-8 | Decisions are platform decisions, not legal rulings. Every dispute response says so. |

## Module assumptions (ADMN-A1 …)
Rows marked **(owner)** should be confirmed by the project owner.

| ID | Assumption | Why |
|---|---|---|
| ADMN-A1 | Apps: `crowdraise.adminpanel` (overview, settings, conflicts, approvals, holds, monitoring) and `crowdraise.moderation`. The dispute workflow goes into the existing `crowdraise.disputes`. | `02-implementer-instructions.md` §4; the `Dispute` model is already there. |
| ADMN-A2 | Queues are registered by the owning app. | The overview must not import every module. |
| ADMN-A3 | Overview blocks an Admin may not see are left out, without an error. | One page for all roles. |
| ADMN-A4 | AI figures without a source are `null` and marked. | Flagged-document rate and regression score may not exist yet. |
| ADMN-A5 | Settings use `settings_service.set_many`; the launch gate stays there. | One validator. |
| ADMN-A6 | Connections are self, same startup, deal, contract, purchase, or declared. | SEC-11 list. |
| ADMN-A7 | Admins declare private connections themselves. **(owner)** | Admin accounts have no deals, so data alone rarely finds a conflict. |
| ADMN-A8 | One generic `ApprovalRequest` replaces `DisputeApproval`. | F08, F09, F11 and F13 need the same rule. |
| ADMN-A9 | "Above" means strictly greater than the threshold. | Wording of rule 6. |
| ADMN-A10 | Cases keep a snapshot of the reported content. | An edit must not hide evidence. |
| ADMN-A11 | Reporters must be able to see the target. | Stops probing for ids. |
| ADMN-A12 | A deal-message case shows two messages before and after. **(owner)** | Context without reading the whole deal. |
| ADMN-A13 | Owners never learn who reported. | Safety; the spec is silent. |
| ADMN-A14 | Hide and remove have the same effect except for pitches. | Other modules have one invisible state. |
| ADMN-A15 | Suspending needs the areas `moderation` and `accounts`. | Two rights are involved. |
| ADMN-A16 | Suspension also creates a `user` payout hold. | Rule 10; MILE's own check covers founders only. |
| ADMN-A17 | A reversed appeal undoes the content decision and the owner action. | "Final" decision of the second Admin. |
| ADMN-A18 | `disputes/workflow.py` is the only writer of `Dispute.status`. | Exactly-once needs one door. |
| ADMN-A19 | The dispute reason is visible at once; evidence only after the response window. The existing serializer and file rule are changed. | Rule in F06; the code shows both at once today. |
| ADMN-A20 | Cooling-off cancellations skip the response step. **(owner)** | The investor has an unconditional right to withdraw. |
| ADMN-A21 | At most 3 evidence requests per party. | Avoids endless cases. |
| ADMN-A22 | Deadlines are fixed when they start. | A settings change must not move running cases. |
| ADMN-A23 | Workspace serializers name every field. | SEC-9. |
| ADMN-A24 | The AI summary sees "Party A" and "Party B" and file names only. | Neutral and private. |
| ADMN-A25 | No code path reads the AI summary to decide. | §5.2 rule 1. |
| ADMN-A26 | Allowed outcomes per subject are a fixed table (F08). | MILE supports only some outcomes for releases. |
| ADMN-A27 | A whole-contract dispute can only continue or terminate. **(owner)** | A partial refund without a milestone would break the milestone totals. |
| ADMN-A28 | Money first, contract transition second. | Dispute-bound releases need DISPUTED. |
| ADMN-A29 | For release and purchase refunds the case stays `applying` during the automatic retry and returns to `under_review` after the second failure. | MILE's retry requires `applying`; rule 7 is met after the last automatic attempt. |
| ADMN-A30 | MILE and MKT emit `dispute.outcome_applied` and `dispute.outcome_failed`. | ADMN must know when a retry in another module ends. |
| ADMN-A31 | ADMN's `dispute_apply` executor (ref type `dispute`) wins over MILE's. | The contract step must follow a confirmed retry. |
| ADMN-A32 | After a partly applied decision only the retry is possible. | A different decision could move money twice. |
| ADMN-A33 | A contract on hold must be cleared before a release decision. | CNTR-A20. |
| ADMN-A34 | `continue` on `release`, `payout` and `purchase` counts as money-moving. | It lets held money go out. |
| ADMN-A35 | Returned payments and treasury moves are listed, not resolved, in F09. | They have their own retry path. |
| ADMN-A36 | Dismissing an unmatched payment stays limited to zero amounts. | FUND's rule. |
| ADMN-A37 | Holds are cleared one source at a time. | See F10. |
| ADMN-A38 | F10 stays 🟡 without `return` until LEGAL-F06 is built. | It wasn't in the code when this was written. |
| ADMN-A39 | Dispute and suspension holds can't be settled in F11. | They end with their own decision. |
| ADMN-A40 | A takedown can't be cleared while an appeal is possible. | Rule 9. |
| ADMN-A41 | Admins with `marketplace` can decide purchase disputes without `disputes`. | UC-A10. |
| ADMN-A42 | `IntegrationPaused` is a subclass of `ProviderUnavailable`, checked on every call. | Existing handlers keep working. |
| ADMN-A43 | Pausing covers `legal.signing.configured` and the AI service's web search. | Both bypass Core's provider registry. |
| ADMN-A44 | Paused money work waits without counting an attempt. | Otherwise a pause would use up the only automatic retry. |
| ADMN-A45 | Confirming a money retry needs the amount typed. | "Requires confirmation". |
| ADMN-A46 | `MoneyRetryRequest` stays in `funding`. | It already exists there. |
| ADMN-A47 | The audit export defaults to CSV; NDJSON stays. | Rule 13. |
| ADMN-A48 | A milestone release or refund decision counts as applied once it is posted. Later provider failures are retried by MILE or FUND and don't reopen the case. **(owner)** | That is how `apply_outcome` works; reopening could move money twice. Rule 7 reads more broadly. |
| ADMN-A49 | A decision whose release has to wait stays `applying` until it can be posted. | MILE posts a dispute-bound release only while the dispute is `applying`. |

## Open questions for the project owner

| ID | Question | Built until answered |
|---|---|---|
| ADMN-Q1 | Is self-declaration of conflicts (A7) enough for the pilot? | Yes. |
| ADMN-Q2 | `module.md` §9 names both "partner and SECP references" and "Stripe approval and counsel references" for the launch gate. | Stripe and counsel, as in rule 12 and the code. |
| ADMN-Q3 | Should a whole-contract dispute allow a partial refund? | No (A27). |
| ADMN-Q5 | Rule 7 says any provider failure returns the case to review. Is A48 acceptable for milestone disputes? | A48. |
| ADMN-Q4 | How long are dispute evidence and moderation snapshots kept? | No automatic deletion. |

## What ADMN uses from other modules

| Used | From | By |
|---|---|---|
| Settings, audit, jobs, provider registry, AI gateway | PLAT | F01, F02, F07, F14, F15 |
| Areas, 2FA, suspend and reactivate | AUTH | all, F05 |
| KYC count and conflict slot, accreditation | ONBD | F01, F03, F09 |
| Moderation services | PITCH, POC, NEGO, MKT | F04, F05, F12, F13 |
| `Dispute`, holds, transitions | CNTR | F06, F08, F10 |
| Review report, `return_to_parties` | LEGAL (**not built yet**) | F10 |
| Unmatched payments, refunds, retries | FUND | F09, F14 |
| `apply_outcome`, statements | MILE | F07, F08 |
| Payout holds, ref-type retries, reconciliation | DIST | F05, F08, F11, F14 |
| `for_assistant` | DASH | F07 |

If a name differs when you build, adapt the call site and record it in your report. If something does not exist at all, stop and report.

## Component diagram

```mermaid
flowchart TB
  subgraph AP["crowdraise.adminpanel"]
    F01[F01 overview + queues ⬜ planned]
    F02[F02 settings ⬜ planned]
    F03[F03 conflicts + approvals ⬜ planned]
    F09[F09 accreditation + unmatched ⬜ planned]
    F10[F10 contract holds ⬜ planned]
    F11[F11 payout holds ⬜ planned]
    F12[F12 PoC control ⬜ planned]
    F13[F13 marketplace control ⬜ planned]
    F14[F14 monitoring + pause ⬜ planned]
    F15[F15 audit viewer ⬜ planned]
  end
  subgraph MOD["crowdraise.moderation"]
    F04[F04 reports + cases ⬜ planned]
    F05[F05 decisions + appeals ⬜ planned]
  end
  subgraph DISP["crowdraise.disputes"]
    F06[F06 response + deadlines ⬜ planned]
    F07[F07 workspace + AI summary ⬜ planned]
    F08[F08 decide + apply once ⬜ planned]
  end
  WEB[F16 to F20 web - frontend engineer]
  F01 --> F02
  F01 --> F03
  F03 --> F04 --> F05 --> F12
  F03 --> F06 --> F07 --> F08 --> F09
  F03 --> F10
  F03 --> F11
  F06 --> F13
  F01 --> F14
  F01 --> F15
  F05 --> CONTENT[PITCH, POC, NEGO, MKT services]
  F08 --> MONEY[MILE, DIST, MKT appliers]
  F08 --> CNTR[CNTR transitions]
  F10 --> LEGAL[LEGAL-F06 - not built yet]
  F11 --> DIST[DIST payout holds]
  F14 --> REG[provider registry, FUND retries]
  WEB -.REST.-> F01
```

## Data model (planned)

```mermaid
erDiagram
  CONTENT_REPORT }o--|| MODERATION_CASE : "grouped into"
  MODERATION_CASE ||--o| ACCOUNT_WARNING : issues
  DISPUTE ||--o{ DISPUTE_EVIDENCE_REQUEST : requests
  DISPUTE ||--o{ DISPUTE_EVIDENCE : collects
  DISPUTE ||--o{ APPROVAL_REQUEST : "second approval"
  DISPUTE ||--o| OUTCOME_APPLICATION : "applied once (MILE)"
  USER ||--o{ DECLARED_CONNECTION : declares
  PAYOUT_HOLD ||--o{ HOLD_DOCUMENT_REQUEST : asks
  APPROVAL_REQUEST {
    uuid id PK
    string action
    string target_type
    uuid target_id
    bigint amount_minor
    json payload
    uuid requested_by
    uuid decided_by
    string status "pending|approved|rejected|cancelled|expired"
  }
  MODERATION_CASE {
    uuid id PK
    string target_type
    uuid target_id
    json snapshot
    string status "open|decided|appealed|closed"
    string decision "keep|hide|remove"
    string owner_action "none|warn|suspend"
  }
  DISPUTE_EVIDENCE_REQUEST {
    uuid id PK
    string party
    text message
    datetime due_at
    datetime answered_at
  }
  INTEGRATION_PAUSE {
    uuid id PK
    string integration
    string reason
    datetime paused_at
    datetime resumed_at
  }
```

## Queues

| Queue | Area | Feature |
|---|---|---|
| `kyc`, `escalated_milestones`, `listings` | `kyc`, `contracts`, `marketplace` | F01 |
| `approvals` | area of the action | F03 |
| `moderation`, `appeals` | `moderation` | F04, F05 |
| `disputes` | `disputes` | F06 |
| `unmatched_payments`, `accreditations` | `payouts`, `kyc` | F09 |
| `contract_holds` | `contracts` | F10 |
| `payout_holds` | `payouts` | F11 |
| `poc_upgrades` | `poc` | F12 |
| `purchase_disputes` | `marketplace` | F13 |
| `money_retries`, `failed_jobs` | `monitoring` | F14 |

## Beat tasks, notification types and AI (planned)

| Item | Feature |
|---|---|
| Beat: expire approvals (daily), close cases (daily), `disputes.process_deadlines` (15 min), `disputes.finish_applied` (15 min) | F03, F05, F06, F08 |
| New types `report.created`, `moderation.appealed`, `payout.documents_requested` | F04, F05, F11 |
| AI task `dispute_summary`: tier chat, class `essential`, no scope | F07 |
