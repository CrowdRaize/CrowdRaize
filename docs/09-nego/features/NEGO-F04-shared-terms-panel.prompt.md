# NEGO-F04: Shared terms panel

Module: NEGO (Assisted Chat Mode / Negotiation)   Order: 4 of 13   Size: M
Depends on: NEGO-F02   Unlocks: NEGO-F05, NEGO-F06, NEGO-F07

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/nego-module.md` (assumptions NEGO-A1 …, rules, planned design) and the Implementation Reports of NEGO-F01, NEGO-F02, PLAT-F20 (settings), PLAT-F15 (rt.publish). Reuse what they built; do not duplicate it. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All NEGO tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Build the shared terms panel (UIFR7.2): one `Term` per key per deal, typed validation for every §8.5.4 key, propose / change / remove by either party, versioning, the three states, WebSocket updates, and the `template_only` term filter. Agreement (F05), positions (F06), checks (F07), extraction (F09) and the term sheet (F11) all build on this model.

## 2. Context From Earlier Work
- NEGO-F01: `Deal`, status machine, `deals.for_participant`, `deals.party_of`. NEGO-F02: `rt.publish` use on the room channel, error style.
- PLAT-F20: `settings.get("LEGAL_DRAFTING_MODE")` (`template_only` default). PLAT-F06 `audit.record`.
- LEGAL-F02 does not exist yet. `legal.template_terms(instrument) -> set[str]` is used when `crowdraise.legal` exposes it; otherwise the table `DEFAULT_TEMPLATE_TERMS` below (NEGO-A4).
- If any of these is missing or named differently, adapt the call site and say so in your report; if something is missing entirely, stop and report.

## 3. Requirements
### Functional (UIFR7.2, spec §8.5.4, module rules 5, 6, 16)
1. **Model `Term(BaseModel)`**: `deal` FK, `key` text (one of the 21 keys), `value` jsonb, `state` ∈ pending|under_discussion|confirmed (default `pending`), `proposed_by` ∈ founder|investor|orchestrator, `version` int default 1, `founder_agreed_version` int null, `investor_agreed_version` int null, `discussion_count` int default 0, `discussion_started_at` datetime null, `last_changed_at`. Unique `(deal, key)`. State `confirmed` is derived: `founder_agreed_version == investor_agreed_version == version` (F05 sets it); never set it by hand elsewhere.
2. **Spec table** `crowdraise/deals/terms.py::TERM_SPECS`: key → `{label, kind, validator, numeric: bool}`. Canonical key order = the list below; the term sheet uses the same labels.
   | Key | Label | Value (JSON) and validation |
   |---|---|---|
   | `instrument` | Instrument | one of `equity`, `safe`, `convertible_note`, `revenue_share` |
   | `investment_amount` | Investment amount | integer minor units, 1 ≤ v ≤ 1,000,000,000,000 |
   | `currency` | Currency | string `"USD"` only (A-05; the allowed set is the constant `SUPPORTED_CURRENCIES = ("USD",)`) |
   | `pre_money_valuation` | Pre-money valuation | integer minor units > 0 |
   | `equity_pct` | Equity offered | decimal 0 < v ≤ 100, at most 2 decimals; stored as a string with 2 dp (`"12.50"`) |
   | `valuation_cap` | Valuation cap | integer minor units > 0 |
   | `discount_pct` | Discount | decimal 0 < v < 100, 2 dp string |
   | `profit_share_pct` | Profit share | decimal 0 < v ≤ 100, 2 dp string |
   | `funding_mode` | Funding mode | `lump_sum` or `phased` |
   | `funding_phases` | Funding phases | array of 1–24 `{seq, amount, due_date}`; `seq` 1…n contiguous in order; `amount` integer minor units > 0; `due_date` `YYYY-MM-DD`, non-decreasing |
   | `milestones` | Milestones | array of 1–24 `{seq, title (1–120), description (0–500), release_amount (int minor > 0), due_date}`; `seq` contiguous; dates non-decreasing |
   | `distribution_frequency` | Distribution frequency | `monthly`, `quarterly`, `annually` |
   | `distribution_ratio_pct` | Distribution ratio | decimal 0 < v ≤ 100, 2 dp string |
   | `board_seat`, `information_rights`, `pro_rata_rights` | Board seat / Information rights / Pro rata rights | boolean |
   | `liquidation_preference` | Liquidation preference | decimal multiple 0 ≤ v ≤ 10, 2 dp string (`"1.00"`) |
   | `vesting` | Vesting | free text 1–500 chars |
   | `cooling_off_days` | Cooling-off period (days) | integer 0–90 |
   | `governing_law` | Governing law | two-letter US state or DC code from a constant list `US_STATE_CODES` |
   | `other_terms` | Other terms | array of 1–20 strings, each 1–500 chars |
   Numbers may arrive as JSON numbers or numeric strings; normalise with `Decimal` (never float) and reject NaN, infinity, wrong decimals and out-of-range with `422 term_invalid` and `details {fields: {value: [message]}}`. `validate_value(key, value) -> normalised value` is a pure function exported as `deals.terms.validate_value` (F09 and F12 reuse it). Unknown key → `400 validation_error` on `key`.
3. **`GET /api/v1/deals/{id}/terms`** — participant only. Returns `{"terms": [{key, label, value, state, version, proposed_by, founder_agreed, investor_agreed, discussion_count, updated_at}], "deal_status": ..., "locked": bool}`. `founder_agreed` / `investor_agreed` are booleans (`agreed_version == version`). Canonical key order. The other party's *positions* never appear here.
4. **`POST /api/v1/deals/{id}/terms`** `{key, value, base_version?}` — participant, deal status `open` or `summary_pending` (else `409 deal_locked`).
   - Key not yet present → create: `version 1`, state `pending`, `proposed_by` = the caller's party. Neither party is auto-agreed (NEGO-A16).
   - Key present → `base_version` is required (`400 validation_error` if missing) and must equal the current version (else `409 version_conflict` with `details {current_version}`). Same normalised value → `200` unchanged, no version bump. Different value → `version += 1`, state `under_discussion`, both agreed versions set to null, `proposed_by` = caller's party, `discussion_started_at` set if null, `last_changed_at` now (module rule 6). Response `201` for create, `200` otherwise, body = the term.
   - In `template_only` mode a key outside the allowed set → `422 term_not_in_template` (`details {key, allowed_term_keys}`).
5. **`DELETE /api/v1/deals/{id}/terms/{key}?base_version=`** — removes a term (so parties can drop a term the final review flagged). Same locking and version rules; `204`. Not-found key → `404 not_found`.
6. **`GET /api/v1/deals/{id}/terms/allowed?instrument=`** (OQ-FE-90 default) → `{"mode": "template_only"|"open", "instrument": <string|null>, "allowed_term_keys": [...], "source": "legal"|"default"|"all"}`. `instrument` defaults to the deal's current `instrument` term value. Mode `open` (any `LEGAL_DRAFTING_MODE` other than `template_only`) → all 21 keys. Mode `template_only` → `legal.template_terms(instrument)` if available, else `DEFAULT_TEMPLATE_TERMS`.
   `DEFAULT_TEMPLATE_TERMS`: common = `instrument, investment_amount, currency, funding_mode, funding_phases, milestones, cooling_off_days, governing_law`; `equity` adds `pre_money_valuation, equity_pct, board_seat, information_rights, pro_rata_rights, liquidation_preference, vesting`; `safe` adds `valuation_cap, discount_pct, pro_rata_rights`; `convertible_note` adds `valuation_cap, discount_pct, information_rights`; `revenue_share` adds `profit_share_pct, distribution_frequency, distribution_ratio_pct, information_rights`. `other_terms` is never in `template_only` (no placeholder). With no instrument term yet, only the common set is allowed.
7. **Broadcast and hooks**: after commit `rt.publish(room:{id}, "term.updated", {"term": <term shape>})` (and `"term.removed", {"key"}` on delete). Provide `terms.register_change_hook(fn)`; hooks run **inside the transaction** as `fn(deal, term, kind, previous)` with `kind` ∈ `created|value_changed|removed|confirmed|agreed`. Later features register hooks (F10 episode reset, F11 term-sheet push, F12 summary supersede). No hook is registered by this feature.
8. **Audit** (ids and keys only, never values): `deal.term_proposed {deal_id, key, version}`, `deal.term_changed {deal_id, key, version}`, `deal.term_removed {deal_id, key}`.

### Business and validation rules
- Only the 21 keys exist; money terms are integer minor units in the deal currency; percentages are decimal strings (module rule 5).
- Any value change bumps `version`, sets `under_discussion` and clears both agreements; a term is `confirmed` only through F05.
- Editing is allowed only in `open` and `summary_pending`; in `agreed`, `contracting`, `contracted`, `abandoned` terms are read-only (`409 deal_locked`, NEGO-A8). The F12 hook decides what a change during `summary_pending` does.
- Orchestrator-created terms (F09) use the same service with `proposed_by="orchestrator"` and bypass the participant check only.

### Non-functional
- List ≤ 3 queries; write p95 < 100 ms.

### Out of scope
- Agreement (F05), positions (F06), extraction (F09), term sheet (F11), summary validation (F12/F13).

## 4. Design
- **Normalised JSON values** (decimals as strings, money as integers) keep Postgres jsonb exact and the OpenAPI honest. Rejected: floats and per-key columns (21 columns, two instruments per row).
- **Change hooks inside the transaction** let F12 supersede a summary atomically with the term change, and let F10/F11 stay out of F04's code. Rejected: Django signals (implicit, instruction §4 forbids business logic in signals).
- **Explicit agree** (no auto-agree for the proposer) keeps "two parties agree on the same version" literally true (NEGO-A16).
- **`DELETE` is added** because the spec says parties "remove it or keep negotiating" when a term has no template placeholder.

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant P as Party
  participant V as POST /deals/id/terms
  participant T as Term
  participant H as change hooks
  participant R as rt.publish
  P->>V: {key, value, base_version}
  V->>V: validate_value, template filter, lock check
  V->>T: create or version+1 (under_discussion)
  V->>H: kind=created|value_changed
  V->>R: term.updated after commit
  V-->>P: term
```

## 6. Implementation Steps
1. `terms.py`: `TERM_SPECS`, validators, `validate_value`, `DEFAULT_TEMPLATE_TERMS`, `allowed_keys(deal, instrument)`.
2. `Term` model and migration; services `propose_or_change`, `remove`, `list_terms`, hook registry.
3. Serializers, views (`terms`, `terms/{key}`, `terms/allowed`), URLs, OpenAPI examples including `term_invalid`, `term_not_in_template`, `version_conflict`, `deal_locked`.
4. Run `make lint`, `make test`, manual checks; update architecture, progress and Section 9.

## 7. Done when
- [ ] Migration applies; `make lint` clean; `make test` passes (no new tests required).
- [ ] Manual check: as investor `POST /deals/{id}/terms {"key":"equity_pct","value":"12.5"}` → 201 with `value":"12.50"`, state `pending`, version 1; the founder's `GET /terms` shows it with both agreed flags false.
- [ ] Manual check: the founder posts a new value without `base_version` → 400; with a stale `base_version` → 409 `version_conflict`; with the right one → 200, version 2, state `under_discussion`; the same value again → 200 and version unchanged.
- [ ] Manual check: invalid values return `422 term_invalid` with `details.fields.value`: `equity_pct` 0, 101 and 12.345; `currency` "EUR"; `cooling_off_days` -1; `funding_phases` with a gap in `seq`; `governing_law` "XX"; `board_seat` "yes".
- [ ] Manual check (`LEGAL_DRAFTING_MODE=template_only`): `vesting` on a `safe` deal → 422 `term_not_in_template`; `other_terms` always rejected; `GET /terms/allowed?instrument=safe` lists the safe set; with the setting changed to another value every key is accepted.
- [ ] Manual check: `DELETE /terms/{key}?base_version=` → 204 and a `term.removed` WS event; deals in `agreed` or `abandoned` status → 409 `deal_locked` on POST and DELETE; a third user → 404.
- [ ] A WS client on `room:{id}` receives `term.updated` with the full term after each change; nothing in any response mentions positions.
- [ ] `/api/v1/schema` lists the four endpoints with examples.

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
