# NEGO-F01: Deal lifecycle and entry points

Module: NEGO (Assisted Chat Mode / Negotiation)   Order: 1 of 13   Size: M
Depends on: PITCH-F08, MATCH-F04, ADVS-F04   Unlocks: NEGO-F02

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/nego-module.md` (assumptions NEGO-A1 …, rules, planned design) and the Implementation Reports of PITCH-F01, PITCH-F08, MATCH-F04, ADVS-F04, AUTH-F04 and PLAT-F04 (base model, pagination), PLAT-F06 (audit), PLAT-F15 (rt.publish), PLAT-F16 (notify). Reuse what they built; do not duplicate it. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All NEGO tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Create the Deal: one per (startup, investor), opened by an investor from a published startup (the Fund / Make offer and Message founder buttons, spec M5 item 1, UIFR5.1). This feature builds the Deal model and its status machine, create / list / get / abandon, the participant helpers every later NEGO feature and other modules use, the founder notification, and the registrations that make MATCH and ADVS aware of deals. Messages, terms and everything else come in later features.

## 2. Context From Earlier Work
- PITCH-F01/F08: `Startup` (`owner`, `name`, `industry`, `stage`, `status`, `moderation_state`), `startups.visible_to(user)`. Only `published` startups can get a new deal.
- MATCH-F04: `matching.register_engagement_provider(fn)`; `fn(investor, startup_ids) -> dict[UUID, "contracted" | "abandoned" | "none"]`.
- ADVS-F04: `advisory.register_access_rule(fn)`; read its report for the exact signature. The rule NEGO adds: an investor who has a deal (any status) with the startup may use `investor_dd` sessions for it.
- AUTH-F04: `IsActiveUser`, `HasRole(...)`, `get_object_for_user`. PLAT-F04: `BaseModel`, `CursorPagination` (orders by `created_at` desc), `DomainError`. PLAT-F06 `audit.record`. PLAT-F07 `events.emit`. PLAT-F15 `rt.publish`. PLAT-F16 `notify`.
- If any of these is missing or named differently, adapt the call site and say so in your report; if something is missing entirely, stop and report.

## 3. Requirements
### Functional (spec M5 item 1, FR5.1.1, D-1, A-16)
1. **App and model.** Create Django app `crowdraise.deals` (`models.py`, `services.py`, `status.py`, `api/`, `events.py`, `apps.py`). Model `Deal(BaseModel)`:
   | Field | Type | Notes |
   |---|---|---|
   | `startup` | FK `startups.Startup`, PROTECT | |
   | `founder` | FK `User`, PROTECT | the startup owner when the deal was created |
   | `investor` | FK `User`, PROTECT | |
   | `status` | text choices `open, summary_pending, agreed, contracting, contracted, abandoned` | default `open`, indexed |
   | `version` | int, default 1 | bumped on every status change |
   | `abandoned_by` | text `founder|investor`, null | |
   | `abandoned_reason` | text, null | 10–500 chars |
   | `abandoned_at` | datetime, null | |
   | `contract_id` | UUID, null, no FK | set by CNTR through `mark_contracting` |
   | `last_message_seq`, `founder_last_read_seq`, `investor_last_read_seq`, `extracted_up_to_seq` | int, default 0 | used by F02, F03, F09 (create the columns now so later features add no migration for the Deal table) |
   Constraints: `UniqueConstraint(startup, investor)`; check `founder != investor`. Index `(investor, status)` and `(founder, status)`.
2. **Status machine** `crowdraise/deals/status.py`: allowed transitions `open→summary_pending|abandoned`; `summary_pending→open|agreed|abandoned`; `agreed→contracting|open|abandoned`; `contracting→contracted|open|abandoned`; `contracted→` none; `abandoned→` none. `transition(deal, to, *, actor_party=None, reason=None)` locks the row (`select_for_update`), checks the table (else `409 illegal_transition` with `details {from, to}`), bumps `version`, saves, and after commit publishes `rt.publish(f"room:{deal.id}", "deal.updated", {"status", "version"})`. Every status change in the module goes through this function.
3. **`POST /api/v1/deals`** `{startup_id}` — `IsActiveUser` + `HasRole("investor")`.
   - Startup must be in `startups.visible_to(user)`; otherwise `404 not_found`.
   - If a deal for (startup, investor) exists (any status) → `200` with that deal, nothing else happens (no notification, no audit).
   - Else the startup must have `status == published`, otherwise `409 startup_not_open` (funded and closed startups take no new deals).
   - Else create the deal (`201`). Use the unique constraint for races: on `IntegrityError` fetch the existing deal and return `200`.
   - In the same transaction: `audit.record(actor=investor, action="deal.created", target_type="deal", target_id=deal.id, data={"startup_id": ...})`; `events.emit("deal.created", {"deal_id", "startup_id", "founder_id", "investor_id"}, dedupe_key=f"deal.created:{deal.id}")`; after commit `notify(founder.id, "deal.created", {"deal_id", "startup_id", "startup_name"}, dedupe_key=f"deal.created:{deal.id}")`.
4. **`GET /api/v1/deals?role=&status=&cursor=&limit=`** — `HasRole("founder", "investor")`. Returns only deals where the caller is a participant. `role` ∈ founder|investor filters by the caller's side (a role mismatch simply returns an empty list); `status` is a comma list of statuses; unknown values → `400 validation_error`. PLAT cursor pagination `{results, next_cursor}`.
   Item shape (exact):
   ```json
   {"id":"…","status":"open","version":1,"my_party":"investor",
    "startup":{"id":"…","name":"…","industry":"…","stage":"…"},
    "counterpart":{"id":"…","full_name":"…","party":"founder"},
    "last_message":null,"unread_count":0,"contract_id":null,"created_at":"…","updated_at":"…"}
   ```
   `last_message` and `unread_count` are `null` and `0` for now; NEGO-F02 fills them. Use `select_related` so the list is a constant number of queries.
5. **`GET /api/v1/deals/{id}`** — participant only, else `404 not_found`. Same shape as a list item plus `founder` and `investor` objects `{id, full_name}`, `abandoned_by`, `abandoned_reason`, `abandoned_at`, `last_message_seq`, `my_last_read_seq`.
6. **`POST /api/v1/deals/{id}/abandon`** `{reason}` — participant only. `reason` 10–500 chars after trimming (`400 validation_error` on `reason`). Allowed while status ≠ `contracted` and ≠ `abandoned`; otherwise `409 illegal_transition`. Run every callback registered with `deals.register_abandon_guard(fn)` first: `fn(deal) -> str | None`; a non-None return aborts with `409 deal_has_active_contract` and `details {message: <returned text>}` (CNTR registers a guard later; none exists now). Then `transition(..., "abandoned")`, set `abandoned_by/reason/at`, `audit.record("deal.abandoned", data={"deal_id", "party"})` (never the reason text), `events.emit("deal.abandoned", {"deal_id", "startup_id", "abandoned_by"})`. Abandoned deals are read-only for everything else in the module.
7. **Python interface** (`crowdraise/deals/__init__.py` exports): `deals.for_participant(user, deal_id) -> Deal` (raises `DomainError("not_found", …, 404)` for non-participants and unknown ids), `deals.party_of(user, deal) -> "founder" | "investor" | None`, `deals.other_party(party)`, `deals.mark_contracting(deal, *, contract_id)` (agreed → contracting, stores `contract_id`), `deals.mark_contracted(deal)` (contracting → contracted), `deals.reopen_for_changes(deal, *, actor, reason)` (agreed|contracting → open; clears `contract_id`; the summary supersede part is added by NEGO-F12 through a hook list `deals.on_reopen` that F12 appends to), `deals.register_abandon_guard(fn)`, `deals.confirmed_summary(deal)` (stub returning `None` until F12).
8. **Registrations in `DealsConfig.ready()`**:
   - `matching.register_engagement_provider(engagement_states)`: one query on `Deal` for `(investor, startup_id__in=ids)`; `contracted` → `"contracted"`, `abandoned` → `"abandoned"`, everything else and no deal → `"none"`.
   - `advisory.register_access_rule(...)` as described in Section 2.
9. OpenAPI (drf-spectacular): serializers, one example per success shape and per error code listed here.

### Business and validation rules
- Only an `active` investor opens a deal (module rule 1). The founder, engineers and admins get `403 forbidden_role` on create.
- Participants are exactly the deal's founder and investor; anyone else gets `404 not_found` (module rule 2), also for abandon.
- `founder` is copied from `startup.owner` at creation and never changes.
- Financial eligibility (accreditation, KYC) is **not** required to open a deal or talk; it is enforced at sign and fund (spec §1.4).
- No personal data in audit entries or logs: ids only. Log `deals.created` INFO `{deal_id}` only.

### Non-functional
- `POST /deals` p95 < 150 ms; list ≤ 4 queries for a page of 20.

### Out of scope
- Messages (F02), real-time (F03), terms and everything after. Web screens (NEGO-F14).

## 4. Design
- **Single status function** keeps the machine in one place; CNTR and LEGAL call named helpers instead of writing `deal.status` (NEGO-A9). Rejected: letting each module update the column.
- **Existing deal returns 200** (A-16, FE NEGO-S06) instead of a conflict error so the pitch-page buttons stay simple.
- **Registrations at `ready()`** keep MATCH and ADVS independent of NEGO imports (the same registry style MATCH-F04 defined).
- The Deal table gets all counters now so F02/F03/F09 avoid altering a hot table later.

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant I as Investor
  participant V as POST /deals
  participant DB as Deal
  participant N as notify
  participant F as Founder
  I->>V: {startup_id}
  V->>V: visible? published?
  alt deal exists
    V-->>I: 200 existing deal
  else new
    V->>DB: insert (unique startup,investor)
    V->>N: deal.created after commit
    N-->>F: in-app + push
    V-->>I: 201 deal
  end
```

```mermaid
stateDiagram-v2
  [*] --> open
  open --> summary_pending: F12 finalise
  summary_pending --> open: changes / term edit
  summary_pending --> agreed: both confirm
  agreed --> contracting: CNTR
  contracting --> contracted: CNTR active
  agreed --> open: reopen
  contracting --> open: reopen
  open --> abandoned
  summary_pending --> abandoned
  agreed --> abandoned
  contracting --> abandoned
```

## 6. Implementation Steps
1. Create the app, model, migration, `status.py` and the `deals` package exports.
2. Write services (`create_or_get`, `list_for_user`, `abandon`, helpers) and the transition function.
3. Write serializers, views, URLs (`/deals`, `/deals/{id}`, `/deals/{id}/abandon`), OpenAPI examples.
4. Write the MATCH provider and ADVS access rule and register them in `ready()`.
5. Run `make lint`, `make test`, the manual checks, and update `architecture/nego-module.md`, `progress.md` and Section 9.

## 7. Done when
- [ ] Migration applies on an empty database and on top of the seeded demo data; `make lint` clean; `make test` passes (no new tests required).
- [ ] Manual check (curl, demo investor token): `POST /api/v1/deals {startup_id}` on a published startup → 201; repeat → 200 with the same id; the founder's `GET /api/v1/notifications` shows `deal.created`.
- [ ] Manual check: a draft or moderation-hidden startup → 404; a funded or closed startup (no existing deal) → 409 `startup_not_open`; the founder token → 403 `forbidden_role`.
- [ ] Manual check: `GET /deals`, `GET /deals?status=open`, `GET /deals?status=nope` (400), `GET /deals/{id}` as a third user (404), and a limit-2 pagination walk.
- [ ] Manual check: abandon with a 5-char reason → 400 on `reason`; with a valid reason → 200 and status `abandoned`; abandon again → 409 `illegal_transition`; `POST /deals` for the same startup now returns the abandoned deal with 200.
- [ ] In `manage.py shell`: `matching.engagement_state(investor, [startup_id])` returns `abandoned` for the abandoned deal and `none` otherwise; the ADVS access rule returns true for the investor with a deal.
- [ ] `deals.transition` refuses `contracted → open` with `illegal_transition`; a registered abandon guard returning text blocks abandon from `contracting`.
- [ ] `/api/v1/schema` lists the three endpoints with examples.

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/nego-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] `progress.md` updated
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report (left blank; the Implementer fills this in)
- Files created/modified (with one-line purpose each)
- Public interface as actually built (signatures/routes), including any deviations from Section 4 and why
- Commands run and real results (`make lint`, `make test` summary line, manual checks)
- Notes for the next engineer: how to call and extend this feature, pitfalls
- Known limitations and follow-ups
