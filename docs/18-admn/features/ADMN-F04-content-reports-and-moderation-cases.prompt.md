# ADMN-F04: Content reports and moderation cases

Module: ADMN (Admin Panel & Dispute Resolution)   Order: 4 of 15   Size: M
Depends on: ADMN-F03, PITCH-F08, NEGO-F02, MKT-F08, POC-F10   Unlocks: ADMN-F05, ADMN-F20

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/admn-module.md` (ADMN-A10 to A13) and the Implementation Reports of ADMN-F03, PITCH-F08, NEGO (message moderation), POC-F10 (system reporter) and MKT-F13 (review hooks). Reuse them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All ADMN tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Let users and the system report harmful content, group reports about the same thing into one case, and show an Admin what they need to judge it (FR14.1.4, UC-A4, module rule 9).

## 2. Context From Earlier Work
Exists as built:
- `startups.services.set_moderation(...)`; `deals.messages.message_for_report(user, message_id)`; `poc.reporting.register_system_reporter(fn(target_type, target_id, reason_code, details))`.
- `HasAdminPermission("moderation")`, throttles in `platform/throttling.py`.

From earlier prompts: MKT-F03 published listings, MKT-F13 `marketplace.review_for_report`, ADMN-F01 queues, ADMN-F03 `coi.guard`.

If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional
1. Create the app `crowdraise.moderation` (label `moderation`).
2. Models `ContentReport` and `ModerationCase` (`module.md` §6). Partial unique: one case per `(target_type, target_id)` with status `open`.
3. Target adapters in `moderation/targets.py`, one per type (`pitch`, `poc_site`, `deal_message`, `listing`, `review`):
   `visible_to(user, target_id) -> Target|None`, `owner_id`, `snapshot() -> dict`, `parties() -> list[user_id]`, `apply(decision, actor, reason, case_id)`, `restore(...)`. `apply` and `restore` are filled in by F05.
4. `POST /reports {target_type, target_id, reason, details}` → 201 `{report_id}`.
5. `reports.file_system_report(target_type, target_id, reason, details)`; register it with POC, mapping POC's reason codes to the report reasons.
6. The case stores a **snapshot** of the content when it opens, so a later edit does not hide what was reported.
7. `GET /admin/moderation?status=&target_type=&cursor=` (most reports first, then oldest) and `GET /admin/moderation/{id}`: snapshot, current content, reports (reason, details, count), owner, the owner's earlier cases and warnings.
8. Event `report.created {report_id, case_id}`, queue `moderation`, and a notification to `moderation` Admins when a case **opens** (type `report.created`, prefix added to the catalogue).

### Business and validation rules
- The reporter must be able to see the target; otherwise 404. Reporting one's own content → 409 `own_content`.
- One report per reporter and target in 24 hours: 429 `already_reported`.
- `details` up to 2,000 characters; required when the reason is `other`.
- There is **no** target type for private agent panels, positions, risk reports or briefings, and none may be added.
- A deal message case shows the reported message and up to two messages before and after it, from the shared room only.
- The case view names reporters by id and role only. The owner never learns who reported.
- A report on a target with an open case joins it. After a decision, a new report opens a new case.

### Non-functional
- Race-safe grouping (unique constraint and retry). Never log content or details.

### Out of scope
- Decisions (F05), automatic scanning.

## 4. Design
- **Adapters keep content rules in one table** and let F05 act without knowing each module.

## 5. Architecture Diagrams
```mermaid
flowchart LR
  U[User report] --> R[(ContentReport)]
  S[POC system report] --> R
  R --> C[(ModerationCase, one open per target)]
  C --> Q[moderation queue]
  T[target adapters] --> C
```

## 6. Implementation Steps
1. Create the app, models and migration.
2. Write the five adapters' read side, the report service and the POC hook.
3. Write the views; add the catalogue type (pinned test).
4. Run the checks and update the documents.

## 7. Done when
- [ ] `make lint` is clean. The full suite is green with fakes forced (your `infra/.env` may select real providers): `PROVIDER_EMAIL=fake PROVIDER_PUSH=fake PROVIDER_LLM=fake PROVIDER_OAUTH_GOOGLE=fake PROVIDER_OAUTH_LINKEDIN=fake make test`.
- [ ] `python manage.py makemigrations --check` reports no changes.
- [ ] Manual check: two users report one pitch → one case with two reports; the same user again → 429.
- [ ] Reporting a message in someone else's deal → 404; target type `position` → 400.
- [ ] Shell: a POC system report opens a case with reporter `system`.
- [ ] Editing the pitch afterwards leaves the snapshot unchanged.
- [ ] `/api/v1/schema` lists `report_create`, `admin_moderation_list`, `admin_moderation_detail`.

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
