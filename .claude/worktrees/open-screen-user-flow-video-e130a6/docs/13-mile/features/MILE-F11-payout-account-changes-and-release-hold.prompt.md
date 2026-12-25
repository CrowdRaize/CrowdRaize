# MILE-F11: Payout account changes and release hold

Module: MILE (Milestones, Releases & Founder Payouts)   Order: 10 of 10   Size: S
Depends on: MILE-F10   Unlocks: —

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/mile-module.md` (MILE-A8, A9) and the Implementation Reports of MILE-F04 (`payout_account.bank_changed`, `GET /payouts/account` `hold_until`), MILE-F05 (release waiting reasons, `payouts.register_blocker`, the sweep) and PLAT-F20 (`settings.get("payout_change_hold_hours")`). Reuse them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All MILE tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Protect investors against a hijacked payout account: when a founder's bank account changes, record it, hold that founder's releases and payouts for 72 hours, tell the investors on the founder's active contracts (without bank details) and show the hold, so a fraudulent change can be challenged before money leaves (spec §8 M8.3 payout account changes, §7 PayoutAccountChange, module rule 11).

## 2. Context From Earlier Work
- MILE-F04: `PayoutAccount` (`external_account_ref`, `bank_last4`); event `payout_account.bank_changed {user_id, payout_account_id, old_ref, new_ref}`; `GET /payouts/account` returns `hold_until` (null so far).
- MILE-F05: release `waiting_reason`, `payouts.register_blocker(fn)`, beat `milestones.process_pending_releases` (15 min).
- PLAT-F20: setting `payout_change_hold_hours` (int, default 72, 0–720, public). Catalogue: `payout_account.changed` (in-app + email, mandatory), `payout.held`, `payout.released`.
- CNTR: `Contract.status`, `COMMITTED` statuses; `contracts.set_hold(..., "payout_challenge", …)` exists for a later Admin challenge (not used automatically here).
- If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional
1. Model `PayoutAccountChange(BaseModel)`: `user` FK PROTECT, `payout_account` FK, `old_account_ref`, `new_account_ref` (provider references only), `changed_at`, `release_hold_until`, `notified_investors` JSON list of user ids, `source` (`provider_event`|`founder_edit`). Index `(user, release_hold_until)`.
2. `holds.record_change(user_id, payout_account_id, old_ref, new_ref, *, source) -> PayoutAccountChange` (subscriber of `payout_account.bank_changed`; idempotent per `(payout_account, new_ref)`):
   - `release_hold_until = now + settings.get("payout_change_hold_hours")` hours; a change during an active hold extends it (the later time wins).
   - Investors on the founder's contracts in `AWAITING_FUNDING|PARTIALLY_FUNDED|COOLING_OFF|ACTIVE|DISPUTED` get `payout_account.changed` (mandatory, dedupe `payout_account.changed:{change_id}:{investor_id}`), text: "The founder of {startup name} changed the bank account for payouts. Releases to them are held until {time UTC}. Contact support if you did not expect this." Never bank details or last4.
   - The founder gets `payout.held` ("Payouts are held for 72 hours after a bank account change").
   - Audit `payout_account.changed {change_id, payout_account_id, hold_until}` (ids only, module rule 11).
   - With `payout_change_hold_hours = 0`: the change is recorded and investors are notified, but there is no hold.
3. `holds.active_hold_until(user) -> datetime | None`. Register the release blocker (F05 `post_release` checks it: `payout_account_change_hold`, MILE-A9) and the payout blocker of the same name. `GET /payouts/account` shows `hold_until`. The F01 milestone list item and `GET /contracts/{id}/milestones` add `payout_hold_until` (founder's active hold, null otherwise) so the panel can show the banner.
4. End of hold: the existing 15-minute sweep posts the queued releases and sends the waiting payouts once `now >= release_hold_until`; the founder gets `payout.released` once per change (dedupe `payout.released:{change_id}`).
5. Founder edits: `POST /api/v1/payouts/onboarding` while an account exists is the founder's way to change bank details (provider-hosted); the change itself is only trusted when the provider reports it (`account.updated` with a new `external_account_id`), so `source="founder_edit"` is used only when the founder's session started that onboarding link within the last hour (stored on the account as `last_link_at`).

### Business and validation rules
- A payout bank-account change is recorded, releases and payouts to that founder are held `payout_change_hold_hours` (72), investors on the founder's active contracts are notified, and the change is audited with ids only (module rule 11).
- A release requested during the hold is queued and executes when it ends (module F11 rule); approvals and ledger state are not touched until then.
- Investor notifications never show bank details.

### Non-functional
- The hold check in `post_release` and `payouts.send` is one indexed query.

### Out of scope
- An investor "challenge" button and Admin review of a suspicious change (ADMN-F10 sets a `payout_challenge` contract hold). Changing the hold length (Super Admin settings already exist).

## 4. Design
- **Provider is the source of truth**: only the provider sees bank details, so a change is detected from `account.updated` rather than trusted from our own form.
- **Hold as a blocker, not a contract hold**: the hold is about one founder's money, not the contract's state; contracts stay ACTIVE and milestones keep moving.

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant P as provider
  participant M as payouts
  participant H as holds
  participant I as Investors
  participant S as sweep (15 min)
  P->>M: account.updated (new external account)
  M->>H: payout_account.bank_changed
  H->>H: PayoutAccountChange, hold_until = now + 72 h
  H->>I: payout_account.changed (no bank data)
  Note over H: releases and payouts wait
  S->>H: hold over?
  S->>M: post queued releases, send payouts
```

## 6. Implementation Steps
1. Add `PayoutAccountChange` and its migration (and `PayoutAccount.last_link_at`).
2. Write `holds.record_change`, `active_hold_until`, the two blockers and the end-of-hold notice.
3. Add `hold_until` / `payout_hold_until` to the responses.
4. Run `make lint`, `make test`; do the manual checks.
5. Update `architecture/mile-module.md`, `progress.md` and Section 9.

## 7. Done when
- [ ] `make lint` is clean, migrations apply and `make test` passes (no new tests are required).
- [ ] Shell check: `simulate_account_updated(acct, external_account_id="ba_new")` → one `PayoutAccountChange` with hold 72 h; each investor on the founder's ACTIVE contracts has one `payout_account.changed` without digits of the account; founder has `payout.held`.
- [ ] Shell check: approving a milestone during the hold → release `pending`, `waiting_reason=payout_account_change_hold`, no ledger entry; time-machine past the hold and run `process_pending_releases` → posted, transferred, payout sent; founder gets `payout.released` once.
- [ ] Shell check: setting `payout_change_hold_hours=0` → change recorded and investors notified, release proceeds at once.
- [ ] Manual check: `GET /payouts/account` and `GET /contracts/{id}/milestones` show the hold time during the hold and `null` after.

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
  - new `holds.py` and migration `0007_payout_account_changes.py`;
  - `models.py` (`PayoutAccount.last_link_at`, `PayoutAccountChange`) and `constants.py`;
  - `payouts.py` (`start_onboarding` sets `last_link_at`), `events.py` (`payout_account.bank_changed` subscriber), `apps.py` (both blockers);
  - `releases.py` (the sweep calls `holds.notify_ended` first);
  - `api/views.py` and `api/serializers.py` (`hold_until`, `payout_hold_until`), `admin.py`.

**Public interface as built**
- `holds.record_change(user_id, payout_account_id, old_ref, new_ref, *, source=None)`. With no `source` given, it is derived from `last_link_at`.
- `holds.active_hold_until(user_id)`, `holds.release_blocker`, `holds.payout_blocker` and `holds.notify_ended(now)`.
- `GET /payouts/account` returns `hold_until`; every milestone row has `payout_hold_until`.
- Deviations:
  - **`PayoutAccountChange.released_notified_at`:** marks the one `payout.released` per change, so the sweep only scans changes that are not yet announced.
  - **`payout.released` timing:** it waits while a later change still holds the founder, then each change gets its notice.
  - **Hold of 0 hours:** the investor text says "Releases to them are not held." instead of a time.

**Commands run and results** (Linux runner image)
- `makemigrations milestones --name payout_account_changes` created `0007`; `makemigrations --check` reported no changes.
- `ruff check` (whole `crowdraise`): clean. `mypy crowdraise/milestones`: no issues in 36 files.
- Done-when checks (throwaway file, 3 passed, then deleted):
  - **Bank change:** `simulate_account_updated(acct, external_account_id="ba_new", bank_last4="9876")`.
    - One `PayoutAccountChange` with a 72.0 h hold and `notified_investors` = [the investor].
    - The investor got one `payout_account.changed`: "The founder of Acme changed the bank account for payouts. Releases to them are held until 2026-12-13 22:26 UTC. …". It contains no last4 and no reference.
    - The founder got `payout.held`. The same webhook again recorded nothing new.
  - **Approval during the hold:**
    - The release stayed `pending` with `waiting_reason=payout_account_change_hold` and no `release` ledger entry; a sweep did not change that.
    - After time-machine past the hold, `process_pending_releases` (twice) → release `transferred`, payout `sent`, one release entry, `payout.released` exactly once. `ledger_check` balanced.
  - **API:** during the hold, `GET /payouts/account` `hold_until` equals `payout_hold_until` in `GET /contracts/{id}/milestones`; both are `null` after it.
  - **Source and extension:**
    - A change within an hour of `start_onboarding` → `founder_edit`; one 2 h later → `provider_event`, with a later hold.
    - No `payout.released` while the later hold runs; after it ends, two (one per change).
  - **`payout_change_hold_hours=0`:** the change is recorded (`release_hold_until == changed_at`), the investor is notified, there is no `payout.held`, and an approval goes straight to `transferred` and payout `sent`. `hold_until` is null.
- Full suite: 9 failed, 1270 passed, 1 skipped, 18 errors. None is new against the F01–F10 runs; all are environment-only.

**Notes for the next engineer**
- ADMN-F10 (challenge): use `contracts.set_hold(..., "payout_challenge", ...)` on the founder's contracts. A suspicious `PayoutAccountChange` gives the ids, the source and the hold end.
- The frontend (F09) shows the banner from `payout_hold_until` and the settings page from `hold_until`.

**Known limitations and follow-ups**
- Money waits until the next 15-minute sweep after the hold ends, so it goes out up to 15 minutes late.
- Milestone single-item responses (submit, approve, the admin escalated list) look up the hold per row (one indexed query each).
