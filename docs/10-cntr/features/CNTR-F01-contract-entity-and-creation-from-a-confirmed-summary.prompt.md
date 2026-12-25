# CNTR-F01: Contract entity and creation from a confirmed summary

Module: CNTR (Contract Core & State Machine)   Order: 1 of 8   Size: M
Depends on: NEGO-F12   Unlocks: CNTR-F02, LEGAL-F03

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/cntr-module.md` (including "Rules from spec v1.5", "Module assumptions" and "Assumptions about other modules") and the Implementation Reports of PLAT-F04, PLAT-F06, PLAT-F07, PLAT-F15, AUTH-F04, AUTH-F10 and NEGO-F12. Reuse `BaseModel`, `CursorPagination`, `DomainError`, `audit.record`, `events.subscribe/emit`, `rt.register_authorizer`, `IsActiveUser`, `HasRole`, `HasAdminPermission` and `@idempotent()`. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All CNTR tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Create the Contract record that every later module (LEGAL, FUND, MILE, DIST, DASH, ADMN) hangs off. A Contract is created in `DRAFT` from a confirmed Deal Summary, carries an immutable copy of the agreed terms (including both platform fee rates, spec §8 M8 item 11), and is readable by exactly its two parties (and admins who need it). Nothing here moves the contract through its lifecycle; the transition engine is CNTR-F02 (spec §7 Contract, FR6.1.4 record, module rule 5).

## 2. Context From Earlier Work
- PLAT-F04: `BaseModel` (UUID id, timestamps), `CursorPagination` (`{results, next_cursor}`), money convention (`*_minor` + `currency`).
- PLAT-F05: `@idempotent()` in `crowdraise/platform/idempotency.py`. PLAT-F06: `audit.record(*, actor, action, target_type, target_id, data, before, after, reason)`. PLAT-F07: `events.emit(type, payload, dedupe_key)` inside a transaction and `@events.subscribe(type)`.
- PLAT-F15: `rt.register_authorizer(prefix, fn(user_id, channel) -> bool)` (the `contract` prefix is allowed and has no built-in authorizer). PLAT-F20: `settings.get(key)` (`platform_fee_investor_pct`, `platform_fee_founder_pct`).
- AUTH-F04: `IsActiveUser`, `HasRole(*roles)`, `get_object_for_user`; AUTH-F10: `HasAdminPermission(name)` and a way to ask whether an admin holds a permission (read its Implementation Report for the helper name).
- NEGO (parallel, names from `09-nego/module.md`): app `crowdraise.deals` with `Deal` (`startup`, `founder`, `investor`, `status` in `open, summary_pending, agreed, contracting, contracted, abandoned`), `deals.confirmed_summary(deal)` returning the confirmed `DealSummary` (`version`, `terms` dict keyed by the §8.5.4 term keys, optional `fees`), event `deal.agreed {deal_id, summary_version}`, and a way to move the deal to `contracting` (expected `deals.set_status(deal, "contracting", actor=...)`).
- PITCH-F01: `crowdraise.startups.Startup` (`name`).
- The Contract/Dispute assumptions CNTR-A1 … in the architecture file.
- If any of these is missing or named differently, stop and report (for names owned by NEGO, AUTH or ONBD that were planned in parallel, adapt the call site, record the difference in your report and do not change the other module).

## 3. Requirements

### Functional (spec §7 Contract, FR6.1.4 record, module rule 5)
1. New Django apps `crowdraise.contracts` (this feature) and, later, `crowdraise.disputes` (CNTR-F05). Add `contracts` to `INSTALLED_APPS`; layout `models.py`, `services.py`, `selectors.py`, `events.py`, `permissions.py`, `api/{serializers,views,urls}.py`. Include `api/urls.py` from the root URLconf under `/api/v1/`.
2. `constants.py`: `STATES = (DRAFT, PENDING_SIGNATURES, AWAITING_FUNDING, PARTIALLY_FUNDED, COOLING_OFF, ACTIVE, DISPUTED, COMPLETED, TERMINATED)` (A-08), `TERMINAL = (COMPLETED, TERMINATED)`, `FUNDING_MODES = (lump_sum, phased)`, `HOLD_SOURCES = (ai_review, admin, suspension, payout_challenge)`, `DEFAULT_COOLING_OFF_DAYS = 14` (A-12), `INSTRUMENT_LABELS = {equity: "Equity", safe: "SAFE", convertible_note: "Convertible note", revenue_share: "Revenue share"}`.
3. Models (`BaseModel`; do **not** use `VersionedModel`: optimistic concurrency is `status_version`, CNTR-A2):
   - `Contract`:

     | field | type | notes |
     |---|---|---|
     | `deal` | FK `deals.Deal` PROTECT | |
     | `summary_version` | PositiveInteger | version of the confirmed summary copied |
     | `version` | PositiveInteger default 1 | the **draft version**; LEGAL increments it |
     | `title` | Char(200) | see rule 8 |
     | `clauses` | JSONField default list | LEGAL fills |
     | `terms_snapshot` | JSONField | immutable (rule 6) |
     | `currency` | Char(3) | upper-case; `USD` only (A-15) |
     | `funding_mode` | Char(10) | `lump_sum` or `phased` |
     | `status` | Char(24) default `DRAFT` | one of `STATES`; changed only by CNTR-F02 |
     | `status_version` | PositiveInteger default 1 | bumped by every transition and hold change |
     | `cooling_off_days` | PositiveSmallInteger default 14 | 0–60 |
     | `cooling_off_started_at`, `cooling_off_ends_at` | DateTime null | set by CNTR-F04 |
     | `term_end_date` | Date null | null = perpetual |
     | `esign_envelope_id` | Char(100) blank | LEGAL |
     | `review_report` | JSONField default dict | LEGAL |
     | `founder`, `investor` | FK `accounts.User` PROTECT | related names `contracts_as_founder`, `contracts_as_investor` |
     | `startup` | FK `startups.Startup` PROTECT | |
     | `template_key` | Char(100) blank, `template_version` PositiveInteger null | LEGAL |
     | `on_hold` | Bool default false, `hold_reason` Text blank, `hold_source` Char(20) blank | written only by CNTR-F09 |

     Constraints and indexes: partial unique `(deal)` where `status NOT IN ('COMPLETED','TERMINATED')` named `uniq_open_contract_per_deal`; CHECK `status` in `STATES`; CHECK `cooling_off_days BETWEEN 0 AND 60`; CHECK `currency = upper(currency)`; indexes `(founder, status)`, `(investor, status)`, partial `(cooling_off_ends_at)` where `status = 'COOLING_OFF'`.
   - `ContractTransition`: `contract` FK CASCADE, `from_status` Char(24) null, `to_status` Char(24), `event` Char(40), `actor_kind` (`user`, `system`, `admin`, `webhook`), `actor_id` UUID null, `reason` Char(2000) blank, `status_version` PositiveInteger, `created_at`. Unique `(contract, status_version)`. This feature writes the first row (`from_status=null`, `to_status=DRAFT`, `event="created"`, `status_version=1`); CNTR-F02 and CNTR-F09 write the rest.
4. **Immutability trigger.** A migration adds a Postgres trigger on `contracts_contract` that raises `contract_terms_immutable` on any UPDATE that changes `deal_id`, `summary_version`, `terms_snapshot`, `currency`, `funding_mode`, `founder_id`, `investor_id` or `startup_id` (same style as the PLAT audit trigger). Changing agreed terms means a new summary and a new contract (module rule 5).
5. `services.create_from_deal(deal, *, actor) -> Contract` (one transaction):
   - Lock the deal row. Deal status must be `agreed` (else `409 deal_not_agreed`). `deals.confirmed_summary(deal)` must exist (else `409 deal_not_agreed`).
   - A non-terminal contract for the deal already exists → `409 contract_exists` with `details{contract_id}`.
   - Required terms present in the summary: `instrument` in `INSTRUMENT_LABELS`, `investment_amount` (int > 0), `currency` (`USD`, else `422 unsupported_currency`), `funding_mode` in `FUNDING_MODES`; otherwise `422 summary_invalid` with `details.fields`. These were already validated by NEGO-F12; this is a defensive re-check.
   - `cooling_off_days`: `terms.cooling_off_days` if present (int 0–60, else `422 summary_invalid`), otherwise 14 (A-12). `term_end_date`: `terms.term_end_date` (ISO date) if present, else null (CNTR-A15).
   - `terms_snapshot` = a deep copy of `summary.terms` (flat, keys exactly as NEGO's term keys, minor-unit money) plus `fees = {"investor_pct": "1.00", "founder_pct": "1.00"}` taken from `summary.fees` when the summary has them, otherwise from `settings.get("platform_fee_investor_pct" / "platform_fee_founder_pct")` at this moment, as strings with two decimals (CNTR-A4). FUND and MILE read the fees only from here.
   - Create the contract (`status=DRAFT`, `status_version=1`), the first `ContractTransition`, `audit.record(actor, "contract.created", "contract", id, data={deal_id, summary_version})` (ids only, no names), `events.emit("contract.created", {contract_id, deal_id, founder_id, investor_id, startup_id}, dedupe_key=f"contract.created:{contract_id}")`, and move the deal to `contracting` through NEGO's deal-status service in the same transaction.
6. `@events.subscribe("deal.agreed")` handler `on_deal_agreed(payload)` in `events.py`: load the deal and call `create_from_deal(deal, actor=system)`. Idempotent: `contract_exists` is swallowed (log at info); any other `DomainError` is logged at error with the deal id and re-raised so the outbox retries.
7. Selectors: `contracts.for_participant(user, contract_id, *, allow_admin=True) -> Contract`: the user must be the contract's `founder` or `investor`, or (when `allow_admin`) an admin who holds the `contracts` or `disputes` permission; anything else, and unknown ids, raise `404 not_found`. `contracts.party_of(user, contract) -> "founder" | "investor" | None` and `contracts.counterpart(user, contract) -> User`.
8. `title`: `f"{startup.name}: {INSTRUMENT_LABELS[instrument]} agreement"` (LEGAL may overwrite). No investor or founder names in titles or audit data.
9. API (all under `/api/v1/contracts`, `IsActiveUser`):
   - `GET /contracts?status=&cursor=&limit=`: founders and investors see their own contracts; admins with the `contracts` permission see all (optional `founder_id`, `investor_id`); engineers `403 forbidden_role`. `status` accepts repeated params and a comma list (`status=ACTIVE,DISPUTED`); an unknown status → `400 validation_error`. Order `-created_at, -id`, PLAT cursor pagination. Item (`ContractSummary`): `id, deal_id, title, status, status_version, on_hold, hold_source, funding_mode, currency, amount_minor` (`terms_snapshot.investment_amount`), `startup {id, name}`, `counterpart {id, full_name, role}` (null for admins), `countdowns {cooling_off_ends_at}`, `created_at, updated_at`.
   - `GET /contracts/{id}`: all of the above plus `founder {id, full_name}`, `investor {id, full_name}`, `summary_version, version, terms_snapshot, template_key, template_version, term_end_date, cooling_off_days, cooling_off_started_at, esign_envelope_id`. Participants never receive `hold_reason`, `review_report` or `clauses` here (LEGAL exposes its own documents); the admin serializer adds `hold_reason` and `review_report`. Later features add `pending_termination` (CNTR-F06) and `open_dispute` (CNTR-F05); render them as `null` now so the shape is stable. `404 not_found` for non-participants.
   - `POST /contracts {deal_id}`: admin with the `contracts` permission only (2FA gate applies), `@idempotent()`; calls `create_from_deal` (recovery path when the event handler failed); `201` with the detail shape, `409 contract_exists`, `409 deal_not_agreed`, `404 not_found` for an unknown deal. Audit with the admin as actor and a mandatory `reason` (10–2,000 chars) in the body.
10. RT authorizer: `rt.register_authorizer("contract", fn)` where `fn(user_id, channel)` allows `contract:{id}` for the contract's two parties and for admins with `contracts` or `disputes`; malformed ids and unknown contracts → `False`. Registered in `AppConfig.ready()`.
11. OpenAPI: serializers with examples for list, detail, create and the error codes `contract_exists`, `deal_not_agreed`, `summary_invalid`, `unsupported_currency`, `not_found`, `forbidden_role`.

### Business and validation rules
- One non-terminal contract per deal (module rule 5); terminal ones stay as history.
- `terms_snapshot` never changes after creation (rule 5; DB trigger).
- Object-level failures are `404 not_found`, never 403 (instructions §5.2).
- US market and USD only (D-4, A-15). Fee rates live in the snapshot so later rate changes do not affect this contract (spec M8 item 11).
- `status` and `status_version` are not writable through any serializer.

### Non-functional
- `GET /contracts/{id}` ≤ 6 queries; list ≤ 5 queries independent of page size (use `select_related`).
- Creation is atomic: either the contract, first history row, audit row, outbox event and deal status move all happen, or none.

### Out of scope
- Clauses, PDFs, signing (LEGAL), transitions (F02), cooling-off (F04), disputes (F05), termination (F06), holds (F09), the contracts web pages (CNTR-F08, frontend).

## 4. Design
- **`terms_snapshot` is flat and carries `fees`**, because the frontend spec renders `terms_snapshot.investment_amount` and `terms_snapshot.fees` directly. Rejected: nesting under `terms`/`fees` (would break the FE contract).
- **FK to `Deal` with a partial unique index** instead of a 1:1: LEGAL's request-changes cancels a `DRAFT` and the same deal later produces a new contract.
- **Trigger for immutability** rather than convention: the rule is a legal one (the signed document must match the agreed terms) and the cost is one migration.
- **Event handler plus admin endpoint**: the event is the normal path; the endpoint exists only for recovery and is admin-only so nobody can create contracts for deals they are not part of.

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant N as NEGO
  participant O as Outbox
  participant H as on_deal_agreed
  participant S as create_from_deal
  participant DB as Postgres
  N->>O: deal.agreed
  O->>H: dispatch
  H->>S: deal, system actor
  S->>DB: lock deal, check agreed
  S->>DB: insert Contract DRAFT + history row
  S->>DB: audit + contract.created + deal to contracting
  S-->>H: Contract
```

## 6. Implementation Steps
1. Create the `crowdraise.contracts` app, constants, models and migrations, including the immutability trigger migration.
2. Write `services.create_from_deal`, the selectors and the `deal.agreed` handler.
3. Write the serializers, views, URLs, the `contract` RT authorizer and OpenAPI examples.
4. Wire the app into settings and the root URLconf; register the authorizer in `AppConfig.ready()`.
5. Run `make lint`, `make test`; do the manual checks in Section 7.
6. Update `architecture/cntr-module.md`, `progress.md` and Section 9.

## 7. Done when
- [ ] `make lint` is clean, migrations apply on an empty database and `make test` passes (no new tests are required for this feature).
- [ ] Manual check: with a seeded deal in status `agreed` (demo data or a shell fixture), emit `deal.agreed`, run `events.drain()`: one `Contract` in `DRAFT` with `status_version=1`, one `ContractTransition` (`event=created`), the deal in `contracting`, and `terms_snapshot.fees` present.
- [ ] Manual check: emitting `deal.agreed` a second time creates no second contract and logs no error.
- [ ] Manual check (shell): `UPDATE contracts_contract SET terms_snapshot = '{}'` fails with `contract_terms_immutable`; updating `title` works.
- [ ] Manual check (demo founder and investor tokens): `GET /api/v1/contracts` returns the contract for both; the demo engineer gets `403 forbidden_role`; a third user gets `404` on `GET /contracts/{id}`; the detail has no `hold_reason`.
- [ ] Manual check: `POST /api/v1/contracts {deal_id}` as the demo founder returns `403`; as an admin with the `contracts` permission and a `reason` it returns `409 contract_exists` for the same deal.
- [ ] `/api/v1/schema` lists the three operations with examples.

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/cntr-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] `progress.md` updated
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report (left blank; the Implementer fills this in)
- Files created/modified (with one-line purpose each)
- Public interface as actually built (signatures/routes), including any deviations from Section 4 and why
- Commands run and real results (`make lint`, `make test` summary line, manual checks)
- Notes for the next engineer: how to call and extend this feature, pitfalls
- Known limitations and follow-ups
