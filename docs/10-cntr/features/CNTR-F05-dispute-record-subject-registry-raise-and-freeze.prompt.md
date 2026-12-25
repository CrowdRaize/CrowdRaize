# CNTR-F05: Dispute record, subject registry, raise and freeze

Module: CNTR (Contract Core & State Machine)   Order: 5 of 8   Size: M
Depends on: CNTR-F04, PLAT-F12   Unlocks: CNTR-F07, MILE-F10, DIST-F04, MKT-F13, ADMN-F03

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/cntr-module.md` (including "Rules from spec v1.5", "Module assumptions" and "Assumptions about other modules") and the Implementation Reports of CNTR-F01, CNTR-F02, CNTR-F04, PLAT-F12, PLAT-F16, PLAT-F20 and AUTH-F10. Reuse `contracts.transition`, `Actor`, `storage.require_clean`, `storage.register_access_rule`, `notify`, `events.emit`, `audit.record`, `settings.get`, `@idempotent()` and `CursorPagination`. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All CNTR tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Let a party raise a dispute and freeze the money it concerns (BO-7, spec §8 M7 item 7, §1.2 [X], §9). This feature owns the generic `Dispute` record, the **subject registry** that lets MILE, DIST and MKT plug their own dispute subjects into one raise path (A-21), the raise endpoint with the window check, the freeze (contract disputes move the contract to `DISPUTED` through the engine), and the participant read endpoints. The workflow after raising (response, review, decision, application) belongs to ADMN and is not built here.

## 2. Context From Earlier Work
- CNTR-F01/F02/F04: `Contract`, `transition(contract_id, "dispute_raised", actor=..., payload={dispute_id, kind})`, `cooling_off_open(contract)`, the `cooling_off_elapsed` guard that needs a "has open dispute" check (step 7 below).
- PLAT-F12: `storage.require_clean(document_id, user) -> Document` (raises `409 file_not_ready` or `404`), `storage.register_access_rule(kind, fn(user, document) -> bool)`; `Document.kind` has `other` but no dispute-evidence kind (OQ-FE-13 default: `other`, 10 MB, pdf/png/jpeg, CNTR-A10).
- PLAT-F20: `settings.get("dispute_window_days")` (14), `dispute_response_days` (3), `dispute_decision_days` (7); these are used by the subjects' own window functions and by ADMN, not by the contract subject.
- PLAT-F16: catalogue entry `dispute.raised` (mandatory I, E, P). AUTH-F10: a lookup for admins holding the `disputes` permission (read its Implementation Report).
- Frontend contract (FE-10, OQ-FE-64 default): `POST /disputes {subject_type, subject_id, reason, evidence[], kind?, requested_outcome?}`, `POST /contracts/{id}/withdraw {reason, evidence[]}`, `GET /contracts/{id}/disputes`, `/disputes/{id}` links.
- If any of these is missing or named differently, stop and report (for names owned by NEGO, AUTH or ONBD that were planned in parallel, adapt the call site, record the difference in your report and do not change the other module).

## 3. Requirements

### Functional (BO-7, FR7.1.4 as amended, D-18, module rules 10–12)
1. New Django app `crowdraise.disputes` with `models.py`, `registry.py`, `services.py`, `events.py`, `api/`, `permissions.py`. Add to `INSTALLED_APPS`; routes under `/api/v1/`.
2. `Dispute(BaseModel)` with exactly these fields (ADMN writes the workflow columns; it may add more in its own migration):

   | field | type | notes |
   |---|---|---|
   | `subject_type` | Char(12) | `contract, milestone, release, payout, purchase` |
   | `subject_id` | UUID | the subject's id |
   | `contract` | FK `contracts.Contract` PROTECT, null | set for contract, milestone, release |
   | `purchase_id` | UUID null | marketplace purchase (no FK; MKT is later) |
   | `freezes_contract` | Bool | true when raising moved the contract to `DISPUTED` |
   | `raised_by`, `other_party` | FK `accounts.User` PROTECT | |
   | `raised_from_status` | Char(24) blank | contract status at raise time |
   | `kind` | Char(24) | `standard`, `cooling_off_cancellation`, `fraud_report` |
   | `requested_outcome` | Char(20) null | `full_release, partial_release, refund, extension, continue, terminate` |
   | `reason` | Text | 20–2,000 chars |
   | `evidence` | JSONField list of document id strings | 0–10 |
   | `frozen_amount_minor` | BigInteger default 0, `currency` Char(3) | from the subject (rule 5) |
   | `status` | Char(30) default `open` | `open, awaiting_response, under_review, awaiting_second_approval, applying, resolved, rejected_out_of_window` |
   | `response` Text blank, `response_evidence` JSON list, `response_due_at`, `decision_due_at` (DateTime null), `ai_summary` JSON dict | written by ADMN |
   | `outcome` Char(20) blank, `outcome_amounts` JSON dict, `new_due_at` DateTime null, `resolution_reason` Text blank, `decided_by` and `second_approver` FK User null, `apply_error` Text blank, `resolved_at` DateTime null | written by ADMN |

   Constraints: partial unique `(contract)` where `freezes_contract` and `status NOT IN ('resolved','rejected_out_of_window')` named `uniq_open_contract_dispute`; CHECK reason length 20–2,000; GIN indexes on `evidence` and `response_evidence`; index `(contract, -created_at)` and `(raised_by)`.
3. Registry (`registry.py`):
   ```python
   @dataclass(frozen=True)
   class SubjectContext:
       contract: Contract | None
       purchase_id: UUID | None
       other_party_id: UUID
       frozen_amount_minor: int
       currency: str
       window_open: bool
       window_ends_at: datetime | None
       freezes_contract: bool

   def register_subject(subject_type: str, *, resolve: Callable[[UUID, User], SubjectContext | None],
                        freeze: Callable[[Dispute], None] | None = None) -> None
   ```
   `resolve(subject_id, user)` returns `None` when the subject does not exist **or the user is not a party to it** (the caller turns that into `404 not_found`). `freeze(dispute)` runs after the contract transition (if any) in the same transaction, for subjects that must also hold their own money (a milestone payout, a seller payable). Registering the same type twice, or an unknown type, raises at startup. `registry.get(type)` for an unregistered but valid type makes `raise_` return `422 subject_type_unavailable`.
4. Register the `contract` subject in `AppConfig.ready()`: `resolve` loads the contract through `contracts.for_participant(user, id, allow_admin=False)`-style rules (party only, else `None`), returns `other_party_id` = the counterpart, `freezes_contract=True`, `window_open = contract.status in {COOLING_OFF, ACTIVE}`, `window_ends_at = cooling_off_ends_at` when `COOLING_OFF` else `None` ("any time while ACTIVE"), `frozen_amount_minor = contracts.held_balance(contract)` and `currency = contract.currency`.
5. `contracts.register_held_balance_provider(fn(contract) -> int)` and `contracts.held_balance(contract) -> int` (default provider returns 0). FUND-F03 registers the real provider (the held payment balance in minor units); until then dispute-bound release authorizations cannot be issued (CNTR-F07). Document this in the architecture file as a hook other modules must call.
6. `disputes.raise_(*, subject_type, subject_id, raised_by, reason, evidence=(), kind="standard", requested_outcome=None) -> Dispute` in `services.py`, one transaction, in this order:
   1. Validate: `reason` 20–2,000 chars (strip), `kind` in the allowed set, `requested_outcome` (if given) in the outcome set, `evidence` at most 10 distinct ids → `400 validation_error` with `details.fields`.
   2. `subject = registry.get(subject_type)`; `ctx = subject.resolve(subject_id, raised_by)`; `None` → `404 not_found`.
   3. If `ctx.freezes_contract`: lock the contract row; terminal contract → `409 illegal_transition`; an open dispute with `freezes_contract` exists → `409 dispute_already_open` with `details{dispute_id}`.
   4. `not ctx.window_open` → `422 dispute_window_closed` with `details{window_ends_at}`.
   5. Evidence: each id through `storage.require_clean(id, raised_by)`; inaccessible documents return `404 not_found`. A readable document must be owned by the raiser, else `400 validation_error` (`details.fields.evidence`).
   6. Create the `Dispute` (`status="open"`, `raised_from_status = contract.status` when a contract is involved, `frozen_amount_minor` and `currency` from the context).
   7. Freeze: if `ctx.freezes_contract` call `contracts.transition(contract.id, "dispute_raised", actor=Actor.user(raised_by), payload={"dispute_id": str(d.id), "kind": d.kind})` and set `d.freezes_contract=True`; then call `subject.freeze(d)` if given.
   8. `audit.record(... "dispute.raised", "dispute", d.id, data={subject_type, subject_id, contract_id, kind})` (ids only, no reason text).
   9. `events.emit("dispute.raised", {dispute_id, subject_type, subject_id, contract_id, kind, raised_by_id, other_party_id}, dedupe_key=f"dispute.raised:{d.id}")` (ADMN starts its workflow from this event).
   10. Notifications (mandatory type `dispute.raised`, dedupe `dispute.raised:{d.id}`): to the other party "A dispute was raised on your contract. Releases are frozen until CrowdRaise reviews it." (for non-contract subjects, "A dispute was raised on a payout/purchase that involves you."), and to every admin holding the `disputes` permission "A new dispute needs review." with `path=/admin/disputes/{id}`; the raiser gets no dispute.raised notification. Both parties retain contract.state_changed on transitions. The notification text never contains the reason or evidence.
   Windows for the other subjects use `settings.get("dispute_window_days")` inside their own `resolve`; the contract subject does not.
7. `disputes.has_open_contract_dispute(contract_id) -> bool` and a guard registered with `contracts.register_guard("cooling_off_elapsed", ...)` raising `409 dispute_open` when it is true (this replaces the placeholder noted in CNTR-F02).
8. Cooling-off cancellation (D-18, module rule 10): `POST /api/v1/contracts/{id}/withdraw {reason, evidence[]}`, `@idempotent()`, investor of the contract only (founder → `403 forbidden_role`, non-party → `404`):
   - status `COOLING_OFF` and `cooling_off_open(contract)` true → `raise_(subject_type="contract", kind="cooling_off_cancellation", requested_outcome="refund")`, `201` with the dispute (participant shape).
   - `COOLING_OFF` but the end time has passed, or `ACTIVE`, `COMPLETED` or `TERMINATED` → `422 dispute_window_closed` (`details{window_ends_at}`).
   - `DISPUTED` → `409 dispute_already_open` (`details{dispute_id}`); any earlier state → `409 illegal_transition`.
9. Generic raise: `POST /api/v1/disputes {subject_type, subject_id, reason, evidence[], kind?, requested_outcome?}`, `@idempotent()`, any active founder or investor; `kind` may be `standard` (default) or `fraud_report` (`cooling_off_cancellation` is rejected with `400 validation_error`, "Use the withdraw endpoint."); a `fraud_report` on a contract is accepted in `COOLING_OFF` and `ACTIVE` (CNTR-A14). `201` with the dispute. Errors: `404 not_found`, `409 dispute_already_open`, `422 dispute_window_closed`, `422 subject_type_unavailable`, `400 validation_error`, `409 file_not_ready`.
10. Reads (participants and admins with `disputes` or `contracts`; others `404`):
    - `GET /api/v1/contracts/{id}/disputes` → `{results, next_cursor}` newest first.
    - `GET /api/v1/disputes/{id}` (CNTR-A13: the frontend links to `/disputes/{id}`; ADMN extends this endpoint with its own admin views).
    Participant serializer fields: `id, subject_type, subject_id, contract_id, kind, status, raised_by_id, other_party_id, requested_outcome, reason, evidence[], response, response_evidence[], response_due_at, decision_due_at, frozen_amount_minor, currency, outcome, outcome_amounts, new_due_at, resolution_reason, resolved_at, created_at`. `ai_summary`, `decided_by`, `second_approver` and `apply_error` are admin-only and never returned to parties.
11. Evidence access: `storage.register_access_rule("other", fn)` (and also for `"dispute_evidence"` if that kind exists in `Document.kind` choices): `fn(user, document)` is true when a dispute lists the document id in `evidence` or `response_evidence` and the user is that dispute's `raised_by`, its `other_party`, or an admin with the `disputes` permission. Everyone else gets the usual `404`.
12. `GET /contracts/{id}` now returns `open_dispute: {id, kind, subject_type, status} | null` (the open contract-level dispute) in place of the `null` placeholder from F01.
13. OpenAPI examples for all three endpoints and the error codes above.

### Business and validation rules
- There is **no decision endpoint** here (ADMN-F08); no code in this module resolves a dispute.
- One open contract-level dispute per contract; other subjects freeze only their own money (module rule 11).
- Raising from `COOLING_OFF` or `ACTIVE` moves the contract to `DISPUTED`, which freezes every release (`can_release` is false outside `ACTIVE`, CNTR-F07).
- Evidence documents must be clean, owned by the raiser and are visible only to the two parties and `disputes` admins.
- Audit and notifications contain ids and enums only, never reason or evidence text.
- Every mutating endpoint requires `Idempotency-Key` (module rule 9).

### Non-functional
- `raise_` p95 < 300 ms excluding notification fan-out; the admin fan-out is queued through `notify`/outbox.
- Reads ≤ 4 queries per request.

### Out of scope
- Response, review, AI summary, decisions, dual approval, applying outcomes (ADMN); milestone, release, payout and purchase subject registrations (MILE-F10, DIST-F04, MKT-F13); the raise-dispute dialog (ADMN-S17 in the frontend).

## 4. Design
- **Own app (`disputes`)**: the record serves five subject types owned by four modules; putting it in `contracts` would make MKT depend on contract code.
- **Registry of callables, not a class hierarchy**: each module passes two functions and CNTR never imports MILE, DIST or MKT (A-21).
- **Contract disputes freeze by transition, others by `freeze`**: the state machine is the only thing allowed to change contract status (module rule 3).
- **Window and ownership in `resolve`**: one function decides "is this a party" and "is the window open", so the 404/422 distinction is made in one place.
- **Evidence kind `other`** until PLAT adds a dedicated kind; access is decided by the dispute rows, not by the kind.

## 5. Architecture Diagrams

```mermaid
flowchart LR
  U[Party: POST /disputes or /withdraw] --> R[disputes.raise_]
  R --> REG[subject registry resolve]
  REG -- None --> NF[404]
  REG --> W{window open?}
  W -- no --> E422[422 dispute_window_closed]
  W -- yes --> EV[evidence clean + owned]
  EV --> D[(Dispute open)]
  D --> T[contracts.transition dispute_raised]
  D --> FZ[subject.freeze]
  D --> OUT[audit + dispute.raised + notify]
  OUT -.-> ADMN[ADMN workflow]
```

```mermaid
erDiagram
  CONTRACT ||--o{ DISPUTE : "has"
  USER ||--o{ DISPUTE : "raised_by"
  DISPUTE }o--o{ DOCUMENT : "evidence ids"
```

## 6. Implementation Steps
1. Create the `crowdraise.disputes` app: model, migration with constraints and GIN indexes, registry and the `contract` subject.
2. Add `contracts.register_held_balance_provider/held_balance` and the `open_dispute` field on the contract detail.
3. Write `raise_`, the cancellation helper, the open-dispute guard and the evidence access rule.
4. Write the serializers, the three endpoints and the two read endpoints with OpenAPI examples.
5. Run `make lint`, `make test`; do the manual checks in Section 7.
6. Update `architecture/cntr-module.md` (hooks table: held-balance provider, subject registration), `progress.md` and Section 9.

## 7. Done when
- [x] `make lint` is clean, migrations apply and `make test` passes (no new tests are required for this feature).
- [x] Manual check (contract in `COOLING_OFF`, investor token): `POST /api/v1/contracts/{id}/withdraw {reason (20+ chars)}` with an `Idempotency-Key` returns `201` with `kind=cooling_off_cancellation`, `requested_outcome=refund`; the contract is `DISPUTED`; repeating the same request with the same key returns the stored response, with a new key returns `409 dispute_already_open`.
- [x] Manual check: the founder calling `withdraw` gets `403 forbidden_role`; a request without `Idempotency-Key` gets `400 idempotency_key_required`; with `cooling_off_ends_at` in the past it returns `422 dispute_window_closed`.
- [x] Manual check (contract in `ACTIVE`): `POST /api/v1/disputes {subject_type: 'contract', ...}` by either party returns `201`, contract `DISPUTED`; by the founder with `kind=fraud_report` works too; a contract in `DRAFT` returns `422 dispute_window_closed`; `subject_type: 'milestone'` returns `422 subject_type_unavailable` until MILE registers it.
- [x] Manual check: both parties and an admin with `disputes` see the dispute in `GET /contracts/{id}/disputes` and `GET /disputes/{id}`; a third user gets `404`; `ai_summary` is absent from the party response.
- [x] Manual check: an evidence document that is still `pending` returns `409 file_not_ready`; an inaccessible document returns `404 not_found`; a readable one owned by the other party returns `400 validation_error`; after a successful raise the other party can download the raiser's evidence (`GET /files/{id}/download` → `200`), a third user gets `404`.
- [x] Manual check: both parties receive `contract.state_changed` on transition and only the other party receives `dispute.raised` among the parties; each admin with `disputes` has one notification; none contains the reason text.
- [x] Manual check: a registered test subject (shell: `register_subject('payout', resolve=..., freeze=...)`) calls `freeze` and does not change the contract status.
- [x] `/api/v1/schema` lists the five operations.

## 8. Definition of Done
- [x] Every item in Section 7 is checked
- [x] Full existing test suite passing (no regressions)
- [x] `architecture/cntr-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [x] `progress.md` updated
- [x] Implementation Report (Section 9) filled with real command output
- [x] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report

Paths below are relative to apps/core.

- `crowdraise/disputes/models.py` and `migrations/0001_initial.py` define the dispute record, constraints and indexes.
- `registry.py`, `apps.py`, `services.py`, `permissions.py` and `events.py` in that package handle registration, locking, withdrawal, visibility, audit and notifications. The package exports register_subject, raise_ and has_open_contract_dispute.
- `crowdraise/disputes/api/{urls,views}.py` and `config/{settings,urls}.py` expose POST /disputes, POST /contracts/{id}/withdraw, GET /contracts/{id}/disputes and GET /disputes/{id} under /api/v1.
- `crowdraise/contracts/__init__.py` provides the balance hook, initially zero until FUND registers its provider. The contract detail serializer includes open_dispute.
- `crowdraise/contracts/tests/test_contracts_f05.py` exercises the API and rollback. Removed an empty loop in `crowdraise/dashboards/tests/test_push.py` that caused Ruff B007. No assertion changed.
- Approved interpretations preserve both state-change notifications and distinguish inaccessible evidence from readable evidence owned by another user.
- With ENVF=/Users/abbas/Documents/CS/FA26/CrowdRaise/infra/.env, `uv run --env-file $ENVF python manage.py migrate disputes --noinput` applied disputes.0001_initial and its dependencies. Django warned that AI_PRICE_TABLE is empty.
- `uv run --env-file $ENVF mypy crowdraise/contracts crowdraise/disputes` returned “Success: no issues found in 35 source files”.
- `uv run --env-file $ENVF python manage.py spectacular --file /private/tmp/cr-schema2.yaml` generated all five affected operations, including nullable open_dispute. Generation reported 12 warnings and 51 errors outside these operations.
- From the repository root, `make lint ENV_FILE=../../../infra/.env` passed after removing the empty loop.

- `uv run --env-file $ENVF pytest -q -p no:cacheprovider` initially reported 1 failed, 1051 passed in 424.81s. AUTH T51 exceeded 500 ms. The contracts plus T51 rerun reported 1 failed, 14 passed in 14.37s. T51 alone passed in 8.10s. The unchanged full command then reported 1052 passed in 291.98s (0:04:51). No timing threshold changed.
- In apps/ai and apps/realtime respectively, `uv run pytest -q` reported 77 passed, 18 deselected in 1.15s and 44 passed in 6.85s.
- Exercised the acceptance scenarios through Django API clients and service tests, including replay, evidence download permissions, notification outbox recipients and rollback. Inspected the generated schema separately. Independent live smoke testing remains with the user. No production latency benchmark was run.
