# Module 11 LEGAL: Legal Context Agent & E-Signature

Build order: **11** of 19  ·  Code: `LEGAL`  ·  Features: 11  ·  Spec source: M6 (FE-1–FE-4; FR6.1.1–6.1.4; BO-6; UIFR7.1–7.3; USE-3; LI-1; SEC-3); FR14.1.12 [ADM]; LI-10, D-26 template-only [ST]; [US] template rules, US jurisdiction

Status: feature prompt files generated (Phase 2 and 3). 1 feature(s) marked (FE) are built by the frontend engineer from the frontend spec and get no Implementer prompt file; the backend features provide every API they need.

## 1. Purpose

Help each party understand legal risk privately during and after negotiation, draft the contract from the confirmed Deal Summary with a multi-agent pipeline plus a deterministic numeric check, give each party a private plain-English briefing, and run e-signature through BoldSign so signed contracts move to funding — all labelled as informational drafts, not legal advice.

## 2. Scope

- Private per-party legal risk analysis and follow-up Q&A (FR6.1.1, UIFR7.1).
- Drafting in two modes (`LEGAL_DRAFTING_MODE`): `template_only` (pilot default; fill a lawyer-approved template) and `full` (risk → draft → independent review → redraft, ≤2 rounds) (FR6.1.3, BO-6, LI-10).
- Deterministic numeric verification blocking send on any mismatch.
- Contract PDF rendering, two-party draft approval, request changes (back to negotiation).
- Per-party private briefings (FR6.1.2).
- `ESignProvider` with BoldSign adapter + fake; send for signature; verified webhooks; signed PDF storage (FR6.1.4, UIFR7.3).
- Immutable structured deal record (summary + contract version + signed PDF hash + signature records).
- Web legal panel, draft viewer, approval, send for e-sign, signing status, briefing.
- Contract template library with counsel approval records and pinned versions (§8 M6.7).
- AI-review hold before signature (FR14.1.12).

### Not in scope

- Regulated legal services (§1.2).
- Contract state rules (CNTR).
- Funding after signature (FUND).

## 3. Dependencies

| Module | What this module uses from it |
|---|---|
| 01 PLAT (Platform Foundation) | LLM gateway, jobs, files, audit, idempotency |
| 02 AUTH (Authentication & Authorization) | permissions |
| 09 NEGO (Assisted Chat Mode / Negotiation) | deals, summaries, party channels |
| 10 CNTR (Contract Core & State Machine) | contract entity and transitions |
| 03 ONBD (Profile Onboarding & User Verification) | accreditation check before signing (ONBD-F13) |

Used by: ADMN, MOB

## 4. User stories

- As either party, I see a private list of legal risks per term with severity and plain-English guidance, and I can ask follow-up questions.
- As both parties, we receive a complete contract draft generated from our confirmed summary in which every number matches exactly.
- As either party, I approve the draft or request changes, which sends us back to negotiation.
- As either party, I read my own private briefing on my protections, obligations, risks and deadlines.
- As both parties, we sign through BoldSign; the contract moves to funding only when BoldSign confirms completion.

## 5. Features

Ordered so each feature depends only on earlier features (in this module or in earlier modules).

| # | ID | Feature | Size | Depends on | Spec |
|---|---|---|---|---|---|
| 1 | LEGAL-F01 | Private legal risk analysis and Q&A | M | NEGO-F12, PLAT-F14 | FR6.1.1, UIFR7.1 |
| 2 | LEGAL-F02 | Contract template library and counsel approval | M | LEGAL-F01, AUTH-F10, PLAT-F12 | §8 M6.7, LI-10, D-26 |
| 3 | LEGAL-F03 | Contract drafting: template-only and full modes | L | LEGAL-F02, CNTR-F01, PLAT-F08 | FR6.1.3, BO-6 |
| 4 | LEGAL-F04 | Numeric verification and template diff check | S | LEGAL-F03 | FR6.1.3 step 5 |
| 5 | LEGAL-F05 | Contract PDF, approval and request changes | M | LEGAL-F04, CNTR-F06 | FR6.1.3 output |
| 6 | LEGAL-F06 | AI review hold before signature | S | LEGAL-F05, CNTR-F09 | FR14.1.12, UC-A8 |
| 7 | LEGAL-F07 | Per-party briefings | M | LEGAL-F05 | FR6.1.2, USE-3 |
| 8 | LEGAL-F08 | E-sign provider and send for signature | M | LEGAL-F05, PLAT-F09, PLAT-F05, LEGAL-F06, ONBD-F13 | FR6.1.4, SI-4 |
| 9 | LEGAL-F09 | E-sign webhooks and signature completion | M | LEGAL-F08 | FR6.1.4, CI-2, SEC-5 |
| 10 | LEGAL-F10 | Structured deal record | S | LEGAL-F09 | FR6.1.4 |
| 11 | LEGAL-F11 | Web legal panel, draft and signing (FE) | M | LEGAL-F10, LEGAL-F07, CNTR-F08 | UIFR7.1–7.3 |

### LEGAL-F01: Private legal risk analysis and Q&A  (M)

- **Description:** Per-party legal risk agent over current terms or the summary (US federal + Delaware by default) with severity and plain-English guidance, plus follow-up questions; delivered on the party channel.
- **Inputs:** `POST /deals/{id}/legal/risk`, `.../questions {question ≤1000}`.
- **Outputs:** `LegalRiskReport` (own party), `LegalQA`.
- **Key rules:**
  - Task `legal_risk` (Opus); schema `legal_risk.v1`.
  - Isolation rules per module rules.
  - Max 20 questions per party per day.
- **Depends on:** NEGO-F12, PLAT-F14  ·  **Unlocks:** LEGAL-F02
- **Spec:** FR6.1.1, UIFR7.1
- **Prompt file (Phase 2):** `features/LEGAL-F01-private-legal-risk-analysis-and-q-a.prompt.md`

### LEGAL-F02: Contract template library and counsel approval  (M)

- **Description:** `ContractTemplate` versions with placeholders, required terms and schedules; Super Admin create/version/approve/retire endpoints with the counsel approval record; the approved list for parties; a validator that every placeholder names a known summary term.
- **Inputs:** Template admin endpoints.
- **Outputs:** Approved template versions; `GET /contract-templates`.
- **Key rules:**
  - Template rules per module rules.
  - Seeds no real templates; tests use fixture templates for equity and SAFE.
- **Depends on:** LEGAL-F01, AUTH-F10, PLAT-F12  ·  **Unlocks:** LEGAL-F03, ADMN-F19
- **Spec:** §8 M6.7, LI-10, D-26
- **Prompt file (Phase 2):** `features/LEGAL-F02-contract-template-library-and-counsel-approval.prompt.md`

### LEGAL-F03: Contract drafting: template-only and full modes  (L)

- **Description:** Drafting job in the AI service: in `template_only` mode fill the selected approved template from the summary; in `full` mode run the LangGraph risk → draft → review → redraft pipeline. Both end with the independent review agent.
- **Inputs:** `POST /contracts/{id}/draft`; also auto-started on `contract.created`.
- **Outputs:** Contract version with clauses, schedules, review_report.
- **Key rules:**
  - Tasks `contract_draft`, `contract_review` (Opus); schemas `contract_draft.v1`, `contract_review.v1`.
  - Required clauses and round limits per module rules.
  - AI service returns structure only; Core persists.
  - In `template_only` mode code fills placeholders and schedules; the AI only writes `free_text` placeholders.
- **Depends on:** LEGAL-F02, CNTR-F01, PLAT-F08  ·  **Unlocks:** LEGAL-F04
- **Spec:** FR6.1.3, BO-6
- **Prompt file (Phase 2):** `features/LEGAL-F03-contract-drafting-template-only-and-full-modes.prompt.md`

### LEGAL-F04: Numeric verification and template diff check  (S)

- **Description:** Pure function comparing every numeric summary term to the structured contract data; result stored on the version; send blocked on mismatch. In template-only mode also run the template diff check.
- **Inputs:** terms_snapshot, contract version.
- **Outputs:** `{passed, mismatches[{term_key, expected, found}]}`.
- **Key rules:**
  - Exact equality on minor units, Decimal percentages (2 dp) and ISO dates.
  - Every phase and milestone row checked by `seq`.
- **Depends on:** LEGAL-F03  ·  **Unlocks:** LEGAL-F05
- **Spec:** FR6.1.3 step 5
- **Prompt file (Phase 2):** `features/LEGAL-F04-numeric-verification-and-template-diff-check.prompt.md`

### LEGAL-F05: Contract PDF, approval and request changes  (M)

- **Description:** Render the contract version to PDF (ReportLab) with disclaimer footer, two-party approval per version, and request-changes that returns the deal to negotiation.
- **Inputs:** `POST /contracts/{id}/approve {version}`, `POST /contracts/{id}/request-changes {reason}`.
- **Outputs:** PDF download; approvals; deal `open`, contract cancelled.
- **Key rules:**
  - Rules per module rules.
  - Event `contract.draft_ready` (mandatory notification) when a version passes numeric check.
- **Depends on:** LEGAL-F04, CNTR-F06  ·  **Unlocks:** LEGAL-F06, LEGAL-F07, LEGAL-F08
- **Spec:** FR6.1.3 output
- **Prompt file (Phase 2):** `features/LEGAL-F05-contract-pdf-approval-and-request-changes.prompt.md`

### LEGAL-F06: AI review hold before signature  (S)

- **Description:** Turn high-risk review findings into a contract hold, block send while held, show "Under admin review" to parties without private content, and provide `legal.return_to_parties` for ADMN.
- **Inputs:** Review report of the current version.
- **Outputs:** Hold with `source=ai_review`; send blocked (`409 contract_on_hold`).
- **Key rules:**
  - Rules per module rules; the Admin sees the contract and review report only (SEC-9).
- **Depends on:** LEGAL-F05, CNTR-F09  ·  **Unlocks:** LEGAL-F08, ADMN-F10
- **Spec:** FR14.1.12, UC-A8
- **Prompt file (Phase 2):** `features/LEGAL-F06-ai-review-hold-before-signature.prompt.md`

### LEGAL-F07: Per-party briefings  (M)

- **Description:** Generate a private plain-English briefing per party for each contract version (protections, obligations, risks, deadlines, what-if scenarios).
- **Inputs:** Contract version, party.
- **Outputs:** `LegalBriefing`; `GET /contracts/{id}/briefing`.
- **Key rules:**
  - Task `legal_briefing` (Opus); schema `legal_briefing.v1`; Flesch reading ease ≥50 target checked in a test with the fake output.
  - Only own party (other party → 404).
- **Depends on:** LEGAL-F05  ·  **Unlocks:** LEGAL-F11
- **Spec:** FR6.1.2, USE-3
- **Prompt file (Phase 2):** `features/LEGAL-F07-per-party-briefings.prompt.md`

### LEGAL-F08: E-sign provider and send for signature  (M)

- **Description:** `ESignProvider` interface (create envelope, embedded signing URL, void, download signed PDF) with BoldSign eSignature REST adapter (API key) and a fake; send endpoint and signing-URL endpoint.
- **Inputs:** `POST /contracts/{id}/send` (Idempotency-Key).
- **Outputs:** Envelope id; `SignatureRecord`s `sent`; transition `send_for_signature`.
- **Key rules:**
  - Preconditions per module rules (`409 not_approved`, `422 numeric_mismatch`).
  - Signing URL only for the caller's own signer.
  - Checks accreditation (ONBD-F13) before creating the envelope.
- **Depends on:** LEGAL-F05, PLAT-F09, PLAT-F05, LEGAL-F06, ONBD-F13  ·  **Unlocks:** LEGAL-F09
- **Spec:** FR6.1.4, SI-4
- **Prompt file (Phase 2):** `features/LEGAL-F08-e-sign-provider-and-send-for-signature.prompt.md`

### LEGAL-F09: E-sign webhooks and signature completion  (M)

- **Description:** Verified, replay-windowed, deduplicated webhook endpoint updating signature records and driving `envelope_completed` / `envelope_failed`, storing the signed PDF and hash.
- **Inputs:** `POST /webhooks/esign` (provider-signed).
- **Outputs:** Signature statuses; contract → AWAITING_FUNDING or TERMINATED; `contract.signed` event.
- **Key rules:**
  - Rules per module rules; invalid signature → 401, duplicate → 200 no-op.
  - A beat task voids and fails envelopes past expiry if no webhook arrived.
- **Depends on:** LEGAL-F08  ·  **Unlocks:** LEGAL-F10
- **Spec:** FR6.1.4, CI-2, SEC-5
- **Prompt file (Phase 2):** `features/LEGAL-F09-e-sign-webhooks-and-signature-completion.prompt.md`

### LEGAL-F10: Structured deal record  (S)

- **Description:** Create the immutable `DealRecord` on completion and expose it to both parties and admins.
- **Inputs:** Completion.
- **Outputs:** `GET /contracts/{id}/record`.
- **Key rules:**
  - DB trigger blocks UPDATE/DELETE.
  - Includes summary snapshot, contract version, signed PDF hash, signature records.
- **Depends on:** LEGAL-F09  ·  **Unlocks:** LEGAL-F11, MOB-F06
- **Spec:** FR6.1.4
- **Prompt file (Phase 2):** `features/LEGAL-F10-structured-deal-record.prompt.md`

### LEGAL-F11: Web legal panel, draft and signing (FE)  (M)

- **Description:** Private legal-guidance panel in the deal room and contract page, draft viewer with clause navigation and numeric-check status, approve/request changes, send for e-sign, embedded signing hand-off, signature status, private briefing view.
- **Inputs:** Legal and e-sign APIs.
- **Outputs:** Routes `/contracts/:id/draft`, `/contracts/:id/briefing`, panel in `/deals/:id`.
- **Key rules:**
  - LI-1 disclaimer on every screen.
  - Signing return page polls status; it never marks signatures itself.
- **Depends on:** LEGAL-F10, LEGAL-F07, CNTR-F08  ·  **Unlocks:** —
- **Spec:** UIFR7.1–7.3
- **Owner:** frontend engineer (frontend spec). No Implementer prompt file.

## 6. Data entities

| Entity | Fields | Notes |
|---|---|---|
| LegalRiskReport | id, deal, contract nullable, party, risks[{term_key|clause_ref, severity {low, medium, high}, explanation, guidance}], jurisdiction (default US-DE), ai_model, ai_prompt_version | Private per party (A: spec lists it per deal; stored per party to satisfy SEC-3). |
| LegalQA | id, report, party, question, answer, created_at | Private follow-ups. |
| ContractDraft | contract fields used: version, title, clauses[{number, heading, body, term_keys[]}], schedules{phases[], milestones[]}, parties{}, recitals[], signature_blocks[], review_report{rounds[{issues[]}], passed}, numeric_check{passed, mismatches[]}, pdf_key, founder_approved_at, investor_approved_at | Stored on Contract (CNTR) + `ContractVersion` history table. |
| ContractVersion | id, contract, version, clauses:jsonb, pdf_key, sha256, created_at | Immutable history. |
| LegalBriefing | id, contract, contract_version, party, protections[], obligations[], risks[], deadlines[{label, date}], scenarios[{if, then}], plain_text | Private per party. |
| SignatureRecord | id, contract, party, signer_email, status {sent, viewed, signed, declined}, signed_at, provider_event_id | §7 |
| ESignWebhookEvent | id, provider_event_id (unique), envelope_id, type, payload_hash, received_at, processed_at | Dedupe/replay window. |
| DealRecord | id, contract, summary_version, contract_version, summary_snapshot, signed_pdf_key, signed_pdf_sha256, signature_record_ids[], created_at | Immutable (FR6.1.4). |
| ContractTemplate | id, key, title, instrument {equity, safe, convertible_note, revenue_share}, version, clauses[{number, heading, body with `{{term_key}}` placeholders, free_text_keys[]}], required_terms[], schedules{phases, milestones}, governing_law, counsel_name, counsel_firm, approved_at, approval_document (Document), status {draft, approved, retired}, created_by | Unique (key, version); approved versions immutable. |

### Relationships

```mermaid
erDiagram
  DEAL ||--o{ LEGAL_RISK_REPORT : "per party"
  LEGAL_RISK_REPORT ||--o{ LEGAL_QA : "follow-ups"
  CONTRACT ||--o{ CONTRACT_VERSION : "versions"
  CONTRACT ||--o{ LEGAL_BRIEFING : "per party"
  CONTRACT ||--o{ SIGNATURE_RECORD : "signers"
  CONTRACT ||--o| DEAL_RECORD : "retained as"
```

## 7. Business rules

1. LI-1 disclaimer text (exact): "This is an AI-generated informational draft, not legal advice. Consult a qualified lawyer before signing." It appears on every legal screen, at the top of every contract PDF page footer and in every briefing.
2. Legal reports, Q&A and briefings are stored per party and returned only to that party (SEC-3); prompts for party X never include party Y's report or private data.
3. Drafting runs only when the contract is DRAFT and has a confirmed summary. In `template_only` mode see the template rules below. In `full` mode the pipeline is: risk agent → drafting agent → review agent; if review finds issues, redraft once more; maximum 2 drafting rounds, then the draft is saved with `review_report.passed=false` and sending is blocked.
4. Required clauses: parties, recitals, investment terms (every summary term), funding schedule, milestones schedule, confidentiality, termination, dispute handling, governing law, notices, signatures.
5. Numeric verification: every numeric term in `terms_snapshot` (amounts, percentages, days, phase and milestone amounts/dates) must appear in the structured clause data with an exactly equal value; any mismatch → `numeric_check.passed=false` and `POST /contracts/{id}/send` returns `422 numeric_mismatch` with the list.
6. Both parties must approve the current contract version before send; a new version clears approvals.
7. Request changes: only before send; sets deal back to `open`, supersedes the summary (new summary version needed), and cancels the DRAFT contract (CNTR `cancel`) so a new contract is created on the next `deal.agreed`.
8. Send for signature requires `Idempotency-Key`; creates one envelope with both signers; transition `send_for_signature` with `{both_approved, numeric_verification_passed}`; envelope expiry 14 days.
9. Webhooks: HMAC signature verification (BoldSign timestamped HMAC), reject if timestamp older than 5 min, dedupe by provider event id; client redirects never change state.
10. Envelope completed → download signed PDF to S3, compute SHA-256, mark both signatures signed, create `DealRecord`, transition `envelope_completed`. Declined/voided/expired → transition `envelope_failed`.
11. Briefings are generated after each new contract version (draft ready) for both parties.
12. Template diff check: the rendered contract must equal the template version's text apart from filled placeholders; any other difference blocks send (`422 template_diff`). Numeric verification still runs.
13. AI-review hold: if the review agent marks any clause high risk, `contracts.set_hold(source=ai_review)`; send is blocked until ADMN clears it; `legal.return_to_parties(contract, reason, actor)` works like request-changes.
14. Template library: Super Admin only; a version becomes `approved` only with counsel name, firm, approval date and an uploaded approval document; editing an approved version creates a new draft version; retiring blocks new use only. `full` mode is selectable only after the public-launch gate (A).
15. Template-only drafting: pick the `approved` template version whose instrument matches the summary (none → `422 no_approved_template`); **code** fills every `{{term_key}}` placeholder and the phase and milestone schedules from the summary; the AI writes only placeholders marked `free_text` (≤500 chars each); neither may add, remove, reorder or reword clauses; every confirmed summary term must map to a placeholder, else drafting is blocked (`422 unmapped_term`); the contract stores `template_key` and `template_version`.
16. Send for signature requires the investor's current accreditation (`403 accreditation_required`) and shows both platform fees from the terms snapshot.
17. Templates are approved by a US securities lawyer; `legal.template_terms(instrument)` returns the placeholder term set for NEGO.

## 8. Draft public interface

Routes are under `/api/v1` unless they start with `/health`, `/internal`, `/ws` or `/v1` (AI service). Conventions are in `02-implementer-instructions.md`.

- `POST /deals/{id}/legal/risk` (own party), `GET /deals/{id}/legal/risk`, `POST /deals/{id}/legal/risk/questions {question}`
- `POST /contracts/{id}/draft` (job), `GET /contracts/{id}/draft`, `GET /contracts/{id}/versions`, `GET /contracts/{id}/pdf`
- `POST /contracts/{id}/approve {version}`, `POST /contracts/{id}/request-changes {reason}`
- `GET /contracts/{id}/briefing` (own party only)
- `POST /contracts/{id}/send`, `GET /contracts/{id}/signatures`, `POST /contracts/{id}/signing-url {return_url}` (embedded signing)
- `POST /webhooks/esign`
- `GET /contracts/{id}/record`
- Events: `contract.draft_ready`, `contract.sent_for_signature`, `contract.signed`, `legal.briefing_ready`
- `GET /contract-templates` (approved; parties)
- `GET/POST /admin/contract-templates`, `POST /admin/contract-templates/{id}/versions`, `POST /admin/contract-templates/{id}/versions/{v}/approve {counsel_name, counsel_firm, approved_at, approval_document_id}`, `POST /admin/contract-templates/{id}/retire` (Super Admin)
- Python: `legal.return_to_parties(...)`

## 9. Acceptance criteria

- [ ] Every summary term appears in the contract with an identical value (numeric verification test with deliberately wrong drafts).
- [ ] A briefing and a risk report are visible only to their party.
- [ ] Forged, stale or duplicate webhooks are rejected and change nothing.
- [ ] Signature completion is driven only by the webhook.
- [ ] In template-only mode the contract differs from its template version only in filled placeholders; a deal with no matching approved template cannot create a contract; changing a template does not change an existing contract.
- [ ] A high-risk review finding puts the contract on hold and send returns 409 until cleared.

## 10. Assumptions that apply

See `00-overview.md` §3: A-03, A-04. Rules in this file marked "(A)" are module-level assumptions filling a gap in the spec.
