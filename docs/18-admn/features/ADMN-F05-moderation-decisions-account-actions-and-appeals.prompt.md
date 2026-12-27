# ADMN-F05: Moderation decisions, account actions and appeals

Module: ADMN (Admin Panel & Dispute Resolution)   Order: 5 of 15   Size: M
Depends on: ADMN-F04, AUTH-F07   Unlocks: ADMN-F12, ADMN-F16

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/admn-module.md` (ADMN-A13 to A17) and the Implementation Reports of ADMN-F04, AUTH-F07 (`auth.deactivation`), CNTR (suspension holds) and MILE-F05 (payout blockers). Reuse them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All ADMN tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Let an Admin keep, hide or remove reported content, warn or suspend its owner, and let the owner appeal once to a different Admin (FR14.1.5, FR14.1.6, UC-A5, module rules 9 and 10).

## 2. Context From Earlier Work
Exists as built:
- `startups.services.set_moderation(startup, visible|hidden|removed, *, actor, reason 10–500, case_id)`, which already sends `moderation.decided`.
- `poc.publishing.takedown(poc, actor, reason 1–500)`, `clear_takedown`; `deals.messages.hide_message/restore_message(message, actor, reason)`.
- `auth.deactivation.suspend/reactivate(admin, user_id, reason)`, routes `/admin/users/{id}/suspend|reactivate`; suspension already places CNTR's `suspension` hold and blocks founder payouts.
- Notification types `moderation.decided`, `moderation.appeal_decided`, `account.warned`.

From earlier prompts: ADMN-F04 cases and adapters; MKT-F02 `services.decide(suspend|reinstate)`; MKT-F13 `hide_review/restore_review`; DIST-F04 `payout_holds`.

If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional
1. `POST /admin/moderation/{id}/decision {decision: keep|hide|remove, owner_action: none|warn|suspend, reason}` with `Idempotency-Key`.
2. Fill in the adapters' `apply` and `restore`:

| Target | hide | remove |
|---|---|---|
| `pitch` | `set_moderation(hidden)` | `set_moderation(removed)` |
| `poc_site` | `takedown` | `takedown` |
| `deal_message` | `hide_message` | `hide_message` |
| `listing` | `decide(suspend)` | `decide(suspend)` |
| `review` | `hide_review` | `hide_review` |

3. `AccountWarning` and `POST /admin/users/{id}/warn {reason, case_id?}` (area `accounts`); `GET /admin/users/{id}/moderation` with warnings, cases and account status.
4. `POST /moderation/{id}/appeal {text}` by the owner; `GET /moderation/cases` lists the owner's own decided cases; `POST /admin/moderation/{id}/appeal-decision {outcome: upheld|reversed, reason}`.
5. A reversed appeal calls `restore`, and withdraws the warning or lifts the suspension that this case caused.
6. Suspension holds the user's payouts of every kind: create a `user` payout hold (source `suspension`) and release it on reactivation. Subscribe to the account status event or `register_status_hook`, so AUTH's own suspend endpoint has the same effect.
7. Events `moderation.decided`, `moderation.appealed`, `moderation.appeal_decided`, `account.warned`; queue `appeals`.

### Business and validation rules
- Reason 10 to 2,000 characters; pass at most 500 to services with a lower limit, cut at a word, and keep the full text on the case.
- Decision only on `open`; the appeal only on `decided`, within 14 days, once, 20 to 2,000 characters: 409 `appeal_not_allowed` with `{reason: window|used|not_owner_decision}`. A `keep` without an owner action cannot be appealed.
- The appeal Admin must not be the deciding one: 403 `different_admin_required`. Both pass `coi.guard`.
- `suspend` needs the areas `moderation` **and** `accounts`. Admin accounts can't be suspended here.
- Reporters are told only "action taken" or "no action needed". The owner sees the decision and reason, never the reporters.
- Avoid double messages: PITCH already notifies the owner; the case must not notify again for pitches.
- If the target no longer exists, the case can still be decided, with `target_missing: true`.

### Non-functional
- Decision, target change and audit commit together where the service is transactional. If a service calls out (PoC unpublish), record the decision first, apply after commit, and show `apply_status`.

### Out of scope
- Automatic suspension, moderation of files.

## 4. Design
- **Decisions go through each module's own service**, so its rules (for example clearing a live demo URL) still hold.
- **Hide and remove differ only for pitches.** Other modules have one invisible state; the case keeps which was chosen (ADMN-A14).

## 5. Architecture Diagrams
```mermaid
stateDiagram-v2
  [*] --> open: first report
  open --> decided: keep, hide or remove
  decided --> appealed: owner, once, within 14 days
  appealed --> closed: different Admin, final
  decided --> closed: 14 days without appeal
```

## 6. Implementation Steps
1. Fill in the adapters and write the decision service.
2. Write warnings, the suspension payout hold and its release; run the AUTH, CNTR and MILE suites.
3. Write appeals and the daily closing task (beat, pinned test).
4. Run the checks and update the documents.

## 7. Done when
- [ ] `make lint` is clean. The full suite is green with fakes forced (your `infra/.env` may select real providers): `PROVIDER_EMAIL=fake PROVIDER_PUSH=fake PROVIDER_LLM=fake PROVIDER_OAUTH_GOOGLE=fake PROVIDER_OAUTH_LINKEDIN=fake make test`.
- [ ] `python manage.py makemigrations --check` reports no changes.
- [ ] Manual check: hide a reported message → both parties see it hidden; the sender appeals; the same Admin → 403; another reverses it → the message is back.
- [ ] Removing a PoC unpublishes it; reversing clears the takedown.
- [ ] Shell: suspending a user puts their contracts on hold and `payouts.blockers` returns a reason; reactivation releases the payout hold.
- [ ] A second appeal, or one on day 15 → 409.
- [ ] `/api/v1/schema` lists `admin_moderation_decision`, `moderation_appeal`, `moderation_cases_mine`, `admin_moderation_appeal_decision`, `admin_user_warn`.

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
