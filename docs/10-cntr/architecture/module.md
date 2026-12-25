# Module 10 CNTR: Contract Core & State Machine

Build order: **10** of 19  ·  Code: `CNTR`  ·  Features: 9  ·  Spec source: M7 part 1 (FR7.1.1, FR7.1.3, FR7.1.4; BO-7; REL-1; PER-3; §9; §5.2 rule 3); FR7.1.1 and FR7.1.4 as amended [ADM]; D-13, D-18; §9 held payments [PAY]

Status: feature prompt files generated (Phase 2 and 3). 1 feature(s) marked (FE) are built by the frontend engineer from the frontend spec and get no Implementer prompt file; the backend features provide every API they need.

## 1. Purpose

Own the Contract record and the nine-state contract lifecycle: one transition function that locks, version-checks, audits, broadcasts and notifies; holds; the cooling-off timer and cancellation requests; raising disputes and freezing; termination; and the release-authorization tokens that make the state machine the only authority for moving held money. Other modules attach side effects by subscribing to `contract.state_changed`. The dispute workflow and decisions are in ADMN.

## 2. Scope

- Contract entity created from a confirmed Deal Summary (status DRAFT) with an immutable terms snapshot.
- Transition engine implementing every row of spec §9, guards, `status_version`, audit, RT push, notifications, domain events (FR7.1.1).
- Dashboard real-time channel and client reconcile protocol (FR7.1.3, REL-1, PER-3).
- Cooling-off timer, expiry → ACTIVE; investor cancellation or fraud report opens a dispute (FR7.1.4 as amended, D-18).
- Disputes: generic Dispute record, subject registry, raise with window check, freeze (BO-7); workflow and decisions in ADMN.
- Termination: mutual and admin; DRAFT cancellation when the deal is abandoned.
- Release eligibility and single-use release authorization tokens (FR8.1.1, SEC-4).
- Web contract list/detail with live state timeline, held-payment line and hold banner.
- Holds: `on_hold` flag with source, set/clear services, suspension freeze (D-13).

### Not in scope

- Drafting clauses, PDFs, e-sign (LEGAL drives DRAFT → PENDING_SIGNATURES → AWAITING_FUNDING through this engine).
- Held payment, payments, refunds (FUND reacts to events).
- Milestones and releases (MILE), distributions (DIST).
- Dispute responses, workspace, decisions and their application (ADMN).

## 3. Dependencies

| Module | What this module uses from it |
|---|---|
| 01 PLAT (Platform Foundation) | audit, outbox, RT, notifications, idempotency |
| 02 AUTH (Authentication & Authorization) | permissions |
| 09 NEGO (Assisted Chat Mode / Negotiation) | confirmed deal summary, `deal.agreed`, `deal.abandoned` |

Used by: LEGAL, FUND, MILE, DIST, DASH, ASST, MKT, ADMN, MOB

## 4. User stories

- As founder and investor, we see our contract's state change on our dashboards within 2 seconds of any transition.
- As either party, I can raise a dispute during cooling-off or once active, which freezes all releases until an admin resolves it.
- As an Admin, I can put a contract on hold so nothing advances until I clear it.
- As both parties, we can mutually terminate an active contract.
- As an investor, I can ask to cancel during cooling-off; an Admin confirms it and the contract ends with a refund of the held payment.

## 5. Features

Ordered so each feature depends only on earlier features (in this module or in earlier modules).

| # | ID | Feature | Size | Depends on | Spec |
|---|---|---|---|---|---|
| 1 | CNTR-F01 | Contract entity and creation from a confirmed summary | M | NEGO-F12 | §7 Contract, FR6.1.4 (record) |
| 2 | CNTR-F02 | State machine transition engine | L | CNTR-F01, PLAT-F06, PLAT-F15, PLAT-F16 | FR7.1.1, §9 |
| 3 | CNTR-F03 | Dashboard real-time channel and reconcile | S | CNTR-F02, AUTH-F08 | FR7.1.3, REL-1, PER-3 |
| 4 | CNTR-F04 | Cooling-off timer | M | CNTR-F02 | FR7.1.4 |
| 5 | CNTR-F05 | Dispute record, subject registry, raise and freeze | M | CNTR-F04, PLAT-F12 | BO-7, §1.2 [X], §9 |
| 6 | CNTR-F06 | Termination and draft cancellation | S | CNTR-F02 | §8 M7.9, §9 |
| 7 | CNTR-F07 | Release eligibility and authorization tokens | S | CNTR-F05 | FR8.1.1, SEC-4, §5.2 rule 3 |
| 8 | CNTR-F08 | Web contracts list and detail (FE) | M | CNTR-F06, CNTR-F03, NEGO-F16 | §12 Contract detail |
| 9 | CNTR-F09 | Contract holds and suspension freeze | S | CNTR-F07, AUTH-F07 | FR7.1.1 as amended, D-13 |

### CNTR-F01: Contract entity and creation from a confirmed summary  (M)

- **Description:** Contract model, creation on `deal.agreed` with immutable terms snapshot, list/detail APIs with participant access, and the `contract:` RT authorizer.
- **Inputs:** `deal.agreed` event or `POST /contracts {deal_id}`.
- **Outputs:** Contract in DRAFT; `contract.created` event.
- **Key rules:**
  - Creation rules per module rules.
  - Detail includes `status, status_version, funding_mode, currency, terms_snapshot, countdowns{cooling_off_ends_at}`.
  - Non-participants → 404 (admins may read).
- **Depends on:** NEGO-F12  ·  **Unlocks:** CNTR-F02, LEGAL-F03
- **Spec:** §7 Contract, FR6.1.4 (record)
- **Prompt file (Phase 2):** `features/CNTR-F01-contract-entity-and-creation-from-a-confirmed-summary.prompt.md`

### CNTR-F02: State machine transition engine  (L)

- **Description:** The single `transition()` function with the full §9 table, guard registry, row lock, version check, history, audit, outbox event, RT publish and notifications.
- **Inputs:** `transition(contract_id, event, actor, payload, expected_status_version)`.
- **Outputs:** Updated contract; `ContractTransition`; event `contract.state_changed`.
- **Key rules:**
  - Table, guards, side-effect ordering exactly per module rules.
  - 100% transition coverage (spec §10 Maintainability).
  - No HTTP endpoint triggers arbitrary events; only the feature endpoints and internal callers.
- **Depends on:** CNTR-F01, PLAT-F06, PLAT-F15, PLAT-F16  ·  **Unlocks:** CNTR-F03, CNTR-F04, CNTR-F06, FUND-F03
- **Spec:** FR7.1.1, §9
- **Prompt file (Phase 2):** `features/CNTR-F02-state-machine-transition-engine.prompt.md`

### CNTR-F03: Dashboard real-time channel and reconcile  (S)

- **Description:** Authorizer for `dashboard:{user_id}`, publish contract state to it, document the client reconcile-by-version protocol, and a latency test (≤2 s p95).
- **Inputs:** Transitions.
- **Outputs:** WS messages on `dashboard:{user_id}`.
- **Key rules:**
  - Only the user may subscribe to their dashboard channel.
  - Test: 50 transitions, measure publish → receive p95.
- **Depends on:** CNTR-F02, AUTH-F08  ·  **Unlocks:** CNTR-F08, DASH-F06
- **Spec:** FR7.1.3, REL-1, PER-3
- **Prompt file (Phase 2):** `features/CNTR-F03-dashboard-real-time-channel-and-reconcile.prompt.md`

### CNTR-F04: Cooling-off timer  (M)

- **Description:** Set cooling-off timestamps on entering COOLING_OFF and a beat task moving due contracts to ACTIVE when there is no open dispute and no hold.
- **Inputs:** `contract.state_changed` to COOLING_OFF.
- **Outputs:** Transition `cooling_off_elapsed`; events `cooling_off.started/ended`.
- **Key rules:**
  - Rules per module rules; time-machine in tests.
  - The cancellation request endpoint is part of CNTR-F05 (it opens a dispute).
- **Depends on:** CNTR-F02  ·  **Unlocks:** CNTR-F05
- **Spec:** FR7.1.4
- **Prompt file (Phase 2):** `features/CNTR-F04-cooling-off-timer.prompt.md`

### CNTR-F05: Dispute record, subject registry, raise and freeze  (M)

- **Description:** Generic Dispute model, subject registry with the `contract` subject, raise endpoint with window check and evidence, freeze via `dispute_raised`, the cooling-off cancellation and fraud-report kinds, and participant read endpoints.
- **Inputs:** `POST /disputes`, `POST /contracts/{id}/withdraw`.
- **Outputs:** Dispute `open`; transition `dispute_raised`; notification `dispute.raised` (mandatory) to the other party and admins.
- **Key rules:**
  - Rules per module rules; evidence documents must be clean and owned by the raiser.
  - `storage.register_access_rule('dispute_evidence', …)` lets both parties and admins with `disputes` view evidence.
  - No decision endpoint here (ADMN-F08).
- **Depends on:** CNTR-F04, PLAT-F12  ·  **Unlocks:** CNTR-F07, MILE-F10, DIST-F04, MKT-F13, ADMN-F03
- **Spec:** BO-7, §1.2 [X], §9
- **Prompt file (Phase 2):** `features/CNTR-F05-dispute-record-subject-registry-raise-and-freeze.prompt.md`

### CNTR-F06: Termination and draft cancellation  (S)

- **Description:** Mutual termination requests, admin termination, and automatic DRAFT cancellation on `deal.abandoned`.
- **Inputs:** `POST /contracts/{id}/terminate`, `.../agree`, `deal.abandoned`.
- **Outputs:** Transitions `terminated_mutual`, `terminated_admin`, `cancel`.
- **Key rules:**
  - Rules per module rules; pending requests expire after 7 days (beat task).
- **Depends on:** CNTR-F02  ·  **Unlocks:** CNTR-F08, LEGAL-F05
- **Spec:** §8 M7.9, §9
- **Prompt file (Phase 2):** `features/CNTR-F06-termination-and-draft-cancellation.prompt.md`

### CNTR-F07: Release eligibility and authorization tokens  (S)

- **Description:** `can_release`, issuing and consuming single-use release authorizations bound to (contract, milestone, amount).
- **Inputs:** Contract, milestone id, amount.
- **Outputs:** Raw token (once); consume → ok or `ReleaseNotAuthorized` (`409 release_not_authorized`).
- **Key rules:**
  - Token: 32 random bytes, URL-safe base64, SHA-256 stored, 15-min expiry.
  - Concurrent consumption of one token → exactly one succeeds.
- **Depends on:** CNTR-F05  ·  **Unlocks:** CNTR-F09, MILE-F02
- **Spec:** FR8.1.1, SEC-4, §5.2 rule 3
- **Prompt file (Phase 2):** `features/CNTR-F07-release-eligibility-and-authorization-tokens.prompt.md`

### CNTR-F08: Web contracts list and detail (FE)  (M)

- **Description:** Contracts list and detail page: state timeline from history, countdowns, held-payment balance, live updates via WS with version reconcile, raise-dispute dialog, request cancellation (during cooling-off), terminate request/agree.
- **Inputs:** Contract APIs and WS.
- **Outputs:** Routes `/contracts`, `/contracts/:id`.
- **Key rules:**
  - Legal disclaimer (LI-1) on the contract page.
  - Buttons shown per state, but server is the authority.
- **Depends on:** CNTR-F06, CNTR-F03, NEGO-F16  ·  **Unlocks:** LEGAL-F11, FUND-F10, ADMN-F20
- **Spec:** §12 Contract detail
- **Owner:** frontend engineer (frontend spec). No Implementer prompt file.

### CNTR-F09: Contract holds and suspension freeze  (S)

- **Description:** `set_hold`/`clear_hold` services, hold guards in the engine and in `can_release`, the suspension handler, and the "Under admin review" banner on the contract page.
- **Inputs:** `contracts.set_hold(...)`, `user.status_changed`.
- **Outputs:** Hold fields; `contract.held/cleared` events and notifications (mandatory).
- **Key rules:**
  - Rules per module rules; there is no user endpoint to clear a hold (ADMN-F10).
  - Banner never shows the hold reason text written by AI review; it shows the source only.
- **Depends on:** CNTR-F07, AUTH-F07  ·  **Unlocks:** LEGAL-F06
- **Spec:** FR7.1.1 as amended, D-13
- **Prompt file (Phase 2):** `features/CNTR-F09-contract-holds-and-suspension-freeze.prompt.md`

## 6. Data entities

| Entity | Fields | Notes |
|---|---|---|
| Contract | id, deal (1:1 active), summary_version, version (draft version), title, clauses:jsonb (LEGAL fills), terms_snapshot:jsonb (immutable copy of the confirmed summary), currency, funding_mode {lump_sum, phased}, status (§9), status_version:int, cooling_off_days, cooling_off_started_at, cooling_off_ends_at, term_end_date nullable (null = perpetual), esign_envelope_id, review_report:jsonb, founder, investor, startup, template_key, template_version, on_hold:bool, hold_reason, hold_source {ai_review, admin, suspension, payout_challenge} | §7 |
| ContractTransition | id, contract, from_status, to_status, event, actor_id, actor_kind {user, system, admin, webhook}, reason, status_version, created_at | History for timeline; also audited. |
| Dispute | id, subject_type {contract, milestone, release, payout, purchase}, subject_id, contract nullable, purchase nullable, raised_by, other_party, raised_from_status, kind {standard, cooling_off_cancellation, fraud_report}, requested_outcome nullable, reason (20–2000), evidence[] (Document ids), frozen_amount_minor, currency, status {open, awaiting_response, under_review, awaiting_second_approval, applying, resolved, rejected_out_of_window}, response, response_evidence[], response_due_at, decision_due_at, ai_summary{}, outcome, outcome_amounts{}, decided_by, resolved_at | §7; workflow fields are written by ADMN. |
| TerminationRequest | id, contract, requested_by, reason, founder_agreed_at, investor_agreed_at, status {pending, executed, cancelled} | Mutual termination (A). |
| ReleaseAuthorization | id, contract, milestone_id, amount_minor, currency, token_hash, issued_at, expires_at (+15 min), consumed_at | Single-use (SEC-4). |

### Relationships

```mermaid
erDiagram
  DEAL ||--o| CONTRACT : "contracts"
  DEAL_SUMMARY ||--o{ CONTRACT : "snapshot of"
  CONTRACT ||--o{ CONTRACT_TRANSITION : "history"
  CONTRACT ||--o{ DISPUTE : "has"
  CONTRACT ||--o{ TERMINATION_REQUEST : "has"
  CONTRACT ||--o{ RELEASE_AUTHORIZATION : "issues"
```

## 7. Business rules

1. States: DRAFT, PENDING_SIGNATURES, AWAITING_FUNDING, PARTIALLY_FUNDED, COOLING_OFF, ACTIVE, DISPUTED, COMPLETED, TERMINATED (A-08). COMPLETED and TERMINATED are terminal.
2. Events (names are the API of the engine): `send_for_signature`, `cancel`, `envelope_completed`, `envelope_failed`, `lump_sum_paid`, `phase_paid`, `final_phase_paid`, `funding_defaulted`, `cooling_off_elapsed`, `dispute_raised`, `milestone_approved`, `distribution_completed`, `completed`, `terminated_mutual`, `terminated_admin`, `dispute_resolved_continue`, `dispute_resolved_terminate`. The transition table maps (from, event) → to exactly as spec §9; any other pair → `409 illegal_transition` with `details{from, event}`.
3. `transition(contract_id, event, actor, payload, expected_status_version=None)`: `SELECT … FOR UPDATE`, optional version check (`409 version_conflict`), guard evaluation, update `status` and `status_version += 1` (self-transitions also bump), write `ContractTransition` + audit, `events.emit('contract.state_changed', {contract_id, from, to, event, status_version, payload})`, `rt.publish` on `contract:{id}`, `user:{founder}`, `user:{investor}`, and notify both parties (`contract.state_changed` I, P). All in one DB transaction; publish after commit.
4. Guards: `send_for_signature` requires `payload.both_approved` and `payload.numeric_verification_passed`; `send_for_signature` and `cooling_off_elapsed` also require `on_hold=false`; `cooling_off_elapsed` requires now ≥ `cooling_off_ends_at` and no open dispute; `completed` requires `payload.all_milestones_released` and (term_end_date is null → never auto-complete; else now ≥ term_end_date).
5. Contract created on `deal.agreed` (or `POST /contracts {deal_id}`): one non-terminal contract per deal (`409 contract_exists`); deal status → `contracting`; terms_snapshot copied from the confirmed summary; never changed afterwards (new summary → new contract version via LEGAL request-changes).
6. Cooling-off: entering COOLING_OFF sets `cooling_off_ends_at = now + cooling_off_days` (snapshot value, default 14 per A-12). A beat task every minute fires `cooling_off_elapsed` for due contracts.
7. Mutual termination: both parties must agree on the same `TerminationRequest` within 7 days; from ACTIVE → TERMINATED `{refund: 'remaining'}`. Admin termination from any non-terminal state. DRAFT is cancelled automatically on `deal.abandoned`.
8. Real-time payload on every transition: `{type: 'contract.state', contract_id, status, status_version, ts}`. Clients ignore payloads with `status_version` ≤ the one they have and refetch on gaps.
9. Every money/contract mutating endpoint requires `Idempotency-Key`.
10. Cooling-off cancellation (D-18): investor only, only in COOLING_OFF → opens a `contract` dispute with `kind=cooling_off_cancellation, requested_outcome=refund` (transition `dispute_raised`); either party may file a `fraud_report` the same way. `POST /contracts/{id}/withdraw` is kept as the entry point.
11. Disputes: `POST /disputes {subject_type, subject_id, reason, evidence[]}`; the subject registry (`disputes.register_subject(type, resolve_fn)`) maps a subject to (contract, other party, frozen amount, window end, freeze_fn). CNTR registers `contract` (window: any time in COOLING_OFF or ACTIVE). Outside the window → `422 dispute_window_closed`. Contract/milestone/release disputes transition `dispute_raised` → DISPUTED (one open contract-level dispute per contract); other subjects freeze only their own money via their `freeze_fn`.
12. Resolution events stay `dispute_resolved_continue` (→ `raised_from_status` rules) and `dispute_resolved_terminate`; only ADMN fires them.
13. Holds (D-13): `contracts.set_hold(contract, source, reason, actor)` / `clear_hold(...)` bump `status_version`, write history and audit, broadcast and notify (`contract.held/cleared`) without changing `status`. A handler on `user.status_changed` to `suspended` holds every non-terminal contract of that user (`source=suspension`).
14. Release eligibility: `can_release(contract)` = status ACTIVE, no open dispute and `on_hold=false`; or a dispute-bound authorization `issue_release_authorization(..., dispute_id)` while ADMN applies a decision in DISPUTED.
15. Signing and funding require the investor's current accreditation (`eligibility.require_accreditation`, LI-9).

## 8. Draft public interface

Routes are under `/api/v1` unless they start with `/health`, `/internal`, `/ws` or `/v1` (AI service). Conventions are in `02-implementer-instructions.md`.

- `POST /contracts {deal_id}` (internal/admin; normally automatic), `GET /contracts?status=`, `GET /contracts/{id}` (state, countdowns, history), `GET /contracts/{id}/history`
- `POST /contracts/{id}/withdraw {reason, evidence[]}` (opens a cooling-off cancellation dispute)
- `POST /contracts/{id}/terminate {reason}` (party → mutual request; admin → immediate), `POST /contracts/{id}/terminate/{request_id}/agree`
- `WS /ws/dashboard:{user_id}` and `WS /ws/contract:{id}`
- Python: `contracts.transition(...)`, `contracts.register_guard(event, fn)`, `contracts.can_release(contract)`, `contracts.issue_release_authorization(...)`, `contracts.consume_release_authorization(...)`, `contracts.for_participant(user, id)`
- Events: `contract.created`, `contract.state_changed`, `dispute.raised`, `cooling_off.started`, `cooling_off.ended`, `contract.held`, `contract.cleared`
- `POST /disputes {subject_type, subject_id, reason, evidence[]}`, `GET /contracts/{id}/disputes` (subject types: contract, milestone, release, payout, purchase)
- Python: `disputes.register_subject(type, resolve_fn)`, `disputes.raise_(...)`, `contracts.set_hold(...)`, `contracts.clear_hold(...)`

## 9. Acceptance criteria

- [ ] Every §9 transition (20 rows) has a passing test, plus a test that every other (state, event) pair returns 409.
- [ ] Two concurrent transitions on the same contract: exactly one succeeds (Postgres row-lock test).
- [ ] Both parties' dashboards receive the state push within 2 s (p95) in the integration test.
- [ ] A hold blocks send-for-signature and cooling-off expiry and bumps `status_version` without changing `status`.
- [ ] A dispute raised outside its subject's window returns 422.
- [ ] Releases are impossible outside ACTIVE, while a dispute is open or while on hold (authorization refused).

## 10. Assumptions that apply

See `00-overview.md` §3: A-02, A-08, A-12, A-21, A-22. Rules in this file marked "(A)" are module-level assumptions filling a gap in the spec.
