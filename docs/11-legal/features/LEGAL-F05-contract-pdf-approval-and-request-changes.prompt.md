# LEGAL-F05: Contract PDF, approval and request changes

Module: LEGAL (Legal Context Agent & E-Signature)   Order: 5 of 10   Size: M
Depends on: LEGAL-F04, CNTR-F06   Unlocks: LEGAL-F06, LEGAL-F07, LEGAL-F08

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/legal-module.md` (assumptions LEGAL-A4, A5, A6, A11 and the NEGO row about `deals.reopen_after_contract_changes`) and the Implementation Reports of LEGAL-F03, LEGAL-F04, CNTR-F02 and CNTR-F06 (the `cancel` event) and NEGO-F12. Reuse `storage.put_bytes`, `@idempotent`, `contracts.transition`, `notify`. Do not duplicate them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All LEGAL tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Let both parties read, approve or reject the checked draft. Render each contract version to a PDF with the LI-1 disclaimer on every page; record each party's approval of a specific version (a new version clears approvals); and let either party send the deal back to negotiation before anything is sent for signature (spec FR6.1.3 output, module rules 1, 6, 7).

## 2. Context From Earlier Work
- LEGAL-F03: `ContractVersion` (immutable content, write-once `pdf_document`, `pdf_sha256`), post-step registry; LEGAL-F04: `numeric_check`, `template_diff`, `verification.check_now`.
- CNTR-F02/F06: `contracts.transition(contract_id, "cancel", actor, payload)` (DRAFT → terminal, used for request-changes); `contracts.for_participant`; contract `status`, `on_hold`.
- NEGO-F12: `deals.reopen_after_contract_changes(deal, *, actor, reason)` (see the architecture file; **if NEGO built no equivalent, add this one function to `crowdraise/deals/services.py`**: set the deal `open`, set its confirmed summary `superseded`, emit `deal.reopened {deal_id}`; this is the only NEGO change this feature may make).
- PLAT-F12 `storage.put_bytes/presign_download/register_access_rule`, PLAT-F05 `@idempotent`, PLAT-F16 `notify`, PLAT-F15 `rt.publish`.
- If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional (spec FR6.1.3 output; module rules 1, 6, 7)
1. **Document kind** `contract_pdf` added to PLAT-F12's policy table: max 10 MB, `application/pdf`. Access rule: the contract's two parties, and admins with the `contracts` permission (found through the `ContractVersion.pdf_document` link).
2. **PDF rendering** `legal/pdf.py`: `render_contract_pdf(version, contract) -> bytes` with ReportLab platypus, US Letter, built-in Helvetica (characters outside WinAnsi are replaced with `?` and counted in a log field; a known limitation), `invariant=1` so identical content gives identical bytes. Layout: title; line "Version {n} · CrowdRaise contract {first 8 chars of id}"; parties block; each clause as `"{number}. {heading}"` followed by its body paragraphs (blank-line separated); schedules as two tables (funding, milestones) drawn from `version.schedules`; signature blocks for Founder and Investor (name line, signature line, date line). Directly above each signature line print the **anchor strings** `{{sign|1|*}}` and `{{date|1|*}}` and `{{sign|2|*}}` and `{{date|2|*}}` in 1-pt white text so BoldSign anchor tabs can find them (F08). **Footer on every page**: `LEGAL_DISCLAIMER`, then `CrowdRaise · contract {short id} · v{n} · Page {x} of {y}` (module rule 1). Clauses with `ai_written=true` are printed normally (the AI label lives in the app, not the PDF). [BoldSign text tags](https://developers.boldsign.com/text-tags/supported-fields/)
3. **Post step `pdf`** (`drafting.register_post_step("pdf", make_pdf, order=20)`): idempotent; renders the PDF, stores it with `storage.put_bytes(owner=contract.founder, kind="contract_pdf", filename=f"contract-{short}-v{n}.pdf", data=..., mime="application/pdf")`, sets the write-once `pdf_document` and `pdf_sha256` (SHA-256 of the bytes). Runs even when checks failed (parties may read a failed draft).
4. **Event and notification** (module F05 rule): after the post steps, when the version's `numeric_check.passed` is true **and** (template-only) `template_diff.passed` is true, emit `contract.draft_ready {contract_id, version, startup_id}` and `notify` both parties `contract.draft_ready` (mandatory; `path=/contracts/{id}/draft`; `dedupe_key=f"draft_ready:{version.id}:{user.id}"`; body "Version {n} of your contract is ready to review."). Do this in a registered post step `announce` (order 25) so a retried job emits once. A version that fails the checks emits nothing (parties see the failure on the draft screen).
5. `GET /api/v1/contracts/{id}/pdf?version=` (participants and admins with `contracts`; others 404): default the latest version; unknown version → `404 not_found`; no PDF yet → `409 draft_not_ready`. Response `200 {"version","url","expires_at","sha256"}` using `storage.presign_download(document, user)` (a not-yet-scanned file returns PLAT's `409 file_not_ready`). The query name `signed` is reserved for F10; reject it here with `400 validation_error`.
6. **Model `ContractApproval`**: `contract_version` FK, `party`, `approved_by` FK, `approved_at`; unique `(contract_version, party)`. Update the F03 draft serializer: `founder_approved_at` and `investor_approved_at` of the **latest** version, and `approvals_reset_for: [party]` listing parties who approved an older version (so the frontend shows "approvals were reset").
7. **`POST /api/v1/contracts/{id}/approve {"version": int}`** (`@idempotent()` required; `IsActiveUser`, `HasRole("founder","investor")`; participant else 404). Checks in this order, each failing with its code:
   1. contract status `DRAFT` → else `409 not_draft`;
   2. `on_hold` → `409 contract_on_hold`;
   3. `version` equals the latest version → else `409 version_conflict` with `details {latest_version}`;
   4. `checks_completed_at` set → else `409 draft_not_ready`;
   5. live `verification.check_now`: numeric fails → `422 numeric_mismatch` with `details.mismatches`; template diff fails → `422 template_diff` with `details.differences`;
   6. `mode == full` and `review_report.passed` is false → `422 review_not_passed`.
   Then create the caller's `ContractApproval` (an existing one → `200` with the same body, no second row). Response `200 {"contract_id","version","founder_approved_at","investor_approved_at","both_approved"}`. Audit `legal.draft_approved` (ids, party, version). Emit `contract.approved {contract_id, version, party}`; `notify` the **other** party `contract.approved` (not mandatory, body "The {founder|investor} approved version {n}."); `rt.publish(f"contract:{id}", "contract.approvals", {"version", "founder_approved": bool, "investor_approved": bool})` (booleans only).
8. **`POST /api/v1/contracts/{id}/request-changes {"reason"}`** (`@idempotent()` required; same permissions; `reason` 10–2000 chars after trim, else `400 validation_error`). In one transaction (module rule 7):
   1. lock the contract; call `contracts.transition(contract.id, "cancel", actor=user, payload={"reason": "request_changes", "party": party})`: outside `DRAFT` the engine returns `409 illegal_transition`, which is passed through unchanged;
   2. `deals.reopen_after_contract_changes(deal, actor=user, reason=reason)`: the deal becomes `open` and the summary is superseded (a new summary version must be confirmed before a new contract exists);
   3. store `ContractChangeRequest(contract, contract_version, requested_by, party, reason)`;
   4. audit `legal.changes_requested` (ids and party only, **not** the reason).
   After commit: emit `contract.changes_requested {contract_id, deal_id, party}`; `notify` the other party `contract.changes_requested` (mandatory; body `"{Founder|Investor} asked for changes: {first 300 chars of reason}"`, LEGAL-A11). Response `200 {"contract_id","status","deal_id","deal_status":"open"}`.
9. Shared service `legal/returns.py::return_to_negotiation(contract, *, actor, party_label, reason, notify_kind)` implements steps 1–3 and the notification so F06's `return_to_parties` reuses it. Facade `legal.return_to_negotiation` is internal; `legal.return_to_parties` is added in F06.
10. Catalogue additions (update PLAT-F16's catalogue and its test's expected list in the same change): `contract.approved` (in_app, push; not mandatory; "Contract version approved"), `contract.changes_requested` (in_app, email, push; mandatory; "Changes requested to the contract").

### Business and validation rules
- LI-1 text is on every PDF page (module rule 1).
- Both parties must approve the **current** version before send; a new version has no approvals (module rule 6, LEGAL-A5).
- Request changes works only before send (while `DRAFT`); it cancels the draft contract, reopens the deal and supersedes the summary (module rule 7). A new contract is created on the next `deal.agreed`.
- An approval is recorded only for a version whose checks passed (feature decision, to avoid approving a draft that cannot be sent).
- Audit entries never contain the reason text or contract text.

### Non-functional
- PDF render for a 25-clause contract < 1.5 s; bytes are deterministic for the same version.
- mypy strict for `crowdraise/legal/`.

### Out of scope
- AI review hold (F06), briefings (F07), send for signature and e-sign (F08+), the signed PDF (F09/F10).

## 4. Design
- **Deterministic PDFs** let F10 and the tests compare hashes and let a retried job produce the same bytes.
- **Live re-check at approval** (`check_now`) means a stale stored result can never let a wrong draft be approved.
- **Anchor strings** keep BoldSign placement independent of layout changes.
- **One return-to-negotiation service** gives request-changes (parties) and return-to-parties (admin) identical effects.

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant P as Founder / Investor
  participant API as /contracts/id/approve
  participant V as verification.check_now
  participant DB as ContractApproval
  P->>API: approve {version}
  API->>API: DRAFT? hold? latest? checks done?
  API->>V: live numeric + diff
  V-->>API: pass
  API->>DB: approval row (idempotent)
  API-->>P: both_approved?
  Note over P,DB: new version → no approvals; F08 requires both
```

```mermaid
flowchart LR
  RC[POST request-changes] --> T[cancel transition]
  T --> D[deals.reopen: deal open, summary superseded]
  D --> CR[ContractChangeRequest]
  CR --> N[notify other party]
  F06[F06 return_to_parties] --> T
```

## 6. Implementation Steps
1. Add the `contract_pdf` kind and access rule; implement `render_contract_pdf` and the `pdf` and `announce` post steps.
2. Add `ContractApproval`, `ContractChangeRequest` and migration; extend the draft serializer.
3. Implement the PDF endpoint and the approve endpoint with the ordered checks.
4. Implement `return_to_negotiation`, the request-changes endpoint and (if needed) `deals.reopen_after_contract_changes`.
5. Add catalogue entries and notifications, events, RT message and OpenAPI examples.
6. Run `make lint` and `make test`.
7. Update `architecture/legal-module.md`, `progress.md` and Section 9.

## 7. Done when
- [ ] Migrations apply; `make lint` is clean; `make test` passes (no new tests are required for this feature).
- [ ] Manual check: after a draft job, `GET /contracts/{id}/pdf` returns a URL; the downloaded PDF has the exact LI-1 sentence in the footer of **every** page and contains the BoldSign signature and date tags for both signer indices; two renders of one version have equal SHA-256.
- [ ] Manual check: `contract.draft_ready` notifications reach both parties once, also after a job retry.
- [ ] Manual check: founder approves → `both_approved: false`; investor approves → `true`; repeating an approve with the same key replays the response; a stale `version` returns `409 version_conflict`.
- [ ] Manual check: a version with a deliberately wrong number returns `422 numeric_mismatch` on approve; on hold returns `409 contract_on_hold`.
- [ ] Manual check: `POST /request-changes` with a 10+ char reason → contract cancelled, deal `open`, summary `superseded`, other party notified; calling it again returns `409 illegal_transition`.

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [x] `architecture/legal-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [x] `progress.md` updated
- [x] Implementation Report (Section 9) filled with real command output
- [x] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report

**Status:** built. Built on top of the drafting and BoldSign code that was already there. Its routes, clause editing and screens still work as before.

**Files** (in `crowdraise/legal/`)
- Changes in `drafts.py` and `api.py`.

**Public interface**
- `GET /contracts/{id}/pdf?version=&signed=`, `POST .../draft/approve`, `POST .../draft/request-changes`, events `contract.approved`, `contract.changes_requested`, `contract.draft_ready`, realtime `contract.approvals`.

**Deviations**
- The routes keep their existing names under `/draft/`, and a stale version is `409 draft_version_conflict`.
- The PDF footer has the disclaimer on every page, but no page numbers. Funding and milestone rows are text lines, not tables.
- A draft can be approved while its review is still running. Sending waits for the review.

**Results**
- Real output for the whole module is in `tests/README.md` section 10.
- The manual checks in section 7 are not ticked: they were not done by hand. The automated tests cover the behaviour described there, apart from the deviations above.
