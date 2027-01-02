# MOB-F06: Mobile contracts, legal and milestones

Module: MOB (Mobile App (Flutter))   Order: 6 of 7   Size: M
Depends on: MOB-F05, LEGAL-F10, MILE-F05, FUND-F09, ADMN-F06   Unlocks: MOB-F07

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/mob-module.md` (MOB-A18 to A22) and the Implementation Reports of MOB-F05, CNTR, FUND, MILE-F02, F03 and F05, ADMN-F06 and LEGAL. Check LEGAL's `progress.md` first. Reuse them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All MOB tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Let both parties follow their contract on the phone: status, money, milestones, signing and disputes (UIFR10.3, module rules 7 and 10).

## 2. Context From Earlier Work
Exists as built:
- `contracts`, `contracts/{id}` (with `has_overdue_milestone`), `/history`, `/phases`, `/held-payment`, `/fees`, `/refunds`, `/statement`, `/withdraw`, `/disputes`; the funding-instructions route of FUND; `contracts/{id}/milestones`, `milestones/{id}/submit|approve|reject`.
- LEGAL: `contracts/{id}/pdf`, `/signing-url`, `/signatures`, `/signed-pdf`.
- `onboarding/accreditation`; file presign and complete; kind `milestone_evidence`.

From earlier prompts: ADMN-F06 `GET /disputes`, `POST /disputes/{id}/respond`, `/evidence`; CNTR `POST /disputes`, `GET /disputes/{id}`.

**Not in the code when this was written:** the private briefing (`GET /contracts/{id}/briefing`, LEGAL-F07 or as LEGAL names it). If it is missing, build everything else, hide the briefing entry behind the feature flag `legal_briefing` (default off), keep this feature 🟡, and report it. Do not build it in Core.

If anything else is missing or named differently, stop and report.

## 3. Requirements

### Functional
1. `/contracts` and `/contracts/:id` with tabs: Overview (state timeline, hold banner, cooling-off countdown with "Withdraw"), Payments, Milestones, Documents, Disputes.
2. Payments: phases with status and due date, fee lines, held payment, refunds. "Pay by bank transfer" opens the ACH instructions with every fee shown; the payment itself happens on the provider's page in the in-app browser.
3. `/contracts/:id/milestones/:mid`: details and evidence. Founder: submit text and up to 10 files from camera, gallery or files. Investor: approve, or reject with a reason.
4. Signing: ask for the signing URL with an app-link return address, open it in an in-app browser, and on return poll `/signatures` every 3 seconds for up to 60 seconds, then "We'll notify you when the signature is confirmed."
5. `/contracts/:id/briefing`: the user's own briefing with `LegalDisclaimer` and `AiLabel`.
6. PDF view and share for contract and signed contract, from short-lived links.
7. Accreditation banner for investors whose verification is missing or ends within 14 days.
8. Disputes: raise for contract, milestone or release where the API allows it, with reason and evidence; `/disputes/:id` with deadline, response form, evidence requests and result; the LI-8 notice.

### Business and validation rules
- Approve, reject, submit, withdraw, raise and respond send an `Idempotency-Key` that is created when the dialog opens and reused on retry.
- Approve asks for confirmation and shows amount, 1% founder fee and net amount as the API returns them.
- The app never sets a signature or payment status itself; it shows what the server says.
- Buttons follow the user's role and the contract state from the API. A 409 reloads the screen and explains.
- The other side's dispute evidence appears only when the API includes it.
- "Held payment" is the only name. LI-1 disclaimer on contract, briefing and signing screens.
- Links from the API open only when their host is on the allowed list from config (payment provider, e-signature, storage).
- Documents are not kept after the screen closes.

### Non-functional
- Uploads continue while the app is briefly in the background and can be retried one by one.

### Out of scope
- Drafting, editing clauses, Admin actions, the marketplace.

## 4. Design
- **In-app browser, not an embedded web view**, for signing and payment: the address is visible, cookies stay with the provider, and the app can't read the page.

## 5. Architecture Diagrams
```mermaid
sequenceDiagram
  participant U as User
  participant A as App
  participant C as Core
  participant B as Signing page
  U->>A: Sign
  A->>C: POST signing-url
  C-->>A: url
  A->>B: in-app browser
  B-->>A: app link return
  loop up to 60 s
    A->>C: signatures
  end
  C-->>A: signed, or notify later
```

## 6. Implementation Steps
1. Write the contract repository, list, overview and payments.
2. Write milestones with uploads, then documents and signing.
3. Write disputes and the accreditation banner; the briefing if it exists.
4. Add the return addresses and allowed hosts to Core's settings and mobile config.
5. Run the checks and update the documents.

## 7. Done when
- [ ] `make lint` and `make test-mobile` are clean; no backend file changed unless Section 3 says so.
- [ ] Against the local stack: a founder submits evidence with a photo; the investor approves on another device; the release appears.
- [ ] Double-tapping Approve releases once.
- [ ] The signing page opens and, after the fake signature, the status changes without a restart.
- [ ] Raise a dispute as one party, answer as the other, on the phone.
- [ ] An address outside the allowed list doesn't open.
- [ ] The briefing shows only the user's own text, or its entry is hidden and reported as blocked.

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/mob-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] `progress.md` updated
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report

**Files:** `lib/features/contracts/`.

**As built:** contract with overview, documents, payments, milestones and disputes; signing in an in-app browser, then up to 60 seconds of checking; evidence with up to 10 files, each retried alone; approve and send back; raise a dispute.

**Deviations**
- LEGAL now has the briefing, so it is shown. The app says "not ready yet" on 404 instead of using a flag (MOB-A19).
- **Answering a dispute is not possible.** `GET /disputes`, `/respond` and `/evidence` do not exist yet (ADMN-F06). The screen says so.
- A termination request is answered on the web.

**Checks:** see Section 12 of `tests/README.md`. Tests of this feature: T54–T67, written together with it.
