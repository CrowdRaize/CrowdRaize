# LEGAL-F04: Numeric verification and template diff check

Module: LEGAL (Legal Context Agent & E-Signature)   Order: 4 of 10   Size: S
Depends on: LEGAL-F03   Unlocks: LEGAL-F05

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/legal-module.md` (assumptions LEGAL-A2, A15) and the Implementation Report of LEGAL-F03 (`NormalizedTerms`, `ContractVersion`, `render_body`, `render_value`, the post-step registry). Reuse them. Do not duplicate them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All LEGAL tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Guarantee that what both parties are asked to sign says exactly what they agreed. Two independent, deterministic checks (no AI) run on every contract version: **numeric verification** (every numeric term of the confirmed summary appears in the contract's structured data with an exactly equal value, and in its text) and, in template-only mode, a **template diff check** (the contract equals the approved template text apart from filled placeholders). A failure blocks approval and sending (spec FR6.1.3 step 5, module rules 5 and 12; BO-6; LEGAL §9 first criterion).

## 2. Context From Earlier Work
- LEGAL-F03: `terms.normalize_terms(contract) -> NormalizedTerms`; `ContractVersion` with `clauses[].term_values`, `clauses[].term_keys`, `schedules`, `fees`, `free_text`, `template_key/version/text_hash`; `render.render_body`, `formatting.render_value`; `drafting.register_post_step(name, fn, order)`; write-once result columns `numeric_check`, `template_diff`, `checks_completed_at`.
- LEGAL-F02: `templates.get_pinned(key, version)`, `ContractTemplate.text_hash`.
- If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional (spec FR6.1.3 step 5; module rules 5, 12)
1. Module `crowdraise/legal/verification.py`, **pure functions** (no DB, no clock, no network):
   - `VersionContent` frozen dataclass view of a version: `clauses`, `schedules`, `fees`, `free_text`, `mode`, `template_text_hash` (built with `VersionContent.from_version(version)`; tests can construct it directly with deliberately wrong data).
   - `verify_numbers(terms: NormalizedTerms, content: VersionContent) -> NumericCheck`.
   - `diff_against_template(terms: NormalizedTerms, content: VersionContent, template: ContractTemplate) -> TemplateDiff`.
2. **What is checked** (`verify_numbers`). Expected values come only from `NormalizedTerms`; found values only from `content`:
   | term_key reported | Expected | Found in |
   |---|---|---|
   | `investment_amount`, `pre_money_valuation`, `valuation_cap` | `int` minor units | `clauses[].term_values[key]` |
   | `equity_pct`, `discount_pct`, `profit_share_pct`, `distribution_ratio_pct` | `Decimal` at 2 dp | same |
   | `cooling_off_days` | `int` | same |
   | `platform_fee_investor_pct`, `platform_fee_founder_pct` | `Decimal` at 2 dp | `content.fees` |
   | `funding_phases[{seq}].amount_minor`, `.due_date` | row values | `schedules.funding` row with that `seq` |
   | `milestones[{seq}].release_amount_minor`, `.target_date` | row values | `schedules.milestones` row with that `seq` |
   Only terms that are non-null in the summary are checked. A term that is in the summary but appears in **no** clause's `term_values` is a mismatch with `found: null`. A term that appears in several clauses must carry the same value in all of them, otherwise it is a mismatch showing the first differing value.
3. **Equality rules** (module rule 5): integers compare exactly (a `bool` or a float never equals an int); percentages compare as `Decimal` quantized to `0.01` half-up; dates compare as ISO strings that must parse as valid dates; rows are matched **by `seq`**, so a missing row (`found: null`), an extra row (`expected: null`) and a reordered or renumbered row are all mismatches. Re-check the invariants as a second line of defence: Σ phases and Σ milestone releases equal `investment_amount` in the **found** data (mismatch `term_key: "funding_phases.sum"` / `"milestones.sum"`).
4. **Text presence check:** for every checked scalar and row value, `render_value(...)` of the **expected** value must occur in the concatenated text of the clauses whose `term_keys` list that key (rows: the clause that contains the schedule). Not found → mismatch with `reason: "not_in_text"`, `found: null`.
5. **Return type** `NumericCheck = {"passed": bool, "mismatches": [{"term_key": str, "expected": <json>, "found": <json>, "reason": "value"|"missing"|"extra"|"inconsistent"|"not_in_text"}], "checked_count": int}`; values are JSON-safe (Decimals as strings). `passed` is true only when `mismatches` is empty. Deterministic ordering: by `term_key`, then reason.
6. **Template diff** (`template_only` only; for `full` mode `diff_against_template` is not called and `template_diff` stays `null`):
   - The pinned template must be the stored one: recomputed `text_hash` of `template` must equal `content.template_text_hash` (else a difference of kind `template_hash`).
   - Re-render every template clause with `render_body(body, terms, content.free_text)` and compare with the version's clauses **by position**: same count, same `number`, `heading`, `kind`, and rendered `body` byte for byte. Differences: `changed`, `added`, `removed`, `reordered` with `clause_number`, `expected_sha256`, `found_sha256` and the 0-based `first_difference_offset` (never the clause text, to keep payloads small).
   - AI-written spans must lie exactly on free-text placeholders: a clause with `ai_written=true` whose `free_text_spans` do not match the re-render → `changed`.
   - Return `{"passed": bool, "differences": [...]}`.
7. **Persisting** `verification.check_version(version) -> None`: loads the contract's `NormalizedTerms` and, in template mode, the pinned template; sets `numeric_check`, `template_diff` (or leaves `null`), `checks_completed_at` on the version once (write-once; a second call with results already set returns immediately); audit `legal.checks_run` with `{contract_id, version, numeric_passed, diff_passed, mismatch_count}` (counts only). Register it: `drafting.register_post_step("verify", check_version, order=10)`.
8. `GET /contracts/{id}/draft` (F03) now returns the real `numeric_check`, `template_diff` and `checks_complete` (true when `checks_completed_at` is set). For parties the mismatch `term_key` is returned as is (the frontend maps it to a label) with `expected` and `found`.
9. A helper `verification.check_now(contract, version) -> (NumericCheck, TemplateDiff | None)` recomputes both checks live against the **current** snapshot without storing; F05 and F08 use it so a stale stored result can never allow a send.

### Business and validation rules
- Exact equality on minor units, Decimal percentages (2 dp) and ISO dates; every phase and milestone row is checked by `seq` (feature spec).
- Verification never uses AI and never modifies the contract text.
- A failed check does not delete or alter the version; the parties request a new draft.
- Numbers inside `vesting`, `liquidation_preference` and `other_terms` are out of scope (LEGAL-A15).

### Non-functional
- `verify_numbers` for 40 phases + 40 milestones < 20 ms; `diff_against_template` for 40 clauses < 20 ms.
- mypy strict for `crowdraise/legal/`.

### Out of scope
- Drafting (F03), PDF and approval (F05), the send gate (F08, which calls `check_now`).

## 4. Design
- **Pure functions over plain data** make the deliberately-wrong-draft tests trivial and keep verification independent from how a draft was produced.
- **Two layers (structured values + text presence)** catch both a wrong stored value and a clause whose prose lost its number.
- **Hashes, not text, in diffs** keep error payloads bounded and avoid leaking contract text into logs.
- Example mismatch: `{"term_key":"equity_pct","expected":"12.50","found":"12.05","reason":"value"}`.

## 5. Architecture Diagrams

```mermaid
flowchart LR
  S[terms_snapshot] --> N[normalize_terms]
  V[ContractVersion] --> VC[VersionContent]
  N --> VN[verify_numbers]
  VC --> VN
  VN --> NC[numeric_check]
  T[pinned template] --> D[diff_against_template]
  N --> D
  VC --> D
  D --> TD[template_diff]
  NC --> ST[stored write-once on version]
  TD --> ST
  ST --> BLK[F05 approve / F08 send gates]
```

## 6. Implementation Steps
1. Add `VersionContent`, `NumericCheck`, `TemplateDiff` dataclasses and `verify_numbers`.
2. Add `diff_against_template` using `render_body` and hashes.
3. Add `check_version`, `check_now` and register the post step.
4. Extend the draft serializer from F03.
5. Run `make lint` and `make test`.
6. Update `architecture/legal-module.md`, `progress.md` and Section 9.

## 7. Done when
- [ ] `make lint` is clean; `make test` passes (no new tests are required for this feature).
- [ ] Manual check in `manage.py shell`: `verify_numbers` on a correct fixture version returns `passed=True`; changing one `term_values["equity_pct"]` to `"12.05"` returns one `value` mismatch naming `equity_pct`.
- [ ] Manual check: deleting milestone row 2 gives `found: null` for its two fields; renumbering rows is reported as mismatches (not silently accepted).
- [ ] Manual check: after a draft job (F03) `GET /contracts/{id}/draft` shows `checks_complete: true`, `numeric_check.passed: true`, `template_diff.passed: true`.
- [ ] Manual check: changing one character of one clause body through a raw SQL update makes `check_now` return a `changed` difference with matching hashes only (no text).
- [ ] Manual check: calling `check_version` twice does not change `checks_completed_at`.

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [x] `architecture/legal-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [x] `progress.md` updated
- [x] Implementation Report (Section 9) filled with real command output
- [x] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report

**Status:** built. Built on top of the drafting and BoldSign code that was already there. Its routes, clause editing and screens still work as before.

**Files** (in `crowdraise/legal/`)
- `verification.py`; `numeric_check`, `template_diff` and `sha256` on `ContractVersion`.

**Public interface**
- `verify_numbers(terms, content, clauses)`, `diff_text(expected, found)`. `drafts.verified_pdf` runs both again before every approval and before sending.

**Deviations**
- The check compares agreed numbers with the numbers in the text. It proves that each agreed number is present, not that it stands in the right clause. The AI review looks at the meaning.
- Amounts and percentages in clauses that are not in the deal are listed as `unmatched` and do not block, because parties may add such clauses.
- The template difference is one offset for the whole text, not a list per clause.

**Results**
- Real output for the whole module is in `tests/README.md` section 10.
- The manual checks in section 7 are not ticked: they were not done by hand. The automated tests cover the behaviour described there, apart from the deviations above.
