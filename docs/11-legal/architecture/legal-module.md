# LEGAL module architecture (living document)

The Implementer updates this file after every feature: change the feature's node from `⬜ planned` to `✅ built`, add components, edges and data that really exist, and correct anything that differs from the plan. LEGAL-F11 (web legal panel, draft and signing) is built in `apps/web/src/features/legal`.

## Test pattern for this module

LEGAL feature files do **not** ask for new automated tests (A-33). Each feature ends with a short "Done when" checklist (Section 7): the code is built as specified, migrations apply, `make lint` passes, the existing suite (`make test`) stays green, and a few manual checks work. After the last backend feature (LEGAL-F10) the Implementer receives `tests/README.md`, which writes and runs the tests for all LEGAL features together. Then `legal.module.prompt.md` runs the pipeline checks.

## Rules from spec v1.5 that shape this module

| Rule | What it means here |
|---|---|
| LI-1 legal disclaimer | The exact text "This is an AI-generated informational draft, not legal advice. Consult a qualified lawyer before signing." is `LEGAL_DISCLAIMER` in `legal/constants.py`. It is in every legal API response (`disclaimer`, `legal_disclaimer: true`), in the footer of every page of every contract PDF, and in every briefing. |
| LI-10 / D-26 template-only | In the pilot (`LEGAL_DRAFTING_MODE = template_only`) a contract is a lawyer-approved template filled by **code**. The AI writes only placeholders marked `free_text`. `full` mode exists but `LEGAL_DRAFTING_MODE=full` can only be set after the public-launch gate (ADMN-F02 enforces that; LEGAL only reads the setting). |
| LI-11 information only | Risk reports, Q&A and briefings are explanations of the contract and the law. They never say whether to invest, sign or how much. Their tasks have `advisory_scope: information_only` and every response carries `advisory_scope`. |
| SEC-3 / SEC-9 isolation | Risk reports, Q&A and briefings are stored per party and returned only to that party. Everyone else, **including admins**, gets `404 not_found`. A prompt for party X never contains party Y's report, Q&A or briefing, and never contains either party's private positions. |
| US market, Reg D 506(c) | Default jurisdiction is US federal + Delaware (`US-DE`). The investor must hold a current accreditation to send for signature and to sign (`403 accreditation_required`, ONBD-F13). The SEC/broker-dealer question for the 1% + 1% fee is deferred by Abbas and is not decided here: LEGAL only prints both fee rates from the terms snapshot. |
| A-28/A-09 fees | Both platform fee rates (`platform_fee_investor_pct`, `platform_fee_founder_pct`) come from the contract's `terms_snapshot` and appear in the contract text through derived placeholders. LEGAL never recomputes fees. |

## Module assumptions (LEGAL-A1 …)

These fill gaps in the spec or in other modules' plans. They are local to LEGAL (not in `00-overview.md`).

| ID | Assumption | Why |
|---|---|---|
| LEGAL-A1 | **No LangGraph.** `module.md` describes the full-mode pipeline as an AI-service job. LEGAL runs it as a fixed loop (risk scan → draft → review → at most one redraft) inside a Core job, one `ai.structured` call per agent. The AI service only gets task registry entries, prompts and schemas. | PLAT-F14's Core `ai.structured` already gives quota, budget hooks and AI labelling per call; the loop is ≤ 4 calls and easy to test with `FakeLLM`. Agents are still separate prompts (risk scan, drafter, reviewer). |
| LEGAL-A2 | **Numbers are always written by code.** Clause bodies use `{{term_key}}` placeholders in both modes. In `template_only` mode the template has them; in `full` mode the drafter is told to use them and code rejects a draft that omits a numeric term. Code expands them from the terms snapshot, so a clause can never contain a number that differs from the snapshot. `free_text` values may not contain digits, `$` or `%`. | LEGAL §9 "every number matches exactly". |
| LEGAL-A3 | `terms_snapshot` shape is owned by NEGO-F12/CNTR-F01 and was not final when these prompts were written. All reading goes through **one adapter**, `crowdraise/legal/terms.py::normalize_terms(contract) -> NormalizedTerms` (defined in LEGAL-F03). If the real snapshot differs, adapt only that function and list the difference in your report. | Avoid scattering assumptions about another module's JSON. |
| LEGAL-A4 | `ContractVersion` is the source of truth for a draft. `Contract.clauses`, `review_report`, `template_key`, `template_version` and `version` (CNTR fields) are a **mirror** of the latest version, written by `legal.versions.mirror_to_contract(version)` with a queryset `.update()` (no status change, no `status_version` bump). | CNTR-F01 owns the Contract table but has no draft-writing service. |
| LEGAL-A5 | Approvals live in `ContractApproval(contract_version, party, approved_by, approved_at)`, not on the version, so version content stays immutable. A new version starts with no approvals. | LEGAL §7 rule 6. |
| LEGAL-A6 | Review severity is `low | medium | high`. A review round **passes** when it has no `medium` or `high` issue. In `full` mode, `review_report.passed=false` after round 2 blocks send (`422 review_not_passed`). In `template_only` mode medium findings are shown but do not block (the text is the lawyer's); a `high` finding puts the contract on hold (LEGAL-F06) in both modes. | LEGAL §7 rules 3 and 13 leave medium unspecified. |
| LEGAL-A7 | Parties see only counts from the review report (`passed`, per round `issue_count`, `high_count`). The full report (issue text) is returned only by `legal.get_review_report(contract)` for ADMN (permission `contracts`). There is no admin HTTP endpoint in LEGAL. | FR14.1.12/UC-A8: Admin sees contract and review report; hold reason text from AI review is never shown to parties. |
| LEGAL-A8 | At most **one approved, non-retired template key per instrument** at a time. Approving a version when another key of the same instrument has an approved non-retired version returns `409 instrument_template_exists`. "Retire" retires every version of the key. | Makes "pick the approved template whose instrument matches" deterministic. |
| LEGAL-A9 | A contract can exist with no matching approved template; then the draft stays `none` and `POST /contracts/{id}/draft` returns `422 no_approved_template`, and send is impossible. `module.md` §9 says such a deal "cannot create a contract"; blocking creation needs a creation hook in CNTR-F01 which its plan does not have. **Open follow-up for the CNTR/NEGO threads or Abbas.** | Honest gap. |
| LEGAL-A10 | `POST /contracts/{id}/draft` is limited to 5 starts per contract per UTC day (`429 rate_limited`) and one running job per contract (a second start returns the running job). | Bounds AI cost. |
| LEGAL-A11 | The "request changes" reason is shown to the other party in the notification body (first 300 characters). The UI warns the requester (frontend spec). | The other party must know why the deal reopened. |
| LEGAL-A12 | A signing link is minted only on demand (`POST /contracts/{id}/signing-url`), is never stored, and never appears in logs or audit. BoldSign links are embedded and the send disables provider emails and SMS. | SEC and simplicity. |
| LEGAL-A13 | `GET /contracts/{id}/signatures` and the RT event `contract.state` are the only signature-status feeds (frontend polls every 15 s, OQ-FE-67). LEGAL adds no new RT event for signatures; F05 adds only `contract.approvals` (booleans) on `contract:{id}`. | OQ-FE-67 default. |
| LEGAL-A14 | The fake e-sign provider serves a small dev-only signing page (`/dev/fake-esign/{token}`) when `PROVIDER_MODE=fake` and `DEBUG` is on, with "Sign" and "Decline" buttons, so the frontend E2E tests and the FYP demo can sign without BoldSign. It is built in LEGAL-F09. | Same idea as the fake payment pages (OQ-FE-22). |
| LEGAL-A15 | Numbers **inside** `vesting`, `liquidation_preference` and `other_terms` are copied verbatim by code (never AI-written in `template_only`), but are not independently verified because their structure is free-form in NEGO. All other numeric terms are verified (LEGAL-F04). | Documented limitation. |
| LEGAL-A16 | The AI-quota-limited Q&A counts per user per UTC day across all deals (20/day). | FE spec: "20 per day". |

## Assumptions about other modules (not final when these prompts were written)

CNTR and NEGO prompts were written in parallel with LEGAL, so LEGAL relies on the names in their `module.md` §8. If a module was built with different names, adapt the call sites and record the difference in your Implementation Report. Do not change another module's code unless a LEGAL feature file says so. If something LEGAL needs does not exist at all, stop and report.

| LEGAL uses | Expected from | Used by |
|---|---|---|
| `JWTAuthentication`, `IsActiveUser`, `HasRole(*roles)`, `get_object_for_user`, `IsSuperAdmin`, `HasAdminPermission(area)`, `ADMIN_BASE_PERMISSIONS` | AUTH-F04, AUTH-F10, AUTH-F11 | all |
| `eligibility.require_financial_eligibility` (permission), `accreditation.assert_current(user)` (raises `403 accreditation_required` with `details{status, expires_at}`) | ONBD-F08, ONBD-F13 | F08 |
| `deals.for_participant(user, deal_id)` (404 for others), `deals.party_of(user, deal) -> "founder"\|"investor"`, `deals.confirmed_summary(deal)`, `deals.current_terms(deal) -> dict[term_key, value]` (assumed; if absent read the `Term` rows), events `deal.agreed`, `deal.abandoned`, private channel `room:{deal_id}:party:{party}` | NEGO-F01/F04/F12 | F01, F03, F05 |
| `deals.reopen_after_contract_changes(deal, *, actor, reason)`: sets the deal to `open` and the confirmed summary to `superseded`. **LEGAL-F05 adds it to `crowdraise/deals/services.py` if NEGO did not build an equivalent** (explicitly allowed). | NEGO-F12 | F05, F06 |
| NEGO calls `legal.template_terms(instrument)`; until LEGAL-F02 exists NEGO treats it as "all keys allowed". | NEGO | F02 |
| App `crowdraise.contracts`; model `Contract` with `deal`, `founder`, `investor`, `startup`, `status`, `status_version`, `terms_snapshot`, `currency`, `funding_mode`, `on_hold`, `hold_source`, `clauses`, `review_report`, `template_key`, `template_version`, `version`, `esign_envelope_id` | CNTR-F01 | F03–F10 |
| `contracts.for_participant(user, id)`, `contracts.transition(contract_id, event, actor, payload, expected_status_version=None)` with events `cancel`, `send_for_signature`, `envelope_completed`, `envelope_failed`; the system actor object CNTR-F02 defines; `contracts.set_hold(contract, source, reason, actor)` and `contracts.clear_hold(...)` (sources include `ai_review`); event `contract.created {contract_id, deal_id, startup_id}`; event `contract.state_changed` | CNTR-F01, F02, F06, F09 | F03, F05, F06, F08, F09 |
| PLAT: `@idempotent`, `audit.record`, `events.emit/subscribe`, `jobs.register/start`, `providers.register/get/http_client`, `storage.put_bytes/presign_download/read_bytes/register_access_rule/require_clean`, `ai.structured/complete/label_fields`, `notify`, `rt.publish`, `platform_settings.get`, `CursorPagination`, `DomainError`, `money` formatter | PLAT | all |

## Additions LEGAL makes to PLAT (each feature says when)

- **Task registry** (`packages/schemas/ai/tasks.v1.json`): `legal_risk`, `legal_qa` (F01), `contract_risk_scan`, `contract_draft`, `contract_free_text` (F03), `contract_review` (F03), `legal_briefing` (F07). Tiers and budget classes are in each feature.
- **Document kinds** (PLAT-F12 policy table + access rules): `template_approval` (F02), `contract_pdf` (F05), `signed_contract` (F09).
- **Notification catalogue** (PLAT-F16; update its test's expected list in the same change): `contract.approved` (in_app, push), `contract.changes_requested` (in_app, email, push; mandatory), `legal.briefing_ready` (in_app). `contract.draft_ready`, `contract.sent_for_signature`, `contract.signed`, `contract.held/cleared/returned` already exist.
- **Provider** `esign` (F08) is registered in LEGAL; PLAT only defines the registry.

## Error codes owned by LEGAL

| Code | Status | Where |
|---|---|---|
| `no_risk_report` | 404 | F01 GET before any analysis |
| `deal_closed` | 409 | F01 on an abandoned deal |
| `rate_limited` | 429 | F01 questions (20/day), F03 drafts (5/day) |
| `template_invalid` | 422 | F02 (`details.problems[]`) |
| `template_not_editable` | 409 | F02 editing a non-draft version |
| `instrument_template_exists` | 409 | F02 approve |
| `no_approved_template` | 422 | F03 |
| `unmapped_term` | 422 | F03 (`details.term_keys[]`) |
| `missing_required_term` | 422 | F03 (`details.term_keys[]`) |
| `not_draft` | 409 | F03, F05 contract is not DRAFT |
| `draft_not_ready` | 409 | F05/F08 no checked version yet |
| `numeric_mismatch` | 422 | F05, F08 (`details.mismatches[]`) |
| `template_diff` | 422 | F05, F08 (`details.differences[]`) |
| `review_not_passed` | 422 | F05, F08 (full mode) |
| `not_approved` | 409 | F08 |
| `review_pending` | 409 | F08: the AI review of this version has not finished |
| `already_reviewed` | 409 | F03 `POST /contracts/{id}/draft/review` |
| `draft_version_conflict` | 409 | F05 a newer version exists |
| `contract_on_hold` | 409 | F05, F08 |
| `accreditation_required` | 403 | F08 (from ONBD) |
| `not_awaiting_signature` | 409 | F08 signing-url |
| `already_signed` | 409 | F08 signing-url |
| `invalid_signature` | 401 | F09 |
| `stale_webhook` | 400 | F09 |

## Component diagram

```mermaid
flowchart TB
  subgraph EARLIER["Built earlier"]
    NEGO[NEGO deals, confirmed summary<br/>deal.agreed]
    CNTR[CNTR Contract, transition engine,<br/>holds, cancel]
    ONBD[ONBD accreditation.assert_current]
    PLAT[PLAT ai, jobs, storage, notify,<br/>providers, idempotency, audit]
  end
  subgraph LEGAL["crowdraise.legal"]
    F01[F01 risk report + Q&A ✅ built]
    F02[F02 ContractTemplate library ✅ built]
    F03[F03 draft job + ContractVersion ✅ built]
    F04[F04 numeric + template diff checks ✅ built]
    F05[F05 PDF, approve, request changes ✅ built]
    F06[F06 AI review hold + return_to_parties ✅ built]
    F07[F07 per-party briefings ✅ built]
    F08[F08 ESignProvider, send, signing-url ✅ built]
    F09[F09 webhooks, completion, expiry ✅ built]
    F10[F10 DealRecord ✅ built]
  end
  WEB[F11 web legal screens<br/>frontend engineer]
  NEGO --> F01
  F01 --> F02 --> F03 --> F04 --> F05
  CNTR --> F03
  F05 --> F06
  F05 --> F07
  F05 --> F08
  F06 --> F08
  ONBD --> F08
  F08 --> F09 --> F10
  F09 --> CNTR
  F03 --> PLAT
  WEB -.REST.-> F05
  WEB -.REST.-> F08
```

## Data model (as built)

```mermaid
erDiagram
  CONTRACT ||--o{ CONTRACT_VERSION : versions
  CONTRACT_VERSION ||--o{ CONTRACT_APPROVAL : "approved by party"
  CONTRACT_VERSION ||--o{ LEGAL_BRIEFING : "briefing per party"
  CONTRACT ||--o{ ESIGN_ENVELOPE : "sent as"
  ESIGN_ENVELOPE ||--o{ SIGNATURE_RECORD : signers
  ESIGN_ENVELOPE ||--o{ ESIGN_WEBHOOK_EVENT : receives
  CONTRACT ||--o| DEAL_RECORD : "retained as"
  DEAL ||--o{ LEGAL_RISK_REPORT : "per party"
  LEGAL_RISK_REPORT ||--o{ LEGAL_QA : follow-ups
  CONTRACT_TEMPLATE ||--o{ CONTRACT_VERSION : "pinned by key+version"
```

## Public interface summary

The table is the plan. Where the code differs, section 9 of the feature file says so. The main differences: drafting is synchronous and only the review is a job (`legal.review_version`), approval stays under `/contracts/{id}/draft/`, and drafting works without an approved template.

| Feature | Exposes |
|---|---|
| F01 | `POST/GET /deals/{id}/legal/risk`, `POST /deals/{id}/legal/risk/questions`, tasks `legal_risk`, `legal_qa`, job kind `legal.risk_analysis`, RT `legal.risk_ready` |
| F02 | `GET /contract-templates`, `/admin/contract-templates*`, `legal.template_terms(instrument)`, `legal.templates.active_for(instrument)`, document kind `template_approval` |
| F03 | `POST/GET /contracts/{id}/draft`, `GET /contracts/{id}/versions`, `ContractVersion`, `legal.terms.normalize_terms`, `drafting.register_post_step`, job kind `legal.draft_contract`, tasks `contract_risk_scan`, `contract_draft`, `contract_free_text`, `contract_review` |
| F04 | `legal.verification.verify_numbers`, `diff_against_template`, `check_version` |
| F05 | `GET /contracts/{id}/pdf`, `POST /contracts/{id}/approve`, `POST /contracts/{id}/request-changes`, `ContractApproval`, document kind `contract_pdf`, event `contract.draft_ready` |
| F06 | `legal.return_to_parties(contract, reason, actor)`, `legal.get_review_report(contract)`, hold handling |
| F07 | `GET /contracts/{id}/briefing`, `LegalBriefing`, task `legal_briefing`, event `legal.briefing_ready` |
| F08 | provider `esign` (`ESignProvider`, `BoldSignESign`, `FakeESign`), `POST /contracts/{id}/send`, `POST /contracts/{id}/signing-url`, `GET /contracts/{id}/signatures`, `ESignEnvelope`, `SignatureRecord` |
| F09 | `POST /webhooks/esign`, `ESignWebhookEvent`, finalize job `legal.finalize_envelope`, beat `legal.expire_envelopes`, `legal.finalize.register_step`, fake signing page, document kind `signed_contract`, event `contract.signed` |
| F10 | `DealRecord` (immutable), `GET /contracts/{id}/record`, `GET /contracts/{id}/pdf?signed=true` |

## Running CrowdRaise signing with BoldSign

The contract workspace supports generating a PDF from a counsel-approved template, approving that exact version as each party, and opening each party’s embedded signing page. The Core endpoints live under `/api/v1/contracts/{id}`. Core advances the contract after a verified provider completion and a clean, stored signed PDF.

1. Run the Core migrations. Set `BOLDSIGN_ENVIRONMENT=sandbox`, `BOLDSIGN_REGION=eu`, and the sandbox credential in the ignored `infra/.env` or your test deployment’s secret store. Use an isolated development deployment with debug and fake payments, plus two synthetic `@boldsign.dev` users. Configure `BOLDSIGN_RETURN_ORIGIN` to the HTTPS origin serving the contract workspace.
2. Register an account-level BoldSign webhook for `https://<core-host>/api/v1/webhooks/esign` in the matching environment. Subscribe to `Sent`, `SendFailed`, `Viewed`, `Signed`, `Declined`, `Completed`, `Revoked`, and `Expired`. Store the webhook secret as `BOLDSIGN_WEBHOOK_SECRET`. Run the Core worker and beat so signed copies are scanned and finalized. [BoldSign webhook setup](https://developers.boldsign.com/webhooks/setting-webhook/)
3. As an MFA-authenticated super admin, upload clean counsel approval evidence with kind `template_approval` and register the approved text using `POST /api/v1/admin/contract-templates/approve`. Supply the template key, title, instrument, body, counsel name and firm, approval date, approval document ID, and reason. Use term placeholders such as `{{investment_amount}}`. Use synthetic fixtures in sandbox and actual counsel-approved material in live.
4. To check the real provider independently of completing signatures, run `manage.py check_boldsign_sandbox --submit` with the sandbox settings above. It first checks authentication, submits one synthetic PDF with notifications disabled, then verifies that the two synthetic signers receive distinct embedded URLs. Run it with `--document-id <id>` after both sandbox signers complete it to verify the PDF download.

Production needs an API-enabled BoldSign plan and a live key issued for the account’s region, plus its own webhook secret. A signing redirect only navigates back to the workspace. Switching to live does not convert existing sandbox documents.
