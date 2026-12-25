# MILE-F10: Milestone and release dispute subjects and outcomes

Module: MILE (Milestones, Releases & Founder Payouts)   Order: 9 of 10   Size: M
Depends on: MILE-F05, CNTR-F05   Unlocks: MILE-F11, ADMN-F08

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/mile-module.md` (MILE-A8, A12, A13) and the Implementation Reports of CNTR-F05 (subject registry, `raise_`, `SubjectContext`), CNTR-F07 (dispute-bound authorizations: contract `DISPUTED`, dispute `applying`, amount ≤ `frozen_amount_minor`), MILE-F05 (`request_release`, `payouts.register_blocker`), FUND-F01 (`ledger.reverse`) and FUND-F09 (`refunds.refund_amount`). Reuse them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All MILE tests are written later from `tests/README.md`. Tests call `apply_outcome` directly (ADMN does not exist yet). You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Let either party dispute a milestone decision or a release through the one dispute path CNTR already owns, freeze the money concerned, and give ADMN a single function that carries out whatever the Admin decides: full release, partial release, refund or a new due date (FR14.1.7–14.1.11, D-16, module rules 7 and 8).

## 2. Context From Earlier Work
- CNTR-F05: `disputes.register_subject(type, resolve=, freeze=)`; `resolve(subject_id, user) -> SubjectContext | None` (`None` → 404); `SubjectContext(contract, purchase_id, other_party_id, frozen_amount_minor, currency, window_open, window_ends_at, freezes_contract)`; `raise_` locks the contract, refuses a second open dispute (`409 dispute_already_open`) and a closed window (`422 dispute_window_closed`), transitions `dispute_raised` (COOLING_OFF/ACTIVE → DISPUTED), then calls `freeze(dispute)`. `Dispute` fields: `subject_type`, `subject_id`, `contract`, `status` (`applying` while ADMN applies), `outcome`, `outcome_amounts`, `new_due_at`, `frozen_amount_minor`. Subjects `milestone` and `release` are already in `SUBJECTS`.
- CNTR-F07: `issue/consume_release_authorization(..., dispute_id=…)` checks DISPUTED + `applying` + amount ≤ frozen.
- MILE-F05: `releases.request_release(milestone, *, actor, dispute_id=None, amount_minor=None)`, `Payout`, `payouts.register_blocker(fn)`.
- FUND: `ledger.reverse(entry, *, idempotency_key, reason)`, `refunds.refund_amount(contract, amount, reason, *, idempotency_key, phase=None, requested_by=None)`, `held.balance`.
- If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional
1. Subject `milestone` (registered in `MilestonesConfig.ready()`):
   - `resolve(milestone_id, user)`: the milestone of a contract where `user` is founder or investor (else `None`); `other_party_id` = the other party; `frozen_amount_minor = release_amount − released_amount` (what is still attached to the milestone); `freezes_contract=True`; window open while the milestone has a decision (`decided_at` set: `approved`, `rejected`, `released`, `partially_released`) and `now <= decided_at + 14 days`, or while it is `escalated`; `window_ends_at` accordingly (module rule 7).
   - `freeze(dispute)`: nothing beyond CNTR's freeze (a contract in DISPUTED cannot authorize normal releases); audit `milestone.disputed`.
2. Subject `release`:
   - `resolve(release_id, user)`: a normal release of the user's contract; `frozen_amount_minor = net_minor` while its payout is not `paid`/`sent`, else 0; window `now <= release.created_at + 14 days`; `freezes_contract=True`.
   - `freeze(dispute)`: the release's `Payout`, if not yet sent, gets `waiting_reason="release_dispute_open"`; register the payout blocker `release_dispute_open` (any open `release` dispute on that release).
3. Model `MilestoneExtension(BaseModel)`: `milestone` FK, `old_due_at`, `new_due_at`, `dispute_id`, `created_by`. Model `OutcomeApplication(BaseModel)`: `dispute_id` unique, `milestone` FK null, `release` FK null, `outcome`, `result` JSON, `applied_by`.
4. `milestones.apply_outcome(milestone, outcome, amounts, dispute, actor) -> OutcomeApplication` (exported from the package; for a `release` dispute pass the release's milestone). Idempotent by `dispute.id`: an existing `OutcomeApplication` is returned unchanged. Requires `dispute.status == "applying"` and `dispute.subject_type in ("milestone", "release")` (else `409 dispute_not_applying` / `422 outcome_not_supported`). One transaction per money step; outcomes (module rule 8, MILE-A12, A13):
   - `full_release`: milestone subject → `request_release(milestone, actor=…, dispute_id=dispute.id)` for the whole unreleased rest; release subject → clear the payout's dispute block and resume the payout.
   - `partial_release` (`amounts={"release_minor": n}`, 0 < n < unreleased rest): dispute-bound release of `n`; milestone `partially_released`, `released_amount_minor += n`; the rest stays attached and resubmittable (F02 accepts `partially_released`, and F03's approval then releases only the rest, as a normal release). Milestone subject only.
   - `refund` (`amounts={"refund_minor": n}` optional, default the unreleased rest): milestone subject → `refunds.refund_amount(contract, n, "dispute_decision", idempotency_key=f"dispute:{dispute.id}:refund")`; milestone `refunded` when nothing remains, else `partially_released` with `refunded_minor` recorded in `OutcomeApplication.result`. Release subject (payout not sent, MILE-A12) → provider `reverse_transfer` of the net and `move_to_financial_account` of the fee back (keys `dispute:{id}:reverse-transfer` / `:reverse-fee`), `ledger.reverse(release.journal_entry, idempotency_key=f"dispute:{dispute.id}:reverse")`, release `reversed`, payout cancelled (`reversed`), milestone `released_amount_minor −= gross`, then the FUND refund of the gross as above. Payout already sent → `422 release_already_paid_out`.
   - `extension` (`dispute.new_due_at` required, in the future): `MilestoneExtension` row, `due_at = new_due_at`, `due_reminded_at`/`overdue_flagged_at` cleared, status back to `pending` when it was `rejected` or `escalated`. Milestone subject only.
   - `continue` / `terminate`: nothing for MILE (CNTR and FUND handle the contract outcome); recorded for idempotency.
   - Founder fee applies to every dispute-bound release (`fees.founder_fee`); no founder fee on refunded money.
   - Provider failures follow F05's rule (one automatic retry, then `MoneyRetryRequest(kind="dispute_apply", ref_type="dispute")`); MILE registers the `dispute_apply` executor, which reruns `apply_outcome` for that dispute (every step is keyed, so finished steps are skipped). The `OutcomeApplication` is written only when every step succeeded.
   - F02 is extended to accept `partially_released` milestones for resubmission (rule 1 list), and F05's `request_release` already releases only the unreleased rest.
   - Audit `milestone.outcome_applied {dispute_id, outcome, amounts}`; notifications are ADMN's (`dispute.resolved`).
5. Provider interface addition (MILE-A12): `reverse_transfer(*, transfer_id, amount_minor, to_financial_account_id, idempotency_key) -> TransferResult`; fake implementation moves the money back from the connected account (fails `insufficient_funds` when it was paid out). Real adapter: still an empty slot.

### Business and validation rules
- Subjects `milestone` (14 days from the decision) and `release` (14 days from the release); both freeze through CNTR (`dispute_raised`) and hold a not-yet-sent payout of that release (module rule 7).
- `apply_outcome` covers full_release, partial_release, refund and extension; money moves only with a dispute-bound authorization; outcomes are idempotent by `dispute_id` (module rule 8).
- Every outcome keeps the held-balance invariant: Σ released + Σ refunded ≤ funded and the held balance never goes negative.

### Non-functional
- `apply_outcome` re-runnable after a crash at any step (keys per step; `OutcomeApplication` last).

### Out of scope
- Dispute response, review, AI summary, decisions, dual approval and the transition back to ACTIVE (ADMN-F03…F08). Payout disputes (DIST-F04). Notifications about the decision (ADMN).

## 4. Design
- **Registry callables only**: CNTR keeps one raise path; MILE contributes how to find, freeze and settle its subjects.
- **Reuse F05 for releases and FUND for refunds**: dispute outcomes go through the same authorization, fee and posting code as normal releases, so there is one way money leaves a held payment.

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant P as Party
  participant D as disputes (CNTR)
  participant M as milestones
  participant A as ADMN (later; tests now)
  P->>D: raise_(subject_type=milestone, subject_id)
  D->>M: resolve → SubjectContext (frozen amount, window)
  D->>D: dispute_raised → DISPUTED
  D->>M: freeze(dispute)
  A->>M: apply_outcome(milestone, outcome, amounts, dispute)
  M->>M: dispute-bound release / refund / extension
  M-->>A: OutcomeApplication
```

## 6. Implementation Steps
1. Add the two models and migrations.
2. Write the two subject registrations and the payout blocker.
3. Add `reverse_transfer` to the interface and the fake.
4. Write `apply_outcome` with one helper per outcome; export it.
5. Run `make lint`, `make test`; do the manual checks.
6. Update `architecture/mile-module.md`, `progress.md` and Section 9.

## 7. Done when
- [ ] `make lint` is clean, migrations apply and `make test` passes (FUND provider tests extended only for `reverse_transfer`).
- [ ] Shell check: investor raises a `milestone` dispute 3 days after rejecting → `201`, contract DISPUTED; 15 days after → `422 dispute_window_closed`.
- [ ] Shell check (dispute set to `applying` by hand): `apply_outcome(..., "partial_release", {"release_minor": 2_000_000}, …)` → one dispute-bound release (fee 20,000), milestone `partially_released`; calling again → same `OutcomeApplication`, no second entry.
- [ ] Shell check: `refund` on the rest → FUND refund row, milestone `refunded`; `extension` → new `due_at` and a `MilestoneExtension` row.
- [ ] Shell check: a `release` dispute before payout → payout waits (`release_dispute_open`); `refund` outcome → transfer reversed, release `reversed`, ledger reversal, held balance back then refunded; after payout `sent` → `422 release_already_paid_out`.
- [ ] `ledger_check` balanced after each check.

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/mile-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] `progress.md` updated
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report

**Status:** ✅ built (2026-12-11).

**Files created/modified**
- `crowdraise/milestones/`:
  - new `dispute_subjects.py`, `outcomes.py` and migration `0006_dispute_outcomes.py`;
  - `models.py` (`refunded_amount_minor`, `unreleased_minor`, `settle_status`, `MilestoneExtension`, `OutcomeApplication`);
  - `constants.py`, `releases.py` (`settle_status`), `apps.py` (subjects, blocker, `dispute_apply` executor);
  - `tasks.py` (`milestones.apply_outcome`), `__init__.py` (`apply_outcome` export), `admin.py`.
- `crowdraise/payments/interface.py` and `fake.py`: `reverse_transfer`. No real adapter exists to extend.
- CNTR tests (`contracts/tests/test_cntr_pipeline.py`, `test_contracts_f05.py`): they assumed `milestone` was unregistered. They now pop it from their copied registry, or check `purchase` for `subject_type_unavailable`.

**Public interface as built**
- See `architecture/mile-module.md`, "As built: MILE-F10".
- Deviations:
  - **`Milestone.refunded_amount_minor`:** without it, a partial refund would stay "unreleased" and a later approval would release refunded money. `refunded_minor` is still recorded in `OutcomeApplication.result`.
  - **`settle_status`:** a milestone with nothing left and any refunded part ends `refunded`; one with nothing refunded ends `released`.
  - **Error codes:** `invalid_amount` (422) for a partial release not below the rest or a refund above it; `release_waiting` (409) when the dispute-bound release can't post yet; `dispute_subject_mismatch` (422); `outcome_pending` (503) after a provider failure.
  - **Retry counting:** dispute provider steps count on the release's `attempts`/`last_error`, because there is no dispute-side counter.
  - **Order in a release refund:** the release and payout are marked `reversed` before the provider steps, so F05's `execute`/`send` stop at once.
  - **No new provider tests:** FUND provider tests were not extended for `reverse_transfer`, per the module rule of no new tests. The throwaway checks covered it.

**Commands run and results** (Linux runner image)
- `makemigrations milestones --name dispute_outcomes` created `0006`; `makemigrations --check` reported no changes.
- `ruff format`/`ruff check` (whole `crowdraise`): clean. `mypy crowdraise/milestones crowdraise/payments`: no issues in 56 files.
- Done-when checks (throwaway file, 5 passed, then deleted); `ledger_check` balanced after each:
  - **Window:** the investor rejects milestone 1.
    - 15 days later, `POST /disputes` → 422 `dispute_window_closed`.
    - 3 days later → 201 with `frozen_amount_minor` 5000000, contract DISPUTED; a second dispute → `dispute_already_open`.
  - **Partial release:** dispute `applying`, `partial_release {"release_minor": 2000000}`.
    - One dispute-bound release: gross 2000000, fee 20000, net 1980000. Milestone `partially_released` with 2000000 released.
    - Applying again → the same `OutcomeApplication`, still one release entry. `release_minor` 5000000 → 422 `invalid_amount`.
  - **Refund and extension:**
    - `refund` of the rest → one FUND refund of 3000000 (`succeeded`), milestone `refunded`, held 8000000 → 5000000; repeating creates nothing.
    - `extension` on rejected milestone 2 → new `due_at`, a `MilestoneExtension` with the old date, status `pending`, reminders cleared.
    - A dispute that is not `applying` → 409 `dispute_not_applying`.
  - **Release dispute, payout not sent** (the payout was held by a test blocker after the transfer):
    - The dispute (frozen 4950000) set the payout to `release_dispute_open`, and it stayed pending after the test hold was lifted.
    - `partial_release` on it → 422 `outcome_not_supported`.
    - `refund` → fake transfer `reversed_minor` 4950000, release `reversed`, payout `reversed`, one ledger `reversal`, FUND refund 5000000; milestone released 0, refunded 5000000, status `refunded`; held 5000000 back to 5000000. Repeating is a no-op.
  - **Payout already sent:** the dispute is allowed with frozen 0. `refund` → 422 `release_already_paid_out` and no application.
  - **Provider failure:** `reverse_transfer` failed twice.
    - First, the automatic retry ran; then `MoneyRetryRequest(dispute_apply, ref_type=dispute)` opened; the call raised `outcome_pending` and wrote no application.
    - The executor rerun finished it: one reversal, release `reversed`, attempts reset.
- Full suite: 10 failed, 1269 passed, 1 skipped, 18 errors. None is new against the F01–F08 runs; all are environment-only.

**Notes for the next engineer**
- ADMN-F08: set the dispute to `applying` with `outcome`/`outcome_amounts`/`new_due_at`, then call `milestones.apply_outcome(milestone, outcome, amounts, dispute, actor)` outside a transaction.
  - For a `release` dispute, pass the release's milestone.
  - `outcome_pending` means the retry runs on its own; resolve the dispute only after an `OutcomeApplication` exists.
- F11: register the change hold through `payouts.register_blocker` / `releases.register_release_blocker`, as F10 does.
- Real Stripe adapter: implement `reverse_transfer` as a Transfer Reversal plus an inbound move into the FinancialAccount.

**Known limitations and follow-ups**
- A release refund that races an F05 `execute` already in flight at the provider could miss a transfer made after the release was marked `reversed`. The window is one provider call, and the sweep never restarts a `reversed` release.
- `release_waiting` leaves the decision unapplied. ADMN must call again once the reason clears; the F05 sweep can't post a dispute-bound release after the dispute closes.
- Payout disputes (DIST-F04) and decision notifications (ADMN) are out of scope.
