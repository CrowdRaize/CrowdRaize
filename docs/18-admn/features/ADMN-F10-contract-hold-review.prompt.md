# ADMN-F10: Contract hold review

Module: ADMN (Admin Panel & Dispute Resolution)   Order: 10 of 15   Size: S
Depends on: ADMN-F03, LEGAL-F06   Unlocks: ADMN-F18

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/admn-module.md` (ADMN-A37, A38) and the Implementation Reports of ADMN-F03, CNTR-F09 (holds) and LEGAL-F06. Check LEGAL's `progress.md` before starting. Reuse them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All ADMN tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Let an Admin review contracts that are on hold, clear the hold, send the contract back to the parties, or place a hold (FR14.1.12, UC-A8).

## 2. Context From Earlier Work
Exists as built:
- `contracts.set_hold(contract, source, reason, actor)`, `contracts.clear_hold(contract, Actor.admin(admin), reason≥10, *, source=None)`, `ContractHold` rows with sources `ai_review, admin, suspension, payout_challenge, funding`; events `contract.held`, `contract.cleared`, `contract.returned`.

Defined by a LEGAL prompt, **not in the code when this was written**: `legal.return_to_parties(contract, reason, actor)`, `legal.get_review_report(contract)` and the automatic `ai_review` hold (LEGAL-F06). Search for them first.
- If they exist, build everything below.
- If they don't, build requirements 1, 2, 3 and 5, leave out 4 and the `review_report` block, keep this feature 🟡 in `progress.md`, and report that LEGAL-F06 blocks it. Do not build LEGAL's functions here.

If anything else is missing or named differently, stop and report.

## 3. Requirements

### Functional
1. `GET /admin/contracts/holds?source=&cursor=` (area `contracts`): contract, parties, state, active holds with source, reason, age and who placed them; oldest first. Queue `contract_holds`.
2. `GET /admin/contracts/{id}/hold`: contract terms, versions with PDF link, hold history and `review_report` (counts and issue texts).
3. `POST /admin/contracts/{id}/clear {source, reason}` and `POST /admin/contracts/{id}/hold {reason}` (source `admin`).
4. `POST /admin/contracts/{id}/return {reason}` → `legal.return_to_parties`.
5. A cleared hold triggers the work that waited for it: MILE's sweep already picks up releases; check that funding deadlines and drafting continue as well, and list the result in the report.

### Business and validation rules
- Clearing names one source; other holds stay. A source without an active hold → 409 `hold_not_active`.
- `suspension`: 409 `user_suspended` while either party is suspended.
- `payout_challenge`: 409 `payout_hold_open` while a `PayoutHold` for that contract is active (F11).
- `funding`: allowed with `contracts` **and** `payouts`, because the figures did not add up.
- `return` is legal only before signature; LEGAL's error is passed through.
- The Admin sees the contract and the review report, never briefings, risk reports or chat with the agent (`sec9.assert_clean`).
- The parties see the hold's source and "Under admin review", never the Admin's text for `ai_review`.
- `coi.guard` for both parties; reasons 10 to 2,000 characters; everything is audited.

### Non-functional
- Constant query count for the list.

### Out of scope
- Editing contracts, terminating (CNTR-F06 has the Admin route).

## 4. Design
- **One source at a time.** Clearing everything at once would silently lift a suspension or a funding problem.

## 5. Architecture Diagrams
```mermaid
flowchart TD
  H[(ContractHold active)] --> Q[holds queue] --> A[Admin]
  A -->|clear one source| C[contracts.clear_hold]
  A -->|return, before signature| L[legal.return_to_parties]
  A -->|place| N[set_hold admin]
  C --> W[waiting work continues]
```

## 6. Implementation Steps
1. Check LEGAL-F06 as described in Section 2.
2. Write the list, detail and actions; register the queue.
3. Run the checks and update the documents.

## 7. Done when
- [ ] `make lint` is clean. The full suite is green with fakes forced (your `infra/.env` may select real providers): `PROVIDER_EMAIL=fake PROVIDER_PUSH=fake PROVIDER_LLM=fake PROVIDER_OAUTH_GOOGLE=fake PROVIDER_OAUTH_LINKEDIN=fake make test`.
- [ ] `python manage.py makemigrations --check` reports no changes.
- [ ] Manual check: place and clear an `admin` hold; both parties are notified; a waiting release goes out after the next sweep.
- [ ] Clearing `suspension` while the user is suspended → 409 `user_suspended`.
- [ ] With two holds, clearing one leaves `on_hold` true.
- [ ] The detail passes `sec9.assert_clean` on a contract with briefings and a risk report.
- [ ] `/api/v1/schema` lists `admin_contract_holds`, `admin_contract_hold_detail`, `admin_contract_clear`, `admin_contract_hold` and, if LEGAL-F06 exists, `admin_contract_return`.

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/admn-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] `progress.md` updated
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report (left blank; the Implementer fills this in)
- Files created/modified (with one-line purpose each)
- Public interface as actually built (signatures/routes), including any deviations from Section 4 and why
- Commands run and real results (`make lint`, `make test` summary line, manual checks)
- Notes for the next engineer: how to call and extend this feature, pitfalls
- Known limitations and follow-ups
