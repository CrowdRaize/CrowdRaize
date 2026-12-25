# NEGO-F06: Private positions

Module: NEGO (Assisted Chat Mode / Negotiation)   Order: 6 of 13   Size: S
Depends on: NEGO-F04   Unlocks: NEGO-F08, NEGO-F10

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/nego-module.md` (assumptions NEGO-A1 …, rules, planned design) and the Implementation Reports of NEGO-F04 (TERM_SPECS, validators, hooks), PLAT-F06 (audit), PLAT-F15 (party channel). Reuse what they built; do not duplicate it. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All NEGO tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Let each party set, read and clear confidential numeric limits per term (spec M5 item 4, SEC-3). Positions are the most sensitive data in the module: this feature builds the storage and API so that no code path can return one party's positions to the other, to an admin, to the shared channel, to a log or to the other party's AI prompt.

## 2. Context From Earlier Work
- NEGO-F04: `TERM_SPECS[key].numeric`, `validate_value`, `terms.register_change_hook`; `deals.party_of`; deal lock rule (`open`/`summary_pending` only).
- PLAT-F15 private channel `room:{deal_id}:party:{role}` and its authorizer (F02). PLAT-F06 audit; structlog redaction rules.
- If any of these is missing or named differently, adapt the call site and say so in your report; if something is missing entirely, stop and report.

## 3. Requirements
### Functional (spec M5 item 4 `[A]`, SEC-3, module rules 4 and 15)
1. **Model `PrivatePosition(BaseModel)`**: `deal` FK, `party` ∈ founder|investor, `term_key`, `limit_value` numeric(20,4), `direction` ∈ `min|max` (`min` = "I need at least this", `max` = "I can accept at most this"). Unique `(deal, party, term_key)`. Override `__repr__`/`__str__` so they never print the limit. **Do not register the model in the Django admin.**
2. **Numeric keys** (exactly): `investment_amount`, `pre_money_valuation`, `equity_pct`, `valuation_cap`, `discount_pct`, `profit_share_pct`, `distribution_ratio_pct`, `cooling_off_days`. Any other key → `400 validation_error` with `details.fields.positions` (e.g. "term_key 'vesting' cannot have a position"). The `limit_value` is validated with the same range rules as the term (`validate_value`), then stored as `Decimal`.
3. **`GET /api/v1/deals/{id}/positions`** — participant only. Returns **the caller's own positions only**: `{"positions": [{term_key, limit_value, direction, updated_at}], "numeric_term_keys": [...]}`, `limit_value` as a string with up to 4 dp. Response header `Cache-Control: private, no-store`.
4. **`PUT /api/v1/deals/{id}/positions`** `{positions: [{term_key, limit_value, direction}]}` — replaces the caller's whole set in one transaction (omitted keys are deleted; an empty list clears everything). At most 8 items, no duplicate `term_key` (`400 validation_error`). Deal status must be `open` or `summary_pending` (else `409 deal_locked`). Returns the new own set with `200`, same shape as GET and the same header.
5. **After a change**: call `positions.on_change` hooks `fn(deal, party, changed_keys)` (F10 registers one); publish `positions.updated {count}` on **the caller's party channel only** `room:{id}:party:{party}` (never on the shared channel); `audit.record("deal.positions_changed", data={"deal_id", "count"})` — no keys, no values, no direction.
6. **Single access point**: every read of `PrivatePosition` goes through `positions.for_party(deal, party)` (and, for F10's overlap check, `positions.both_for_term(deal, term_key)` that returns the two rows only to code inside `crowdraise/deals`). No serializer, view, admin, export or AI prompt builder reads the table another way. Add a short comment block in `positions.py` stating this rule.
7. **Logging**: never log `limit_value`, `direction` or the request body of these endpoints (add the path to the request-body redaction list from PLAT).

### Business and validation rules
- Strictly party-scoped: the other party's positions are never readable by REST, WS, export, admin or prompt (module rule 4, SEC-3, SEC-9).
- Positions do not change terms and are not visible in the term list, term sheet, summary or shared messages.
- Positions are allowed even before a term exists, because a party may prepare limits. They are cleared for a term only by PUT.
- Deal `abandoned`: GET still works for the owner of the positions; PUT → `409 deal_locked`.

### Non-functional
- p95 < 80 ms. No query returns rows of both parties for one request except F10's `both_for_term`.

### Out of scope
- Overlap computation (F10); agent use of positions (F08); web editor (NEGO-F15).

## 4. Design
- **One module-level access point** is the cheapest way to make "never leak" auditable: the tests include a static scan that fails when `PrivatePosition.objects` appears outside `positions.py`.
- **Direction min/max** makes overlap checking a pure interval intersection (F10) without storing a "range".
- **Audit holds only a count** because the audit log is readable by admins with the `audit` permission and positions must stay invisible to admins (SEC-9).

## 5. Architecture Diagrams

```mermaid
flowchart LR
  P[Party] -->|PUT /positions| V[positions view]
  V --> S[positions.replace_for_party]
  S --> DB[(PrivatePosition party-owned)]
  S -->|positions.updated| PC[room:id:party:role only]
  S -->|count only| AU[audit]
  S --> H[on_change hooks F10]
  DB -.never.-> SH[shared channel / term list / admin / other party]
```

## 6. Implementation Steps
1. `PrivatePosition` model and migration (not in admin); `positions.py` with `for_party`, `replace_for_party`, `both_for_term`, hook list.
2. Validation using `validate_value`; serializers (separate request and response classes); views, URLs, header.
3. Party-channel publish, audit, log redaction entry.
4. Run `make lint`, `make test`, manual checks; update architecture, progress and Section 9.

## 7. Done when
- [ ] Migration applies; `make lint` clean; `make test` passes (no new tests required).
- [ ] Manual check: investor `PUT` positions for `pre_money_valuation` (max) and `equity_pct` (max) → 200; `GET` as investor shows them; `GET` as the founder shows an empty list (never the investor's rows); the shared `GET /terms` shows no position anywhere.
- [ ] Manual check: invalid input → 400/422 style errors: key `vesting`, 9 items, duplicate key, `direction` "avg", `equity_pct` 150; `PUT` with an empty list clears the set; a third user → 404; a deal in `agreed` → 409 `deal_locked`.
- [ ] Manual check: a WS client on `room:{id}` (founder) receives nothing when the investor saves positions; the investor's client on `room:{id}:party:investor` receives `positions.updated {count}` with no values.
- [ ] `grep -rn "PrivatePosition" apps/core/crowdraise` shows reads only inside `crowdraise/deals/positions.py` (plus the model, migration and serializers that use `for_party`); the model is absent from `admin.py`; `audit` entries from a PUT contain only `deal_id` and `count`.
- [ ] Application log lines of a PUT contain no limit values (check the request log).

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
