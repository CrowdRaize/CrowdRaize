# ADMN-F08: Dispute decisions and exactly-once application

Module: ADMN (Admin Panel & Dispute Resolution)   Order: 8 of 15   Size: L
Depends on: ADMN-F07, MILE-F10, DIST-F04   Unlocks: ADMN-F09

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/admn-module.md` (ADMN-A26 to A34, A48, A49) and the Implementation Reports of ADMN-F03, F06, F07, MILE-F10 (`outcomes.py`, read the code), CNTR-F02 (transitions), CNTR-F07 (dispute-bound authorizations), FUND-F09, DIST-F04, DIST-F05 (retry dispatch) and MKT-F13. Reuse them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All ADMN tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Turn an Admin's decision into the right money movements and the right contract state, exactly once, with a second approval for large amounts and a safe way back when the provider fails (FR14.1.11, REL-7, D-16, D-17, module rules 6 to 8 and 16).

## 2. Context From Earlier Work
Exists as built:
- `milestones.apply_outcome(milestone, outcome, amounts, dispute, actor, *, automatic=True)`. It requires `dispute.status == "applying"`, must run **outside** a transaction, is idempotent through `OutcomeApplication`, and does nothing for `continue` and `terminate`. Amount keys: `release_minor`, `refund_minor`. For subject `release` only `full_release`, `continue`, `refund` and `terminate` work.
- **What happens on a provider failure depends on the case** (`outcomes.py`):

| Decision | Behaviour as built |
|---|---|
| Milestone `full_release`, `partial_release` | The ledger entry is posted and `apply_outcome` returns. The transfer and payout follow in the background with MILE's own retries (`release_transfer`, `release_fee_move`, `payout`). |
| Same, but the release can't be posted yet | `DomainError` 409 `release_waiting` with `waiting_reason` (for example `funds_not_moved` or `payout_account_change_hold`). A `Release` row stays `pending`. |
| Milestone `refund` | Creates FUND `Refund` rows and returns. FUND retries them (`refund`). |
| Release `refund` | Provider steps run inside the call. A failure raises `OutcomePending` (503), retries once after 300 s through `outcomes.rerun` (which needs `applying`), and then creates `MoneyRetryRequest(kind="dispute_apply", ref_type="dispute")`. |
- Contract events `dispute_resolved_continue {dispute_id, raised_from_status}` and `dispute_resolved_terminate {dispute_id, refund: "full"|"remaining"}`. CNTR decides between COOLING_OFF and ACTIVE. FUND refunds automatically when a contract terminates, and reads `dispute_kind` from the payload.
- A hold blocks dispute-bound authorizations (CNTR-A20).
- Notification types `dispute.resolved`, `dispute.apply_failed`, `dispute.decision_pending_approval`.

From earlier prompts: `workflow` transitions (F06), `approvals` (F03), `payout_holds` (DIST-F04), `marketplace.decide_purchase_dispute` (MKT-F13), `register_executor(..., ref_types=)` (DIST-F05).

If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional
1. `outcomes_allowed(dispute) -> list[Outcome(name, amount_fields, max_minor)]`:

| Subject | Allowed outcomes |
|---|---|
| `milestone` | `full_release`, `partial_release`, `refund`, `extension`, `continue`, `terminate` |
| `release` | `full_release`, `refund`, `continue`, `terminate` |
| `contract` | `continue`, `terminate` |
| `payout` | `continue` (pay as computed), `partial_release` (corrected amount), `refund` (nothing is paid; the founder gets it back) |
| `purchase` | `continue`, `refund` |

2. `POST /admin/disputes/{id}/decision {outcome, amounts, new_due_at?, reason}` with `Idempotency-Key`, from `under_review` only. Store outcome, amounts, reason and `decided_by` on the dispute.
3. `decision_amount(dispute, outcome, amounts)`, the figure compared with the threshold: the released plus refunded amount; for `full_release` the unreleased milestone amount; for `terminate` the held balance; for `continue` 0 on `milestone` and `contract`, and the frozen amount on `release`, `payout` and `purchase`; for `extension` 0.
4. Above the threshold: `awaiting_second_approval` and an `ApprovalRequest` (action `dispute_decision`). `POST /admin/disputes/{id}/approve {decision, reason}` calls `approvals.decide`. Approve → `applying`; reject → `under_review` with the outcome cleared and kept in history.
5. `workflow.apply(dispute_id)` runs after commit as a Celery task:
   - **Step 1, money**, through an applier registered per subject: MILE's `apply_outcome` for `milestone` and `release`; `payout_holds.release/correct` for `payout`; `decide_purchase_dispute` for `purchase`; nothing for `contract`.
   - **Step 2, finish**, in one transaction with the dispute locked: the contract transition if `freezes_contract`, status `resolved`, `resolved_at`, audit, `dispute.resolved`, notifications to both parties.
6. Contract transition: `terminate` → `dispute_resolved_terminate` with `refund="full"` for kind `cooling_off_cancellation` raised in COOLING_OFF, otherwise `"remaining"`, and `dispute_kind`. Every other outcome → `dispute_resolved_continue`.
7. **When step 1 doesn't finish** (ADMN-A29, A48, A49):
   - Milestone release or refund: once the ledger entry or refund rows exist, step 1 is done and step 2 follows. A later provider failure belongs to MILE's or FUND's retry and does not reopen the case; the workspace shows its state (`money.pending_retries`).
   - `release_waiting`: stay `applying`, store the `waiting_reason` in `apply_error`, and let the sweep (10.) call `apply` again until it is posted. Don't send the case back: a pending dispute-bound release can be posted only while the dispute is `applying`. After 7 days alert `disputes` Admins once.
   - `OutcomePending` (release `refund`, purchase `refund`), first failure: stay `applying`, set `apply_error`; the owning module retries once.
   - `OutcomePending`, final failure: `under_review`, `apply_error` kept, event and notification `dispute.apply_failed`; the retry request waits for an Admin.
   - Admin confirms a `dispute_apply` request: ADMN's executor sets `applying` and applies once with `automatic=False`. Success → step 2. Failure → the **executor itself** sets `under_review` again and returns `False`; `retries.confirm` then opens the next request.
8. Two events, added to MILE and MKT: `dispute.outcome_applied {dispute_id}` in the transaction that records the finished money step, and `dispute.outcome_failed {dispute_id, error}` where the module creates its retry request. ADMN subscribes. `outcome_failed` moves the case back. `outcome_applied` runs step 2 and must also accept a case that is back in `under_review` with its outcome still stored, because MKT's refund retry is confirmed through MKT's own executor (`marketplace_refund`).
9. Register ADMN's executor for `("dispute_apply", ref_types=("dispute",))`. It wins over MILE's general one, and calls `outcomes.rerun` for MILE subjects.
10. Sweep `disputes.finish_applied` every 15 minutes, for `applying` disputes: run `apply` again when the release was waiting, and step 2 when the money step is complete but the contract was not moved.
11. `GET /admin/disputes/{id}/decision-preview?outcome=&…` shows releases, founder fee, refunds and fee refund before confirming, using `fees.preview` and `fees.founder_fee`.

### Business and validation rules
- Outcome not in the table → 422 `outcome_not_supported`. Amounts must be positive integers; `release_minor + refund_minor` ≤ frozen amount: 400 on `amounts`.
- `extension` needs `new_due_at` later than the current due date and no later than the contract's term end.
- `coi.guard` for the decider and the approver; the approver must be a different Admin.
- A decision while the contract has any active hold and money must be released → 409 `contract_on_hold`: clear it first (F10).
- After a final failure an Admin may decide differently only when **no** money step has happened (`OutcomeApplication`, release, refund or reversal for this dispute); then the open retry request is cancelled. Otherwise 409 `decision_partially_applied`: only the retry is possible.
- A business refusal in step 1 (a `DomainError` other than `OutcomePending` and `release_waiting`) returns the case to `under_review` with the code; no retry request.
- Founder fee is taken on releases and investor fee returned on refunds by the existing services (rule 16). Never compute money here.
- A repeated decision with the same key returns the first answer; with a new key → 409 `invalid_status_transition`.

### Non-functional
- Never hold a database lock during a provider call.
- Any step can be repeated after a crash without moving money twice: keys come from the dispute id.

### Out of scope
- New outcomes, partial refunds of a whole contract (ADMN-Q3).

## 4. Design
- **Money first, contract second.** Dispute-bound releases need the contract in DISPUTED, so the transition must come last. The sweep covers a crash between the two.
- **`applying` lasts through the automatic retry.** `module.md` says a failure returns the case to `under_review`, but MILE's retry requires `applying`. The case goes back once the automatic retry has failed too.
- **A posted decision is final.** For milestone disputes the ledger is the decision; the provider call is delivery, with its own retry. Reopening the case then could release or refund twice.
- **Appliers per subject**, so ADMN has no `if` chain and each module keeps its money code.

## 5. Architecture Diagrams
```mermaid
sequenceDiagram
  participant A as Admin
  participant W as workflow
  participant B as second Admin
  participant S as subject applier
  participant C as CNTR
  A->>W: decision
  alt above threshold
    W->>B: approval request
    B->>W: approve
  end
  W->>W: applying
  W->>S: step 1, money (outside a transaction)
  alt done
    W->>C: step 2, transition + resolved (one transaction)
  else OutcomePending
    S-->>S: one automatic retry
    S-->>W: dispute.outcome_failed
    W->>W: under_review, apply_failed, retry request
    A->>W: confirm retry
  end
```
```mermaid
flowchart LR
  R[full, partial, refund, extension, continue] --> K[dispute_resolved_continue] --> X[ACTIVE or COOLING_OFF]
  T[terminate] --> Z[dispute_resolved_terminate] --> Y[TERMINATED, FUND refunds]
```

## 6. Implementation Steps
1. Add MILE's two events and MKT's pair; run both suites.
2. Write `outcomes_allowed`, amounts, the preview and the decision endpoint.
3. Write the appliers, `apply`, the finish step, handlers, executor and sweep (beat, pinned test).
4. Connect approvals; fill `allowed_outcomes` in the workspace.
5. Run the checks and update the documents, including MILE's architecture file.

## 7. Done when
- [ ] `make lint` is clean. The full suite is green with fakes forced (your `infra/.env` may select real providers): `PROVIDER_EMAIL=fake PROVIDER_PUSH=fake PROVIDER_LLM=fake PROVIDER_OAUTH_GOOGLE=fake PROVIDER_OAUTH_LINKEDIN=fake make test`.
- [ ] `python manage.py makemigrations --check` reports no changes.
- [ ] Shell on seeded milestone disputes: each of the six outcomes ends `resolved` with the contract in the expected state and `ledger_check` at 0.
- [ ] Partial release of 100,001 waits; the decider cannot approve it; a second Admin can, and money moves once.
- [ ] Release dispute, `refund`, provider failing once → resolved after the automatic retry. Twice → `under_review`, `dispute.apply_failed`, one retry request; confirming it resolves the case; a confirmation that fails leaves it in `under_review` with a new request.
- [ ] Milestone dispute, `full_release`, provider failing twice → the case is `resolved`, and a `release_transfer` retry request exists.
- [ ] A release that waits for `funds_not_moved` keeps the case `applying`; the sweep finishes it once the money has moved.
- [ ] Calling `workflow.apply` five times moves money once.
- [ ] A cooling-off cancellation refunds everything including the investor fee; a normal termination refunds the remaining balance.
- [ ] `payout` and `purchase` disputes resolve without touching a contract.
- [ ] `/api/v1/schema` lists `admin_dispute_decision`, `admin_dispute_approve`, `admin_dispute_decision_preview`.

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
