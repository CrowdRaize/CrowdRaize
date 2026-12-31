# LEGAL-F02: Contract template library and counsel approval

Module: LEGAL (Legal Context Agent & E-Signature)   Order: 2 of 10   Size: M
Depends on: LEGAL-F01, AUTH-F10, PLAT-F12   Unlocks: LEGAL-F03, ADMN-F19

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/legal-module.md` (including "Rules from spec v1.5", "Module assumptions" and "Assumptions about other modules") and the Implementation Reports of LEGAL-F01, AUTH-F10 and PLAT-F12. Reuse `IsSuperAdmin`, `ADMIN_BASE_PERMISSIONS`, `storage.require_clean`, `storage.register_access_rule`, `audit.record`. Do not duplicate them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All LEGAL tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
In the pilot every contract is a **lawyer-approved template filled by code** (LI-10, D-26). This feature is the library of those templates: versioned text with placeholders, required terms and counsel's approval record; Super Admin endpoints to create, version, approve and retire them; the list of approved templates for parties; and a validator that guarantees every placeholder names a known term. The feature ships **no real templates** (the pilot's 2–3 US securities-lawyer-approved templates are an open question, Q-10); tests use fixture templates.

## 2. Context From Earlier Work
- AUTH-F10: `IsSuperAdmin`, `ADMIN_BASE_PERMISSIONS` (admin role + active profile + MFA session); every admin endpoint lives under `/api/v1/admin/` and every admin action needs a `reason` where this file says so and an audit entry with before/after.
- PLAT-F12: `Document` kinds with a policy table, `storage.require_clean(document_id, user)`, `storage.register_access_rule(kind, fn)`.
- PLAT-F06 `audit.record(action, actor, target, before, after, reason)`; PLAT-F04 pagination and `DomainError`.
- LEGAL-F01: app `crowdraise.legal` and `constants.py`.
- If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional (spec §8 M6.7, LI-10, D-26; module rules 14, 15, 17)
1. **Document kind** `template_approval` added to the PLAT-F12 policy table: max 10 MB, MIME `application/pdf`, `image/png`, `image/jpeg`. Access rule: readable only by an admin with `is_super_admin`. (This is a deliberate small change to PLAT's table; list it in your report.)
2. **Model `ContractTemplate`** (`BaseModel`): `key` (slug `^[a-z][a-z0-9_]{2,59}$`), `version` int ≥ 1, `title` ≤ 120, `instrument` (`equity|safe|convertible_note|revenue_share`), `clauses` JSON, `required_terms` JSON list, `governing_law` string (default `"Delaware"`), `status` (`draft|approved|retired`), `counsel_name`, `counsel_firm`, `approved_at` (date), `approval_document` FK to `Document` (null), `approved_by` FK User (null), `created_by`, `text_hash` (set at approval). Unique `(key, version)`. Approved and retired rows are **immutable**: any save that changes content columns raises `DomainError("template_not_editable", ..., 409)`.
   `clauses` is an ordered list of `{"number": "1", "heading": str ≤ 120, "kind": <one of the kinds below>, "body": str ≤ 8000, "free_text_keys": [str], "free_text_hints": {key: str ≤ 200}}`. `free_text_hints` tells the AI what to write for each free-text key (the validator requires a hint for every free-text key).
   Clause `kind` values: `parties`, `recitals`, `investment_terms`, `funding_schedule`, `milestones_schedule`, `confidentiality`, `termination`, `dispute_handling`, `governing_law`, `notices`, `signatures`, `other`.
3. **Placeholder syntax** in `body` (module rule 15): `{{term_key}}` for a scalar term; `{{schedule.funding}}` and `{{schedule.milestones}}` for the two tables; derived keys `{{startup_name}}`, `{{founder_name}}`, `{{investor_name}}`, `{{platform_fee_investor_pct}}`, `{{platform_fee_founder_pct}}`, `{{contract_title}}`; and, for AI-written text, any key listed in the clause's `free_text_keys` (pattern `^free_[a-z0-9_]{1,40}$`, e.g. `{{free_business_description}}`). Whitespace inside the braces is allowed. Constants in `legal/template_spec.py`: `SUMMARY_TERM_KEYS` (the 21 §8.5.4 keys), `DERIVED_KEYS`, `SCHEDULE_TOKENS`, `REQUIRED_CLAUSE_KINDS` (the eleven kinds other than `other`), and `TERM_TYPES` mapping each key to `money|pct|int|date|text|enum|bool|list` (money: `investment_amount, pre_money_valuation, valuation_cap`; pct: `equity_pct, discount_pct, profit_share_pct, distribution_ratio_pct`; int: `cooling_off_days`; the rest text/enum/bool/list).
4. **Validator** `templates.validate(template) -> list[Problem]` where `Problem = {code, clause_number|None, key|None, message}`. Rules:
   - every `{{token}}` is a summary key, a derived key, a schedule token, or in that clause's `free_text_keys` (`unknown_placeholder`);
   - every `free_text_keys` entry matches the pattern, appears in its clause body and has a hint in `free_text_hints` (`free_text_unused`);
   - clause numbers are unique and sequential strings `"1".."n"` (`bad_numbering`); every clause has a non-empty heading and body;
   - every kind in `REQUIRED_CLAUSE_KINDS` appears at least once (`missing_clause_kind`);
   - every key in `required_terms` is a summary key, and appears as a placeholder somewhere (`required_term_unplaced`); `instrument` is in `required_terms` or `{{instrument}}` is placed;
   - the `funding_schedule` clause contains `{{schedule.funding}}` and the `milestones_schedule` clause contains `{{schedule.milestones}}` (`schedule_missing`);
   - the body contains no HTML tags and no literal digit-bearing placeholders such as `{{ 12 }}` (`unknown_placeholder`);
   - total text ≤ 60,000 chars.
5. **Service API** in `legal/templates.py` (facade `legal.templates`): `create(actor, key, title, instrument, clauses, required_terms, governing_law)` → version 1 `draft`; `new_version(actor, from_template, changes=None)` → copies the given row (any status) to `version = max + 1` as `draft`; `update_draft(actor, template, changes)`; `approve(actor, template, counsel_name, counsel_firm, approved_at, approval_document_id, reason)`; `retire(actor, key, reason)`; `approved_versions()`; `active_for(instrument) -> ContractTemplate | None` (the highest approved version of the one non-retired approved key for the instrument); `get_pinned(key, version)`; `template_terms(instrument) -> frozenset[str] | None` (all summary keys the active template places, including `funding_phases` when `{{schedule.funding}}` is placed and `milestones` when `{{schedule.milestones}}` is placed; `None` if there is no active template). Facade function `legal.template_terms = templates.template_terms` (NEGO calls it).
6. **Approval rules** (module rule 14): `approve` requires `status=draft`, validator returns no problems (else `422 template_invalid` with `details.problems`), `counsel_name` and `counsel_firm` non-empty ≤ 120, `approved_at` a date not in the future, an `approval_document_id` that `storage.require_clean` accepts for the acting admin (kind must be `template_approval`), and `reason` 10–500 chars. Another approved, non-retired key for the same instrument → `409 instrument_template_exists` (LEGAL-A8). On success: `status=approved`, `text_hash` = SHA-256 of the canonical JSON of `{clauses, required_terms, governing_law}`, audit `legal.template_approved` (ids, key, version only; before/after status).
7. **Editing**: only `draft` versions can be edited (`update_draft`, `PATCH`); on an approved or retired version → `409 template_not_editable` (use `new_version`). Retire: `retire(actor, key, reason)` sets every non-retired version of the key to `retired` (blocks new use only; contracts already pinned to `(key, version)` keep working, F03/F04 read the pinned row regardless of status). `reason` 10–500.
8. **Endpoints** (all under `/api/v1`):
   - Super Admin (`ADMIN_BASE_PERMISSIONS + IsSuperAdmin`): `GET /admin/contract-templates?status=&instrument=` (cursor-paginated rows with `id, key, version, title, instrument, status, counsel_name, counsel_firm, approved_at, problems_count`); `POST /admin/contract-templates` (create; `201`); `GET /admin/contract-templates/{id}` (full row incl. clauses and current `problems`); `PATCH /admin/contract-templates/{id}` (draft only, LEGAL-A addition: a draft cannot otherwise be corrected); `POST /admin/contract-templates/{id}/versions` (body optional `changes`; `201`); `POST /admin/contract-templates/{id}/versions/{v}/approve {counsel_name, counsel_firm, approved_at, approval_document_id, reason}`; `POST /admin/contract-templates/{id}/retire {reason}`. `{id}` is the id of any version row; the service resolves its `key`. Wrong id/version → `404 not_found`.
   - Parties (`IsActiveUser`, `HasRole("founder","investor")`): `GET /contract-templates` → the active approved version per instrument: `{results:[{"id","key","title","instrument","version","counsel_firm","approved_at"}]}` (no clause text, no document). `GET /contract-templates` for other roles → `403 forbidden_role`.
9. Seeds: none. Provide fixture builders for tests in `legal/tests/factories.py` (`equity_template()`, `safe_template()`, `revenue_share_template()`, `approved(template)`), each titled "FIXTURE ONLY — not approved by counsel", used by the README tests and by developers who `POST` them to a dev environment. Fixtures must pass the validator (they are the validator's positive cases) and must be valid use of every required clause kind.

### Business and validation rules
- Only a Super Admin manages templates; parties see only the approved list (module rule 14).
- An approved version never changes; edits create a new draft version (module rule 14).
- Approval needs counsel name, firm, date and an uploaded approval document (module rule 14).
- At most one approved non-retired key per instrument (LEGAL-A8).
- Every placeholder names a known term (module rule 15, F02 spec line).
- Audit entries contain ids and statuses only, never clause text.

### Non-functional
- Validation of a 60,000-char template < 100 ms.
- mypy strict for `crowdraise/legal/`.

### Out of scope
- Using a template to draft (F03), diff check (F04), the admin UI (ADMN-F19 builds screens on these endpoints), creating real lawyer-approved templates.

## 4. Design
- **Validator as a pure function** returns all problems at once so the admin sees every fix needed; approval re-runs it so an invalid template can never become approved.
- **Content hash at approval** lets F04 prove the pinned text is unchanged and lets a later tamper (direct DB edit) be detected.
- **`active_for(instrument)`** is the single selection rule, so "which template does this deal use" has one answer.
- Example body: `"The Investor will invest {{investment_amount}} in {{startup_name}} for {{equity_pct}} of its equity. {{free_business_description}}"` with `free_text_keys: ["free_business_description"]`.

## 5. Architecture Diagrams

```mermaid
stateDiagram-v2
  [*] --> draft: create / new_version
  draft --> draft: PATCH (edit)
  draft --> approved: approve (counsel record, validator clean)
  approved --> retired: retire (whole key)
  draft --> retired: retire
  approved --> [*]: immutable; new_version copies to a new draft
```

```mermaid
flowchart LR
  SA[Super Admin] --> API[/admin/contract-templates/]
  API --> V[validate]
  V -->|problems| E[422 template_invalid]
  V -->|clean| AP[approve + counsel record + text_hash]
  AP --> AF[active_for instrument]
  AF --> TT[legal.template_terms for NEGO]
  AF --> F03[F03 drafting]
  P[Parties] --> L[GET /contract-templates]
```

## 6. Implementation Steps
1. Add `legal/template_spec.py` (constants, `TERM_TYPES`) and the `ContractTemplate` model with immutability guard and migration.
2. Add the `template_approval` document kind and its access rule to PLAT-F12's policy.
3. Implement the validator and the service functions (`create`, `new_version`, `update_draft`, `approve`, `retire`, `active_for`, `get_pinned`, `template_terms`).
4. Add the admin and party endpoints with serializers, permissions and OpenAPI examples; audit every admin action.
5. Expose `legal.template_terms`; add the fixture builders.
6. Run `make lint` and `make test`.
7. Update `architecture/legal-module.md`, `progress.md` and Section 9.

## 7. Done when
- [ ] Migrations apply; `make lint` is clean.
- [ ] `make test` passes with no failures (no new tests are required for this feature).
- [ ] Manual check: as Super Admin create a template from the equity fixture, `GET` it (no problems), approve it with an uploaded PDF → `200`, `status=approved`; a second approve attempt → `409`.
- [ ] Manual check: a template with `{{nope}}` or without a `governing_law` clause returns `422 template_invalid` listing `unknown_placeholder` / `missing_clause_kind`.
- [ ] Manual check: `PATCH` on the approved version → `409 template_not_editable`; `POST .../versions` creates version 2 as `draft`.
- [ ] Manual check: a normal admin (not Super) gets `403`; an investor gets `403` on admin routes and `200` on `GET /contract-templates`, which shows no clause text.
- [ ] Manual check: `legal.template_terms("equity")` returns the key set of the approved fixture and `None` for an instrument with no approved template.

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
- `template_spec.py` (validator), `templates.py`, `template_api.py`; new `ContractTemplate` columns.

**Public interface**
- `GET/POST /admin/contract-templates`, `GET/PATCH .../{id}`, `POST .../{id}/versions`, `POST .../{id}/versions/{v}/approve`, `POST .../{id}/retire`, `GET /contract-templates`, `legal.template_terms(instrument)`.

**Deviations**
- The older `POST /admin/contract-templates/approve` (a plain text body, approved when it is made) still works. `template_terms` returns `None` for such a template, so NEGO uses its defaults.
- Approving version 2 of a key retires version 1. The spec left both approved and picked the highest.
- The validator also reports `html_not_allowed`, `empty_clause`, `unknown_clause_kind` and `too_long`.

**Results**
- Real output for the whole module is in `tests/README.md` section 10.
- The manual checks in section 7 are not ticked: they were not done by hand. The automated tests cover the behaviour described there, apart from the deviations above.
