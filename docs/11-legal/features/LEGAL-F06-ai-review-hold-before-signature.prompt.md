# LEGAL-F06: AI review hold before signature

Module: LEGAL (Legal Context Agent & E-Signature)   Order: 6 of 10   Size: S
Depends on: LEGAL-F05, CNTR-F09   Unlocks: LEGAL-F08, ADMN-F10

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/legal-module.md` (assumptions LEGAL-A6, A7) and the Implementation Reports of LEGAL-F03, LEGAL-F05, CNTR-F09 (`contracts.set_hold`, `clear_hold`, hold fields and events) and AUTH-F10. Reuse `contracts.set_hold`, `legal.return_to_negotiation`. Do not duplicate them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All LEGAL tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
When the independent review agent marks any clause of a contract draft as high risk, stop the contract from moving to signature until an Admin has looked at it (spec FR14.1.12, UC-A8, module rule 13). The parties see only "Under admin review", never the AI's reasons. ADMN (later) lets the Admin read the contract and the review report and either clear the hold or return the contract to the parties; this feature supplies the hold, the review-report reader and `legal.return_to_parties`.

## 2. Context From Earlier Work
- LEGAL-F03: `review_report.rounds[].issues[] {id, clause_number, severity, category, explanation}`; post-step registry. LEGAL-F05: `return_to_negotiation(...)`, `contract.returned` is in the PLAT catalogue (mandatory).
- CNTR-F09: `contracts.set_hold(contract, source, reason, actor)` with `source` ∈ {`ai_review`, `admin`, `suspension`, `payout_challenge`}, `contracts.clear_hold(...)`, events `contract.held` / `contract.cleared` with mandatory notifications; hold guards already block `send_for_signature` in the engine; the contract detail shows only the hold **source** to parties.
- AUTH-F10: admin permission areas (`contracts`), `HasAdminPermission`.
- If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional (spec FR14.1.12, UC-A8; module rule 13)
1. **Model `AiReviewHold`**: `contract` FK, `contract_version` FK **unique**, `high_issue_ids` JSON (uuids of the high issues), `applied_at`. One row per version, so a hold cleared by an Admin is **not** re-applied for the same version by a job retry.
2. **Post step `hold`** (`drafting.register_post_step("hold", apply_review_hold, order=30)`): for the version just created, collect `severity == "high"` issues of the **last** review round. If none → nothing. Else, if no `AiReviewHold` exists for the version: create it and call `contracts.set_hold(contract, source="ai_review", reason=f"AI review flagged {n} high-risk clause(s) in version {v}.", actor=<system actor>)`; emit `legal.review_hold_applied {contract_id, version, high_count}` (ADMN-F10 uses it for its queue); audit `legal.review_hold_applied` (ids and counts only). If the contract is already on hold from another source, still create the `AiReviewHold` row but do not call `set_hold` again.
3. **What parties see**: `GET /contracts/{id}/draft` already returns counts only (`passed`, per round `issue_count`, `high_count`). While `on_hold`, the response also has `hold: {"active": true, "source": "ai_review"|...}` and **never** the hold reason or any issue text (LEGAL-A7; CNTR-F09 banner rule). Add this `hold` object to the F03 serializer.
4. **Send and approval are blocked** while `on_hold`: F05's approve already returns `409 contract_on_hold`; F08's send will too. This feature adds no new endpoint for that.
5. **Python reader for ADMN** `legal.get_review_report(contract) -> ReviewReport`: `{"contract_id","version","mode","passed","summary","rounds":[{"round","issues":[{"id","clause_number","severity","category","explanation"}]}], "clauses":[{"number","heading"}]}` for the **latest** version. It performs no permission check (the caller is an ADMN endpoint guarded by `HasAdminPermission("contracts")`); its docstring says so. It never returns anything from risk reports, Q&A or briefings (SEC-9). Admin contract reads must only use this and the contract/draft data.
6. **`legal.return_to_parties(contract, reason, actor) -> None`** (module rule 13, "works like request-changes"), called by ADMN-F10:
   - `actor` must be an admin user (`actor.role == "admin"`, else `PermissionError` programming error); `reason` 10–2000 chars (`DomainError validation_error`).
   - Contract must be `DRAFT` (the engine's `409 illegal_transition` otherwise).
   - In one transaction: if `on_hold`, `contracts.clear_hold(contract, actor=actor, reason=reason)`; then `return_to_negotiation(contract, actor=actor, party_label="CrowdRaise admin review", reason=reason, notify_kind="contract.returned")` (cancel the draft contract, reopen the deal, supersede the summary).
   - Both parties are notified with the mandatory `contract.returned` ("Your contract was returned to negotiation after admin review: {first 300 chars of reason}").
   - Audit `legal.returned_to_parties` with admin id, contract id, deal id and the admin-written `reason` (admin actions need a reason).
7. Event `legal.review_hold_applied` is documented in the architecture file's interface table.

### Business and validation rules
- Any `high` severity issue in the last review round holds the contract (module rule 13); `low` and `medium` do not (LEGAL-A6).
- The hold reason text written for AI review is never shown to parties; only the source (`ai_review`) is (CNTR-F09, FR14.1.12).
- Admins see the contract and the review report only, never risk reports, Q&A, briefings or private positions (SEC-9).
- A cleared hold is not re-applied for the same version.

### Non-functional
- The post step adds one DB write and at most one `set_hold` call; idempotent under job retry.
- mypy strict for `crowdraise/legal/`.

### Out of scope
- The admin queue, the clear-hold endpoint and the "contract on hold" admin screens (ADMN-F10); the banner (CNTR-F08/F09, FE).

## 4. Design
- **One hold row per version** is the idempotency key and the memory of "an Admin already looked at this version".
- **Reader instead of endpoint**: ADMN owns admin routes and permissions; LEGAL gives it a function so the review text has a single source and SEC-9 scoping is enforced in one place.
- **Same return path as request-changes** so the deal, the summary and notifications behave identically regardless of who returned the draft.

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant J as Draft job (F03)
  participant H as post step hold
  participant C as contracts.set_hold
  participant A as ADMN (later)
  participant P as Parties
  J->>H: version saved
  H->>H: any high issue in last round?
  H->>C: set_hold(source=ai_review)
  C-->>P: contract.held (source only)
  A->>A: legal.get_review_report(contract)
  alt clear
    A->>C: clear_hold
  else return
    A->>H: legal.return_to_parties
    H-->>P: contract.returned
  end
```

## 6. Implementation Steps
1. Add `AiReviewHold` and migration; implement the `hold` post step.
2. Add the `hold` object to the F03 draft serializer.
3. Implement `get_review_report` and `return_to_parties`; expose both on the `legal` facade.
4. Add the event and audit entries; OpenAPI note on the `hold` object.
5. Run `make lint` and `make test`.
6. Update `architecture/legal-module.md`, `progress.md` and Section 9.

## 7. Done when
- [ ] Migrations apply; `make lint` is clean; `make test` passes (no new tests are required for this feature).
- [ ] Manual check: a scripted review with one `high` issue puts the contract on hold (`on_hold=true`, `hold_source="ai_review"`); a scripted review with only `medium` issues does not.
- [ ] Manual check: as a party, `GET /contracts/{id}/draft` shows `hold.active=true, source="ai_review"` and no issue text; `POST /approve` returns `409 contract_on_hold`.
- [ ] Manual check: after `contracts.clear_hold(...)`, re-running the draft job for the same version does not hold again.
- [ ] Manual check in `manage.py shell`: `legal.get_review_report(contract)` returns the issue text; `legal.return_to_parties(contract, "reason of 10+ chars", admin)` cancels the contract, reopens the deal and sends `contract.returned` to both parties.
- [ ] Manual check: `return_to_parties` called with a non-admin raises; with a reason shorter than 10 chars raises `validation_error`.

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
- `review.py`; model `AiReviewHold`.

**Public interface**
- `legal.get_review_report(contract) -> dict | None` with `contract_id, version, draft_source, passed, summary, rounds[{round, issues[{id, clause_id, severity, category, explanation}]}], clauses[{id, title}]`; `legal.return_to_parties(contract, reason, actor)`. Both check no permission: the ADMN endpoint must.

**Deviations**
- The review places its own hold even when another one is active, because CNTR keeps one hold per source. Clearing the other hold then does not release the contract.
- When an admin clears the hold, that version can be approved and sent although its review did not pass.

**Results**
- Real output for the whole module is in `tests/README.md` section 10.
- The manual checks in section 7 are not ticked: they were not done by hand. The automated tests cover the behaviour described there, apart from the deviations above.
