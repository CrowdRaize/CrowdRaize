# NEGO-F11: Real-time contract builder (live term sheet)

Module: NEGO (Assisted Chat Mode / Negotiation)   Order: 11 of 13   Size: S
Depends on: NEGO-F05   Unlocks: NEGO-F12, NEGO-F14

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/nego-module.md` (assumptions NEGO-A1 …, rules, planned design) and the Implementation Reports of NEGO-F04 (TERM_SPECS, hooks, constants), NEGO-F05, PLAT-F04 (money helpers), PLAT-F15 (rt.publish). Reuse what they built; do not duplicate it. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All NEGO tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Build the live term sheet (§1.10 "real-time contract builder"): a deterministic, grouped view of the shared terms, showing which are confirmed and which are open, with money formatted in the deal currency, pushed to both parties on every term change. It also defines the required-term rules that the summary (F12) and review (F13) reuse.

## 2. Context From Earlier Work
- NEGO-F04: `TERM_SPECS` (labels), term values (normalised), `terms.register_change_hook`, `US_STATE_CODES`. NEGO-F05: confirmation. PLAT-F04: money helper (check its report for a formatter; if none exists add `deals/format.py::format_money(minor, currency)` that returns `$250,000.00` for USD with exact Decimal math).
- PLAT-F15: `rt.publish` after commit.
- If any of these is missing or named differently, adapt the call site and say so in your report; if something is missing entirely, stop and report.

## 3. Requirements
### Functional (§1.10, module rule 10 for the required set)
1. **Required-term rules** `crowdraise/deals/required.py`: `BASE_REQUIRED = (instrument, investment_amount, currency, funding_mode, milestones, cooling_off_days, governing_law)`; `required_keys(instrument, funding_mode) -> tuple[str, …]` adds instrument-specific keys (`equity`: `pre_money_valuation, equity_pct`; `safe` and `convertible_note`: at least one of `valuation_cap`, `discount_pct` — represented as the pseudo-key group `("valuation_cap", "discount_pct")` satisfied by either; `revenue_share`: `profit_share_pct, distribution_frequency, distribution_ratio_pct`) and `funding_phases` when `funding_mode == phased` (NEGO-A5). `missing_required(terms) -> list[str]` returns keys (or `"valuation_cap|discount_pct"`) not present among *confirmed* terms. Pure functions, exported as `deals.required`.
2. **Builder** `termsheet.build(deal) -> dict` (no LLM, no network, no randomness), sections in this order:
   1. "Parties and instrument": `instrument`, `investment_amount`, `currency`
   2. "Valuation and economics": `pre_money_valuation`, `equity_pct`, `valuation_cap`, `discount_pct`, `profit_share_pct`, `distribution_frequency`, `distribution_ratio_pct`
   3. "Funding": `funding_mode`, `funding_phases`
   4. "Milestones": `milestones`
   5. "Investor rights": `board_seat`, `information_rights`, `pro_rata_rights`, `liquidation_preference`, `vesting`
   6. "Term and law": `cooling_off_days`, `governing_law`, `other_terms`
   An item appears when the term exists **or** it is required for the current instrument/funding mode (then it is a placeholder). Economics keys for other instruments are hidden unless present. Item shape: `{key, label, state, value, value_display, version, founder_agreed, investor_agreed, required}` where `state` ∈ `missing | pending | under_discussion | confirmed`; a missing item has `value null`, `value_display "Not yet proposed"`, `version null`. Sections with no items are omitted.
3. **Display rules**: money → `$1,250,000.00` (USD, exact); percentages `12.50%`; `liquidation_preference` `1.00x`; days `14 days`; booleans `Yes`/`No`; enum labels `Equity`, `SAFE`, `Convertible note`, `Revenue share`, `Lump sum`, `Phased funding`, `Monthly`, `Quarterly`, `Annually`; `governing_law` as the state name via `US_STATE_NAMES`; `vesting` text as is; `funding_phases` → `value_display "3 phases totalling $300,000.00"` and `rows [{seq, amount_display, due_date}]`; `milestones` → `"2 milestones totalling $500,000.00"` and `rows [{seq, title, description, release_amount_display, due_date}]`; `other_terms` → joined list. Raw `value` is always included too.
4. **Completeness**: `completeness_pct = round_half_up(confirmed_required / total_required × 100)` as an integer, counting each required key (the pseudo-group counts once) with state `confirmed`; 0 when no instrument is chosen yet (only the base seven count). Also return `open_required_keys[]`.
5. **`GET /api/v1/deals/{id}/termsheet`** — participant only → `{deal_id, generated_at, currency, sections: [{title, items: [...]}], completeness_pct, open_required_keys}`. Works in every deal status (read only).
6. **Push**: register a change hook (F04) that, once per transaction (de-duplicate with a transaction-scoped flag), schedules after commit `rt.publish(room:{id}, "termsheet.updated", {"termsheet": build(deal)})` for `created`, `value_changed`, `removed`, `agreed`, `confirmed`. The payload is built after commit so it reflects the final state.

### Business and validation rules
- Deterministic: the same terms always produce byte-identical output except `generated_at`.
- The term sheet shows shared data only: no positions, no agent output.
- It is a working view, not the contract; wording stays "term sheet", not "agreement".

### Non-functional
- Build < 20 ms for a full deal; one query for terms.

### Out of scope
- Summary creation and validation (F12/F13); PDF export.

## 4. Design
- **`required.py` owned here** because the term sheet is the first consumer and F12/F13 import it, so there is one definition of "required".
- **Placeholder items for missing required terms** let both parties see what is still open (the spec's "confirmed vs open").
- **Build after commit** avoids pushing a state that later rolls back.

## 5. Architecture Diagrams

```mermaid
flowchart LR
  T[(Terms)] --> B[termsheet.build]
  R[required.py] --> B
  B --> G[GET /deals/id/termsheet]
  H[term change hook] --> C[on commit] --> B
  B --> W[termsheet.updated on room:id]
```

## 6. Implementation Steps
1. `required.py`, `format.py` (or reuse PLAT-F04 formatter), `US_STATE_NAMES`.
2. `termsheet.py` builder, serializers, view, URL, OpenAPI example.
3. Change hook with once-per-transaction push.
4. Run `make lint`, `make test`, manual checks; update architecture, progress and Section 9.

## 7. Done when
- [ ] `make lint` and `make test` pass (no new tests required).
- [ ] Manual check: on a new deal `GET /termsheet` shows the base placeholders as `missing`, `completeness_pct` 0; after proposing and confirming `instrument=equity` the equity placeholders (`pre_money_valuation`, `equity_pct`) appear as `missing`.
- [ ] Manual check: formatted values — `1250000000` minor USD → "$12,500,000.00"; `"12.5"` → "12.50%"; `"2"` liquidation preference → "2.00x"; `governing_law` DE → "Delaware"; phases show the total and rows.
- [ ] Manual check: confirm all seven base terms plus equity terms → `completeness_pct` 100 and `open_required_keys` empty; changing one term drops it back with that item `under_discussion`.
- [ ] Manual check: a WS client on `room:{id}` receives exactly one `termsheet.updated` per term change (not one per hook) with the full sheet; the payload has no positions.
- [ ] Shell: `required.missing_required({...})` handles the SAFE group (cap or discount satisfies it) and phased funding adds `funding_phases`.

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
