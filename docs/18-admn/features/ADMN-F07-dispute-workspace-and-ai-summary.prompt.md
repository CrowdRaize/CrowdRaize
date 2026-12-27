# ADMN-F07: Dispute workspace and AI summary

Module: ADMN (Admin Panel & Dispute Resolution)   Order: 7 of 15   Size: M
Depends on: ADMN-F06, DASH-F04, PLAT-F14   Unlocks: ADMN-F08

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/admn-module.md` (ADMN-A23 to A25) and the Implementation Reports of ADMN-F06, DASH-F04 and F05, MILE-F08, FUND-F06 and PLAT-F14. Reuse them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All ADMN tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Put everything an Admin may use to decide a dispute on one screen, add a neutral AI summary, and guarantee that no private agent or legal material ever appears there (FR14.1.9, FR14.1.10, SEC-9, module rules 2 and 5).

## 2. Context From Earlier Work
- `Contract`, `terms_snapshot`, transitions, holds; `deals.confirmed_summary`; `Milestone` with evidence and decisions; `statements.build`, `ledger.entries_for_contract`; phases, fees, refunds, releases, payouts; `progress.for_assistant(startup_id)` (no access check of its own).
- `Dispute.ai_summary` JSON; `jobs.start`; AI task registry; `FakeAIClient`.
- ADMN-F06 evidence rows; DIST-F03 allocations and MKT-F04 purchases for the other subjects.
- Private models that must never appear: agent runs and outputs, positions, risk reports and questions, briefings, KYC images, advisory sessions.
- If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional
1. `GET /admin/disputes/{id}/workspace` (area `disputes`, after `coi.guard`) returns blocks: `dispute`, `parties` (display name, role, account status), `contract`, `deal_summary`, `subject` (milestone, release, allocation or purchase), `money` (held payment, phases, releases, refunds, fees, last 50 ledger entries), `progress`, `evidence` (both sides, with short-lived file links), `requests`, `history`, `ai_summary`, `allowed_outcomes` (from F08; an empty list until then).
2. A block that doesn't apply is `null` (a purchase dispute has no contract).
3. An explicit **allow-list serializer**: every field is named; no `fields = "__all__"`, no nested model serializers from other apps.
4. `sec9.PRIVATE_FIELDS`: model and field names that must not appear in any admin response, plus `sec9.assert_clean(payload)`, used by tests and in debug mode.
5. `POST /admin/disputes/{id}/ai-summary` → 202 `{job_id}`; the job stores `{summary, suggested_outcome, reasons[], generated_at, input_hash, ai labels}` in `Dispute.ai_summary`.
6. AI task `dispute_summary`: tier `chat`, class **`essential`**, no advisory scope, max 1,500 tokens; schema `dispute_summary.v1.json`. `suggested_outcome` is one of the outcomes or `none`.

### Business and validation rules
- The summary input is built from the workspace payload only, with party names replaced by "Party A" (raiser) and "Party B", and every text inside `<data source="...">`.
- Files are listed by name and type; their content is not sent.
- The summary is never applied by code, and F08 must not read it. The response labels it AI-generated and "advice for the Admin only".
- Summaries are refused before evidence closes: 409 `evidence_open`. New evidence marks the old one `stale`.
- One running job per dispute: 409 `summary_running`.
- Parties can never see the summary.

### Non-functional
- Workspace p95 under 800 ms with a constant query count. An audit row records each time an Admin opens a workspace.

### Out of scope
- Decisions (F08).

## 4. Design
- **Allow-list, not deny-list.** A new private field elsewhere can't leak, because it was never named here. The deny-list is only a second check in tests.

## 5. Architecture Diagrams
```mermaid
flowchart LR
  C[contract, terms] --> W[workspace serializer, allow-list]
  M[milestone, money, progress] --> W
  E[both sides' evidence] --> W
  P[agent output, positions, risk, briefings] -. never .-x W
  W --> A[Admin]
  W -->|names removed| AI[dispute_summary] --> S[(advisory summary)] --> A
```

## 6. Implementation Steps
1. Write one reader per block and the serializer; then `sec9.py`.
2. Add the AI task, schema, prompt and job; update pinned task tests.
3. Run the checks and update the documents.

## 7. Done when
- [ ] `make lint` is clean. The full suite is green with fakes forced (your `infra/.env` may select real providers): `PROVIDER_EMAIL=fake PROVIDER_PUSH=fake PROVIDER_LLM=fake PROVIDER_OAUTH_GOOGLE=fake PROVIDER_OAUTH_LINKEDIN=fake make test`.
- [ ] `python manage.py makemigrations --check` reports no changes.
- [ ] Manual check: a milestone dispute's workspace shows every block; a purchase dispute shows `contract: null`.
- [ ] `sec9.assert_clean` passes on a dispute whose deal has positions, agent output, a risk report and a briefing with marker texts.
- [ ] Shell with a scripted model: the prompt contains no party name or email.
- [ ] The summary changes nothing except `ai_summary`; the party's detail does not contain it.
- [ ] `/api/v1/schema` lists `admin_dispute_workspace` and `admin_dispute_ai_summary`.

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
