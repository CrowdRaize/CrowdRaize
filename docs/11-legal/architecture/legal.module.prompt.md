# Module: Legal Context Agent & E-Signature (LEGAL)

## 0. Instructions to the Implementer
All features of this module are implemented and tested. Do not add features. Your job: run end-to-end pipeline checks across the features, finalise the architecture file, and write the module report.
Before starting, confirm that every backend feature in `progress.md` is ✅ **and** that the LEGAL test README row is ✅ with its gate met (LEGAL-T01 … LEGAL-T99 passing). Rows marked FE are the frontend engineer's. If anything is missing, stop and report.
The module's tests live in `tests/README.md` (A-33). This file adds only the cross-feature pipeline checks in Section 4.

## 1. Module Overview
LEGAL gives each party private legal risk guidance, drafts the contract from the confirmed Deal Summary (in the pilot, a lawyer-approved template filled by code), proves every number matches, collects two-party approval, sends it for e-signature through BoldSign (fake in tests and demo), accepts only verified webhooks, stores the signed PDF with its hash and keeps an immutable deal record. Everything AI-written is labelled and information only (LI-1, LI-11).

### Final public interface
- **HTTP (Core, `/api/v1`)**: `POST|GET /deals/{id}/legal/risk`, `POST /deals/{id}/legal/risk/questions`, `GET /contract-templates`, `/admin/contract-templates*` (Super Admin), `POST|GET /contracts/{id}/draft`, `GET /contracts/{id}/versions`, `GET /contracts/{id}/pdf`, `POST /contracts/{id}/approve`, `POST /contracts/{id}/request-changes`, `GET /contracts/{id}/briefing`, `POST /contracts/{id}/send`, `POST /contracts/{id}/signing-url`, `GET /contracts/{id}/signatures`, `POST /webhooks/esign`, `GET /contracts/{id}/record`.
- **Python**: `legal.template_terms(instrument)`, `legal.return_to_parties(contract, reason, actor)`, `legal.get_review_report(contract)`, `drafting.register_post_step`, `finalize.register_step`.
- **Provider** `esign`: `BoldSignESign`, `FakeESign`. **Beat**: `legal.expire_envelopes` (15 min), `legal.reconcile_envelopes` (hourly). **Commands**: `verify_deal_records`.
- **Events**: `contract.draft_ready`, `contract.approved`, `contract.changes_requested`, `contract.sent_for_signature`, `contract.signed`, `legal.briefing_ready`, `legal.review_hold_applied`, `legal.version_created`.

### How other modules consume it
NEGO calls `legal.template_terms`. ADMN-F10 uses `legal.get_review_report`, `legal.return_to_parties` and `contracts.clear_hold`; ADMN-F19 builds the template screens on `/admin/contract-templates`. FUND reacts to `contract.state_changed` → `AWAITING_FUNDING`. The frontend builds LEGAL-F11 on `GET /api/v1/schema`. MOB-F06 reads the record.

## 2. Feature Index

| Order | ID | Feature | Prompt file |
|---|---|---|---|
| 1 | LEGAL-F01 | Private legal risk analysis and Q&A | [features/LEGAL-F01-private-legal-risk-analysis-and-q-a.prompt.md](features/LEGAL-F01-private-legal-risk-analysis-and-q-a.prompt.md) |
| 2 | LEGAL-F02 | Contract template library and counsel approval | [features/LEGAL-F02-contract-template-library-and-counsel-approval.prompt.md](features/LEGAL-F02-contract-template-library-and-counsel-approval.prompt.md) |
| 3 | LEGAL-F03 | Contract drafting: template-only and full modes | [features/LEGAL-F03-contract-drafting-template-only-and-full-modes.prompt.md](features/LEGAL-F03-contract-drafting-template-only-and-full-modes.prompt.md) |
| 4 | LEGAL-F04 | Numeric verification and template diff check | [features/LEGAL-F04-numeric-verification-and-template-diff-check.prompt.md](features/LEGAL-F04-numeric-verification-and-template-diff-check.prompt.md) |
| 5 | LEGAL-F05 | Contract PDF, approval and request changes | [features/LEGAL-F05-contract-pdf-approval-and-request-changes.prompt.md](features/LEGAL-F05-contract-pdf-approval-and-request-changes.prompt.md) |
| 6 | LEGAL-F06 | AI review hold before signature | [features/LEGAL-F06-ai-review-hold-before-signature.prompt.md](features/LEGAL-F06-ai-review-hold-before-signature.prompt.md) |
| 7 | LEGAL-F07 | Per-party briefings | [features/LEGAL-F07-per-party-briefings.prompt.md](features/LEGAL-F07-per-party-briefings.prompt.md) |
| 8 | LEGAL-F08 | E-sign provider and send for signature | [features/LEGAL-F08-e-sign-provider-and-send-for-signature.prompt.md](features/LEGAL-F08-e-sign-provider-and-send-for-signature.prompt.md) |
| 9 | LEGAL-F09 | E-sign webhooks and signature completion | [features/LEGAL-F09-e-sign-webhooks-and-signature-completion.prompt.md](features/LEGAL-F09-e-sign-webhooks-and-signature-completion.prompt.md) |
| 10 | LEGAL-F10 | Structured deal record | [features/LEGAL-F10-structured-deal-record.prompt.md](features/LEGAL-F10-structured-deal-record.prompt.md) |
| — | LEGAL-F11 | Web legal panel, draft and signing (FE) | frontend engineer |
| — | Tests | LEGAL test README | [tests/README.md](tests/README.md) |

## 3. Final Architecture

Update `architecture/legal-module.md` so every backend node is ✅ and matches the code, then copy its final component and ER diagrams here. The major flows to show:

```mermaid
sequenceDiagram
  title Flow A: agreed deal → signed contract
  participant N as NEGO deal.agreed
  participant C as CNTR contract (DRAFT)
  participant J as Draft job
  participant P as Parties
  participant E as E-sign provider
  N->>C: contract.created
  C->>J: auto draft (template fill + review)
  J->>P: contract.draft_ready + briefings
  P->>P: approve same version
  P->>E: send (accreditation checked)
  E->>C: signed webhook → finalize → AWAITING_FUNDING
```

```mermaid
sequenceDiagram
  title Flow B: high-risk review → admin → return
  participant J as Draft job
  participant H as hold step
  participant A as Admin (ADMN)
  participant P as Parties
  J->>H: review has a high issue
  H->>P: contract.held (source only)
  A->>H: get_review_report
  A->>P: return_to_parties → deal reopened
```

## 4. Full-Pipeline Checks

Write these as `apps/core/crowdraise/legal/tests/test_legal_pipeline.py` (real Postgres, Redis, `drain()`, fake providers).

| ID | Journey | Expected |
|---|---|---|
| P01 | Deal agreed → contract created → auto draft (equity template) → both approve → send → both sign through the fake page → finalize | Contract `AWAITING_FUNDING`; DealRecord exists; signed PDF hash matches; numbers in the PDF text equal the summary; every step audited with ids only |
| P02 | Same journey with the SAFE fixture and with `full` mode | Both complete; `full` mode shows ≤ 2 rounds |
| P03 | Wrong number injected into a version (SQL on a copy of the content) | Approve and send both return `422 numeric_mismatch`; nothing sent |
| P04 | Request changes after approval | Contract cancelled, deal `open`; new summary → new contract → new draft; old versions and approvals unchanged |
| P05 | High-risk review → hold → admin return | Send blocked with `409 contract_on_hold`; `return_to_parties` reopens the deal; parties never saw issue text |
| P06 | Investor accreditation expires between approval and send; and between send and signing | `403 accreditation_required` at both points; renewal allows continuing |
| P07 | Forged, stale and duplicate webhooks during a live signing | No state change; the real event completes the flow |
| P08 | Declined signature | Contract `TERMINATED`; both notified; record not created |
| P09 | Privacy sweep over a full run | Founder and investor each see only their own risk report, Q&A and briefing; admin sees contract, review report, record only |
| P10 | Template change after drafting | Retire and re-version the template mid-flow; the contract still verifies against its pinned version |
| P11 | OpenAPI contract | `GET /api/v1/schema` validates; LEGAL operations match the frontend spec API table for module 11 (differences reported) |
| P12 | Regression | `make test` | All earlier module tests and all LEGAL tests pass |

## 5. Implementation Steps
1. Write the pipeline checks, reusing the README fixtures.
2. Run them. For each failure, find the real defect, fix it in the owning feature's code in the smallest way, and add a regression test next to the README tests (ID `LEGAL-T10x`).
3. Re-run until the pipeline checks and the full suite are green.
4. Update `architecture/legal-module.md` (everything ✅), `progress.md` (module row ✅) and fill the report below.

## 6. Definition of Done
- [ ] All pipeline checks P01–P12 written and passing; full backend suite green
- [ ] `architecture/legal-module.md` shows every backend node ✅ and matches the code
- [ ] `progress.md`: every backend row, the test README row and the module row ✅
- [ ] Assumptions LEGAL-A1 … A16 reviewed; LEGAL-A3 (snapshot shape) and LEGAL-A9 (contract creation without a template) resolved or reported
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 7. Module Report

Pipeline checks: P01, P04, P06 and P09 are in `test_legal_pipeline.py`. P03, P05, P07, P08 and P10 are covered by the feature tests. P02 (the SAFE fixture) was not written. The figures, deviations and limits are in `tests/README.md` section 10 and in section 9 of each feature file.

**For ADMN:** `legal.get_review_report` and `legal.return_to_parties` check no permission; require the `contracts` area. **For FUND:** nothing changed, a signed contract is `AWAITING_FUNDING`. **Web (LEGAL-F11):** `apps/web/src/features/legal`. The private panel is in the deal room and on the contract page; `/contracts/:id/draft`, `/contracts/:id/briefing` and `/contracts/:id/signing-complete` are new pages; the deal record is on the contract page. The return page only reads what the server recorded.
