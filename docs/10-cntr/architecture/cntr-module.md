# CNTR module architecture (living document)

The Implementer updates this file after every feature: change the feature's node from `⬜ planned` to `✅ built`, add components, edges and data that really exist, and correct anything that differs from the plan. CNTR-F08 (web contracts list and detail) is built by the frontend engineer (A-31) and is shown for context only.

## Test pattern for this module

CNTR feature files do **not** ask for new automated tests. Each feature ends with a short "Done when" checklist (Section 7): the code is built as specified, migrations apply, `make lint` passes, the existing suite (`make test`) stays green, and a few manual shell or API checks work. After the last backend feature (CNTR-F09) the Implementer receives `tests/README.md`, which writes and runs the tests for all CNTR features together (including the 100% transition coverage that spec §10 requires). Then `cntr.module.prompt.md` runs the pipeline checks.

## Rules from spec v1.5 that shape this module

| Rule | What it means here |
|---|---|
| Held payments, no payment mode `[PAY]` | Every contract is funded through a held payment (FUND). CNTR has no payment-mode field and never describes CrowdRaise as holding or controlling money: user-facing text says "held payment", "your payment is held". CNTR never calls payment, e-sign or ledger code (A-02); it emits `contract.state_changed` and FUND, LEGAL, MILE and ADMN react. |
| Release only by state-machine authorization (FR8.1.1, SEC-4, §5.2 rule 3) | Money moves only with a single-use release authorization from CNTR-F07, issued in `ACTIVE` with no dispute and no hold, or while ADMN applies a decision. |
| Nine states, hold is a flag (D-13, A-08, A-22) | `DRAFT, PENDING_SIGNATURES, AWAITING_FUNDING, PARTIALLY_FUNDED, COOLING_OFF, ACTIVE, DISPUTED, COMPLETED, TERMINATED`; `on_hold` never changes `status`. |
| Cooling-off cancellation is a dispute (D-18, A-12) | The investor's cancellation and any fraud report open a `contract` dispute (`DISPUTED`); an Admin confirms; a confirmed cancellation ends in `TERMINATED` with a full refund instruction. |
| US market, USD, accredited investors (D-4, LI-9, Reg D 506(c)) | Contracts are USD only. Signing requires the investor's current accreditation (`eligibility.require_accreditation`, guard on `send_for_signature`, CNTR-A9); funding re-checks it in FUND. |
| Platform fee (D-35) | The 1% investor and 1% founder rates are copied into `terms_snapshot.fees` at creation so later setting changes never touch a contract; FUND and MILE read them there. |
| Disputes: raise here, decide in M15 `[ADM]` | CNTR owns the generic `Dispute` record, subject registry, raise, freeze and participant reads; ADMN owns response, review, decision and application (A-21). |
| LI-11 / LI-1 | CNTR produces no AI output. The legal disclaimer on the contract page (LI-1) is a frontend concern; no CNTR text gives investment advice. |

## Module assumptions (CNTR-A1 …)

These fill gaps in the spec or in earlier modules' plans. They are local to CNTR (not in `00-overview.md`).

| ID | Assumption | Why |
|---|---|---|
| CNTR-A1 | Two Django apps: `crowdraise.contracts` (Contract, ContractTransition, TerminationRequest, ReleaseAuthorization, ContractHold, engine) and `crowdraise.disputes` (Dispute, subject registry, raise, evidence rule). | The implementer instructions list both apps; the Dispute record serves four modules (A-21). |
| CNTR-A2 | `Contract.version` is the **draft version** (LEGAL owns it, as in LEGAL's `ContractVersion`). Contract does not use `VersionedModel`; optimistic concurrency is `status_version` + row lock. | Avoids two meanings of "version". |
| CNTR-A3 | One non-terminal contract per deal through a partial unique index; terminal contracts stay as history, so request-changes can cancel a `DRAFT` and later create a new contract for the same deal. | Spec "1:1 active". |
| CNTR-A4 | `terms_snapshot` is a flat copy of the confirmed summary terms plus `fees {investor_pct, founder_pct}` (strings, two decimals), taken from the summary if it has them, else from platform settings at creation. | FE renders `terms_snapshot.investment_amount` and `.fees`; spec M8 item 11 stores rates in the snapshot. |
| CNTR-A5 | The engine table has **26** `(state, event)` pairs: the 21 spec §9 rows with "dispute raised" and "investor cancels / fraud" both mapped to `dispute_raised`, and "Admin terminates" expanded over the 7 non-terminal states. `module.md` said "20 rows"; the acceptance test uses 26 and checks every other pair returns 409. | Exact enumeration. |
| CNTR-A6 | Transitions into `TERMINATED` carry `payload.refund`: `none` (nothing paid), `remaining` (held balance), `full` (everything the investor paid including the investor fee; used for a confirmed cooling-off cancellation, ADMN passes it). FUND follows it. | FUND needs one unambiguous instruction. |
| CNTR-A7 | State pushes go to `contract:{id}` (F02) and `dashboard:{founder|investor}` (F03). Nothing is published to `user:{id}`, which carries notifications. This replaces module rule 3's `user:{…}` publish. | FE spec and PLAT-F15 use `dashboard:` for lists; avoids duplicate pushes. |
| CNTR-A8 | The cooling-off end time is set once and never paused. A dispute that returns the contract to `COOLING_OFF` (`dispute_resolved_continue`, raised there, timer not elapsed) keeps the original end time; if it has passed, the contract goes to `ACTIVE`. | Spec §9 "if the timer has not elapsed". |
| CNTR-A9 | CNTR enforces accreditation as a guard on `send_for_signature` (LI-9). FUND enforces it again when it issues payment requests. | Rule 15 of the module; avoids a signed contract that can never be funded. |
| CNTR-A10 | Dispute evidence uses `Document.kind = "other"` (OQ-FE-13 default: 10 MB, pdf/png/jpeg). The access rule is registered for `other` and decides by dispute rows; when PLAT adds a dedicated kind it is registered too. | PLAT-F12 has no dispute-evidence kind. |
| CNTR-A11 | `contracts.register_held_balance_provider(fn)` / `contracts.held_balance(contract)`: FUND-F03 registers the provider; default returns 0. A contract dispute freezes `held_balance` at raise time, and a dispute-bound release authorization is capped by it. | CNTR must not import FUND. |
| CNTR-A12 | Holds block: signing, cooling-off expiry, releases, payouts (via `can_release`) and **mutual** termination. They do not block facts that already happened (signature webhooks, payments, `funding_defaulted`, `milestone_approved`, `distribution_completed`), nor admin termination or cancellation. | A hold must not hide a real payment or signature. |
| CNTR-A13 | `GET /disputes/{id}` (participant and admin read) lives in CNTR-F05 because the frontend links to `/disputes/{id}` right after a withdraw; ADMN extends the endpoint. | Needed by CNTR-S03 navigation. |
| CNTR-A14 | `kind=fraud_report` is accepted on a contract in `COOLING_OFF` and in `ACTIVE`; `cooling_off_cancellation` only through `POST /contracts/{id}/withdraw`. `POST /disputes` accepts optional `kind` and `requested_outcome` (OQ-FE-64 default). | Spec "either party may report fraud"; FE default. |
| CNTR-A15 | `term_end_date` is copied from `terms.term_end_date` when the summary carries one, else null (perpetual: the contract never auto-completes, spec §9). | NEGO's term keys have no term end. |
| CNTR-A16 | Admin endpoints in CNTR: `POST /contracts` (recovery) and admin `POST /contracts/{id}/terminate`, both with the `contracts` admin permission (2FA gate) and a mandatory reason of 10–2,000 characters. Queues and dashboards for admins are ADMN. | Module interface lists them. |
| CNTR-A17 | CNTR adds two notification catalogue entries if PLAT lacks them: `contract.termination_requested`, `contract.termination_expired` (in-app and push, not mandatory). | Spec §11 has no entry for a termination request. |
| CNTR-A18 | `deal.abandoned` cancels only a `DRAFT` contract. For a contract in any later state the handler logs `contract.abandon_ignored`; NEGO should not allow abandoning then. | Spec §9 only has the DRAFT row. |
| CNTR-A19 | Holds are rows (`ContractHold`) behind the `on_hold` flag, so overlapping sources clear independently. `on_hold`, `hold_source`, `hold_reason` mirror the most recent active hold. | Spec data model has one `hold_source`. |
| CNTR-A20 | A hold also blocks dispute-bound release authorizations; ADMN clears the hold before applying a release decision. The amount of a dispute-bound authorization must not exceed the dispute's `frozen_amount_minor`. | Conservative reading of spec §9 invariants. |
| CNTR-A21 | CNTR-F03 ships a management command `measure_contract_push_latency` so the 2-second budget is measured, not assumed. | PER-3 acceptance. |

## Assumptions about other modules (not final when these prompts were written)

NEGO, ADVS and MENT prompts were written in parallel with CNTR. CNTR relies on the names in their `module.md` §8. If a module was built with different names, adapt the call site, record the difference in your Implementation Report and do not change the other module unless a CNTR feature file says so. If something CNTR needs does not exist at all, stop and report.

| CNTR uses | Expected from | Used by |
|---|---|---|
| `BaseModel`, `CursorPagination`, `VersionConflict`, `DomainError`, money convention | PLAT-F04 | all |
| `@idempotent()` | PLAT-F05 | F01, F05, F06 |
| `audit.record(*, actor, action, target_type, target_id, data, before, after, reason)` | PLAT-F06 | all |
| `events.emit(type, payload, dedupe_key)`, `@events.subscribe(type)`, `events.drain()` | PLAT-F07 | all |
| `storage.require_clean`, `storage.register_access_rule` | PLAT-F12 | F05 |
| `rt.publish(channel, type, data)`, `rt.register_authorizer(prefix, fn(user_id, channel))`, built-in `dashboard` authorizer | PLAT-F15 | F01, F03 |
| `notify(user_id, event_type, *, body, payload, path, dedupe_key)` and catalogue entries `contract.state_changed`, `cooling_off.started/ended`, `dispute.raised`, `contract.held/cleared` | PLAT-F16 | F02, F04, F05, F09 |
| `settings.get("platform_fee_investor_pct" / "platform_fee_founder_pct" / "dispute_*")` | PLAT-F20 | F01, F05 |
| `IsActiveUser`, `HasRole`, `get_object_for_user`, event `user.status_changed` (+ new status in payload) | AUTH-F04, AUTH-F07 | F01, F09 |
| `HasAdminPermission(name)` and a permission lookup for admins (`contracts`, `disputes`) | AUTH-F10 | F01, F05, F06 |
| `eligibility.require_accreditation(user)` | ONBD-F13 / ONBD-F05 area | F02 |
| App `crowdraise.deals`: `Deal`, `deals.confirmed_summary(deal)`, status setter to `contracting`, events `deal.agreed {deal_id, summary_version}`, `deal.abandoned {deal_id}` | NEGO-F01/F12 | F01, F06 |
| `crowdraise.startups.Startup.name` | PITCH-F01 | F01 |

### Dispute registration and access

At startup, `DisputesConfig` registers the contract subject, the open-dispute check used by the cooling-off guard, and the evidence access rule for documents of kind `other`. The raise service locks the contract before reading its state and held balance. It writes the dispute, calls the transition engine, runs the subject freeze callback and records audit and outbox entries in one transaction. A partial unique index permits one open freezing dispute per contract.

Both parties receive the usual contract state update. The other party and active disputes admins also receive the dispute notification. Storage hides inaccessible evidence with 404. Readable evidence owned by someone else fails validation with 400. Contract detail exposes only the open dispute summary. Workflow decisions remain with ADMN.

### Termination and draft cancellation

Mutual termination locks the contract and the request before recording the second agreement. A partial unique constraint permits one pending request per contract. Leaving ACTIVE closes pending requests in the transition transaction. The outbox handler replays that cleanup against requests created by the event time. Celery expires overdue requests every 15 minutes and notifies the requester. The deal-abandoned subscriber cancels DRAFT contracts and logs later states. Admin termination requires the contracts area and MFA on the API. The contract history records the reason, and the state-change event carries the refund instruction for FUND.

### Release authorizations

MILE or ADMN issues a token for one contract, milestone, amount and optional applying dispute. Inside the same transaction as the ledger posting, consume that token before posting. The contract is locked and the blockers are checked again. The conditional update matches the hash and binding and rejects expired, revoked or consumed rows. If posting rolls back, the token consumption and audit entry roll back too. The raw token is returned only at issue.

### Contract holds and account suspension

The active ContractHold rows are unique per source. Set and clear operations lock the contract and update its hold fields from the latest active source, then write versioned history, audit and outbox entries. Both parties receive a state update and a notification without private reasons. The admin detail includes hold details. Terminal transitions clear active holds without a separate status version or hold notification.

AUTH's user.status_changed event uses the `to` field. A transition to suspended and creation of a contract with a suspended party each place the suspension hold. Reactivation leaves holds for admin review. Signing, cooling-off advance, release authorization and mutual termination recheck the flag under the contract lock.

## Hooks other modules must call (follow-ups for later threads)

| Hook | Who calls it | Why |
|---|---|---|
| `contracts.register_held_balance_provider(fn)` | FUND-F03 | frozen amount of a contract dispute and the cap for dispute-bound releases. Registered by `FundingConfig.ready()` with `funding.held.balance`. |
| `contracts.register_guard(event, fn)` / `register_enter_hook(status, fn)` | LEGAL, FUND, MILE as needed | extra guards and in-transaction side effects without CNTR importing them |
| `disputes.register_subject(type, resolve=, freeze=)` | MILE-F10 (`milestone`, `release`), DIST-F04 (`payout`), MKT-F13 (`purchase`) | one raise path (A-21) |
| `contracts.transition(contract_id, event, actor=, payload=)` | LEGAL (`send_for_signature`, `envelope_*`), FUND (`*_paid`, `funding_defaulted`), MILE (`milestone_approved`, `completed`), DIST (`distribution_completed`), ADMN (`dispute_resolved_*`, `terminated_admin`) | the only way to change status |
| `contracts.cancel`, `contracts.terminate_by_admin` | LEGAL-F05 (request changes), ADMN | DRAFT cancellation and admin termination |
| `contracts.set_hold` / `clear_hold` | LEGAL-F06 (`ai_review`), ADMN-F10 (`admin`, clear), DIST/MILE (`payout_challenge`), FUND-F04 (`funding`, signed phases do not add up), FUND-F07 (`funding`, reason `ach_return_after_funding`) | holds |
| `contracts.transition(contract_id, event, *, actor, payload=None, expected_status_version=None)` (package export) | FUND-F05, F08 | package-level wrapper of `services.transition`, added by FUND because the documented name was not exported |
| `contracts.issue_release_authorization` / `consume_release_authorization` | MILE (normal), ADMN apply step (dispute-bound) | release authority |
| Refund on `contract.state_changed` to `TERMINATED` using `payload.refund` | FUND-F-refund feature | CNTR-A6 |

## Transition table (engine, 26 pairs)

| From | Event | To |
|---|---|---|
| DRAFT | `send_for_signature` · `cancel` · `terminated_admin` | PENDING_SIGNATURES · TERMINATED · TERMINATED |
| PENDING_SIGNATURES | `envelope_completed` · `envelope_failed` · `terminated_admin` | AWAITING_FUNDING · TERMINATED · TERMINATED |
| AWAITING_FUNDING | `lump_sum_paid` · `phase_paid` · `funding_defaulted` · `terminated_admin` | COOLING_OFF · PARTIALLY_FUNDED · TERMINATED · TERMINATED |
| PARTIALLY_FUNDED | `phase_paid` · `final_phase_paid` · `funding_defaulted` · `terminated_admin` | PARTIALLY_FUNDED · COOLING_OFF · TERMINATED · TERMINATED |
| COOLING_OFF | `cooling_off_elapsed` · `dispute_raised` · `terminated_admin` | ACTIVE · DISPUTED · TERMINATED |
| ACTIVE | `milestone_approved` · `distribution_completed` · `completed` · `dispute_raised` · `terminated_mutual` · `terminated_admin` | ACTIVE · ACTIVE · COMPLETED · DISPUTED · TERMINATED · TERMINATED |
| DISPUTED | `dispute_resolved_continue` · `dispute_resolved_terminate` · `terminated_admin` | ACTIVE or COOLING_OFF · TERMINATED · TERMINATED |

## Real-time protocol (completed in CNTR-F03)

Message on `contract:{id}`, `dashboard:{founder_id}` and `dashboard:{investor_id}`: `{type: "contract.state", contract_id, status, status_version, on_hold, ts}`. Clients keep the highest `status_version` per contract: ignore `<=` local, apply and refetch history on `local + 1`, refetch the contract on a gap or after a reconnect.

## Component diagram

```mermaid
flowchart TB
  subgraph EARLIER["Built earlier"]
    NEGO[NEGO deals + confirmed summary<br/>deal.agreed, deal.abandoned]
    PLAT[PLAT audit, outbox, rt, notify, storage, settings]
    AUTH[AUTH roles, admin permissions,<br/>user.status_changed]
  end
  subgraph CNTR["crowdraise.contracts / disputes"]
    F01[F01 Contract + create_from_deal ⬜ planned]
    F02[F02 transition engine + history ⬜ planned]
    F03[F03 dashboard push + latency check ⬜ planned]
    F04[F04 cooling-off hooks + beat ⬜ planned]
    F05[F05 Dispute + subject registry ✅ built]
    F06[F06 termination + draft cancel ✅ built]
    F07[F07 release authorizations ✅ built]
    F09[F09 holds + suspension freeze ✅ built]
  end
  LATER[LEGAL, FUND, MILE, DIST, ADMN<br/>call transition, register hooks]
  WEB[F08 web contracts: frontend engineer]
  NEGO --> F01
  F01 --> F02
  PLAT --> F02
  F02 --> F03
  F02 --> F04
  F04 --> F05
  F02 --> F06
  F05 --> F07
  F07 --> F09
  AUTH --> F09
  F02 -. contract.state_changed .-> LATER
  LATER -. transition / hooks .-> F02
  WEB -.REST + WS.-> F01
```

## Data model (planned)

```mermaid
erDiagram
  DEAL ||--o{ CONTRACT : "has over time"
  CONTRACT ||--o{ CONTRACT_TRANSITION : "history"
  CONTRACT ||--o{ DISPUTE : "has"
  CONTRACT ||--o{ TERMINATION_REQUEST : "has"
  CONTRACT ||--o{ RELEASE_AUTHORIZATION : "issues"
  CONTRACT ||--o{ CONTRACT_HOLD : "holds"
  DISPUTE ||--o{ RELEASE_AUTHORIZATION : "binds optional"
  CONTRACT {
    uuid id PK
    string status
    int status_version
    jsonb terms_snapshot
    bool on_hold
    datetime cooling_off_ends_at
  }
  DISPUTE {
    uuid id PK
    string subject_type
    string kind
    string status
    bigint frozen_amount_minor
  }
```

## Public interface summary (update as built)

| Feature | Exposes |
|---|---|
| F01 | `Contract`, `ContractTransition`, `contracts.create_from_deal`, `for_participant`, `party_of`, `counterpart`; `GET/POST /contracts`, `GET /contracts/{id}`; RT authorizer `contract:`; event `contract.created` |
| F02 | `contracts.transition`, `Actor`, `TABLE`, `register_guard`, `register_enter_hook`, `allowed_events`; `GET /contracts/{id}/history`; event `contract.state_changed` |
| F03 | `contracts.realtime.publish_contract_state`, command `measure_contract_push_latency` |
| F04 | enter hooks, task `contracts.fire_cooling_off_elapsed` (60 s), `cooling_off_open`; events `cooling_off.started/ended` |
| F05 | `Dispute`, `disputes.register_subject`, `disputes.raise_`, `has_open_contract_dispute`, `contracts.register_held_balance_provider/held_balance`; `POST /disputes`, `POST /contracts/{id}/withdraw`, `GET /contracts/{id}/disputes`, `GET /disputes/{id}`; event `dispute.raised` |
| F06 | `TerminationRequest`, `contracts.terminate_by_admin`, `contracts.cancel`; `POST /contracts/{id}/terminate`, `POST .../terminate/{request_id}/agree`; task `contracts.expire_termination_requests` (15 min) |
| F07 | `contracts.can_release`, `release_blockers`, `issue_release_authorization`, `consume_release_authorization`, `ReleaseNotAuthorized` |
| F09 | `ContractHold`, `contracts.set_hold`, `contracts.clear_hold`; events `contract.held`, `contract.cleared`; handlers for `user.status_changed` and `contract.created` |

## Deviations from `module.md` (by design)

- Module rule 3 publishes to `user:{id}`; CNTR publishes to `contract:{id}` and `dashboard:{id}` instead (CNTR-A7).
- Acceptance "20 rows" becomes 26 `(state, event)` pairs (CNTR-A5).
- `module.md` purpose and scope mention a "payment mode" and "payment-mode badge"; spec v1.5 removed payment modes (every contract uses a held payment), so none exists.
- `ContractTransition` gets a `detail` column and a `ContractHold` table is added (CNTR-A19).
- `GET /contracts/{id}/history` and `GET /contracts/{id}/disputes` return the standard paginated shape (`{results, next_cursor}`) rather than the bare arrays in the frontend API table; the frontend reads `.results` like every other list.
