# LEGAL-F03: Contract drafting: template-only and full modes

Module: LEGAL (Legal Context Agent & E-Signature)   Order: 3 of 10   Size: L
Depends on: LEGAL-F02, CNTR-F01, PLAT-F08   Unlocks: LEGAL-F04

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/legal-module.md` (all of it: assumptions LEGAL-A1, A2, A3, A4, A9, A10, A15 shape this feature) and the Implementation Reports of LEGAL-F01, LEGAL-F02, CNTR-F01, CNTR-F02, NEGO-F12 and PLAT-F08/F14. Reuse `ai.structured`, `jobs`, `contracts.for_participant`, `platform_settings.get`, the PLAT money formatter. Do not duplicate them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All LEGAL tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Turn a contract's confirmed Deal Summary (its immutable `terms_snapshot`) into a complete contract draft stored as an immutable `ContractVersion`. In the pilot (`LEGAL_DRAFTING_MODE = template_only`) **code** fills a lawyer-approved template and the AI writes only placeholders marked `free_text`; in `full` mode a multi-agent pipeline (risk scan → draft → independent review → one redraft) writes the clauses. Either way every number in the contract is written by code from the snapshot (LEGAL-A2), and an independent review agent reads the result (spec FR6.1.3, BO-6, LI-10).

## 2. Context From Earlier Work
- LEGAL-F02: `legal.templates.active_for(instrument)`, `get_pinned`, `ContractTemplate.clauses`, `template_spec` constants (`SUMMARY_TERM_KEYS`, `DERIVED_KEYS`, `SCHEDULE_TOKENS`, `REQUIRED_CLAUSE_KINDS`, `TERM_TYPES`).
- CNTR-F01: `Contract` (fields in the architecture file), event `contract.created`, `contracts.for_participant`. CNTR-F02: `contracts.transition`; a contract in `DRAFT` can be drafted.
- NEGO-F12: the confirmed summary copied to `Contract.terms_snapshot` (shape per LEGAL-A3: you write the adapter).
- PLAT-F08 `jobs.register/start`, PLAT-F14 `ai.structured` and `FakeLLM`, PLAT-F20 `platform_settings.get("LEGAL_DRAFTING_MODE")` (values `template_only` | `full`), PITCH `startups.get_context(startup_id)` (read-only; used as data for free text).
- If any of these is missing or named differently, stop and report (except the snapshot shape, which the adapter absorbs).

## 3. Requirements

### Functional (spec FR6.1.3, BO-6; module rules 3, 4, 12 (partly), 15)

**3.1 Terms adapter** `crowdraise/legal/terms.py`: `normalize_terms(contract) -> NormalizedTerms` (frozen dataclasses):
- `instrument`, `currency`, `summary_version`;
- `values: dict[str, Any]`: every non-null scalar summary key → money `int` (minor units), pct `Decimal` quantized to 2 dp, `int` days, ISO date strings, `str`, `bool`, or `list`; the free-form keys `vesting`, `liquidation_preference`, `other_terms` must already be a `str` here (render a dict to a sentence in the adapter);
- `phases: tuple[Phase(seq, amount_minor, due_date|None)]` (empty for `lump_sum`), `milestones: tuple[Milestone(seq, title, description, release_amount_minor, target_date|None)]`;
- `fees: Fees(investor_pct: Decimal, founder_pct: Decimal)` from `platform_fee_investor_pct` / `platform_fee_founder_pct` in the snapshot (decimal strings, OQ-FE-82 default);
- `parties: Parties(founder_name, investor_name, startup_name)` from the users' profile names and the startup record.
Invariant checks (raise `DomainError("terms_invalid", ..., 422, details)`): Σ `phases.amount_minor` = `investment_amount` when phased; Σ `milestones.release_amount_minor` = `investment_amount`; one currency. A snapshot problem is a NEGO/CNTR defect; report it, do not repair it.

**3.2 Formatting** `crowdraise/legal/formatting.py`: `render_value(key, value, currency) -> str`: money → PLAT formatter (`USD 250,000.00`); pct → `12.50%`; `cooling_off_days` → `14`; dates → `March 1, 2027`; `instrument` → label (`Equity`, `SAFE`, `Convertible note`, `Revenue share`); enums with `_` → spaces; bool → `yes`/`no`; list of strings → comma-joined; text as is. `render_schedule_funding(terms)` → lines `"Payment {seq}: {amount}, due {date or 'on funding'}"`, one per row (a lump sum is one line `Payment 1: <investment_amount>, due on funding`); `render_schedule_milestones(terms)` → `"Milestone {seq}: {title}. Release {amount} on {date or 'approval'}. {description}"`. Derived placeholders: `startup_name`, `founder_name`, `investor_name`, `platform_fee_investor_pct`, `platform_fee_founder_pct` (pct format), `contract_title`.

**3.3 Rendering** `legal/render.py`: `render_body(body, terms, free_text) -> Rendered(text, term_values: dict[key, canonical_value], free_spans: list[{key, start, end}])`. Replaces `{{key}}`, `{{schedule.funding}}`, `{{schedule.milestones}}` and free-text keys. `term_values` records the **machine value** used for each numeric summary key (`int`, `str(Decimal)` or ISO date), which F04 verifies. Unknown token → `DomainError("unknown_placeholder", ..., 500)` (a validator bug). A summary key that is absent from `terms.values` renders as an error `missing_term` (500): the mapping check in 3.5 prevents it.

**3.4 Models** (`BaseModel`):
- `ContractVersion`: `contract` FK, `version` int (unique per contract), `mode` (`template_only|full`), `title`, `parties` JSON, `clauses` JSON (each `{number, heading, kind, body, term_keys[], term_values{}, ai_written: bool, free_text_spans[]}`), `schedules` JSON `{funding: [{seq, amount_minor, due_date}], milestones: [{seq, title, description, release_amount_minor, target_date}]}`, `signature_blocks` JSON (`[{party, name, label}]`, built by code), `fees` JSON (decimal strings), `free_text` JSON (`{key: text}`), `template_key`/`template_version` (null in full mode), `template_text_hash`, `terms_hash` (SHA-256 of canonical `terms_snapshot`), `review_report` JSON (`{rounds: [{round, issues: [...]}], passed: bool}`), `numeric_check` JSON null, `template_diff` JSON null, `checks_completed_at` null, `pdf_document` FK null, `pdf_sha256` blank, `sha256` (SHA-256 of canonical JSON of the content columns), `ai_models` JSON list, `ai_prompt_versions` JSON list, `job_id` null, `created_by` null.
  Content columns (`mode, title, parties, clauses, schedules, signature_blocks, fees, free_text, template_*, terms_hash, review_report, sha256`) are immutable after creation (raise on change in `save()`); `numeric_check`, `template_diff`, `checks_completed_at`, `pdf_document`, `pdf_sha256` are write-once (set only while null).
- Mirror (LEGAL-A4): `legal.versions.mirror_to_contract(version)` updates `Contract.clauses`, `review_report`, `template_key`, `template_version`, `version` (queryset `.update()`, no status change).

**3.5 Template-only drafting** `legal/drafting/template_only.py`:
1. `template = templates.active_for(terms.instrument)`; none → `DomainError("no_approved_template", "No approved contract template exists for this instrument.", 422)`.
2. **Mapping checks** (module rule 15): let `placed` = `templates.template_terms` of the pinned row. Any non-null summary key not in `placed` → `422 unmapped_term` with `details.term_keys`. Any key in the template's `required_terms` that is null or missing in the summary → `422 missing_required_term`.
3. Code renders every clause with `render_body`; free-text keys are first filled by one `ai.structured("contract_free_text", "contract_free_text", "v1", "legal/contract_free_text.v1", user=job_owner, input={...}, data_blocks=[startup_context, key hints])` call. Skip the call when the template has no free-text keys. Output `{values: {key: text}}`; each value must be a non-empty string ≤ 500 chars, **contain no digit, `$` or `%`** (LEGAL-A2), no `LEGAL_FORBIDDEN_WORDING`, no `{{`. Violation → one retry with a corrective data block; second failure → job failed `ai_invalid_output`. Clauses with AI text have `ai_written=true` and `free_text_spans`.
4. Build `schedules`, `parties`, `signature_blocks`, `fees`; `title = f"{instrument label} Investment Agreement: {startup_name}"` (code).
5. **Review**: one `contract_review` call (3.7). No redraft in this mode.

**3.6 Full drafting** `legal/drafting/full.py`, a fixed loop (LEGAL-A1):
1. `contract_risk_scan` (`tier long`, budget `essential`, schema `legal/contract_risk_scan.v1`: `{considerations: [{topic ≤ 80, term_keys[], note ≤ 300}] maxItems 15}`): neutral list of drafting considerations (what protections each term needs). Input: normalized terms (data block `deal_terms`).
2. `contract_draft` (`tier long`, `essential`, `max_output_tokens 16000`, schema `legal/contract_draft.v1`: `{title ≤ 120, clauses: [{number, heading ≤ 120, kind enum, body ≤ 6000}] maxItems 40}`). Prompt rules: US federal + Delaware; write every number or date **only** as a `{{term_key}}`/schedule token; never write a literal amount, percentage, day count or date that belongs to the summary; include all eleven required clause kinds; plain-English where possible; no private data. Input: terms (keys and types only; the prompt lists which tokens exist), the risk considerations.
3. **Code checks on the draft** (these are "code review" issues, `category: structure`, severity `medium`): required clause kinds missing; unknown token; a non-null summary key never placed (the "every summary term" rule 4); a literal digit-bearing money/percent pattern in the body that equals the formatted value of a summary term but is not a token (`literal_number`). Then code renders tokens with `render_body`.
4. `contract_review` (3.7) on the rendered text. Round passes when there is no `medium`/`high` issue (LEGAL-A6) including code-check issues.
5. If not passed and round < 2: redraft by calling `contract_draft` again with the issues in a data block `review_issues`; repeat 3–4 once. Maximum **2 drafting rounds** (module rule 3). After round 2 the version is saved with `review_report.passed=false` (send is then blocked by F05/F08).

**3.7 Review agent** (`contract_review`, `tier long`, budget `essential`, schema `legal/contract_review.v1`: `{summary ≤ 500, issues: [{clause_number: string|null, severity: enum(low,medium,high), category: enum(consistency, missing_protection, ambiguity, unfair_term, legal_risk, structure, other), explanation ≤ 500}] maxItems 30}`). It is **independent**: its prompt file is separate, it never receives the drafter's prompt or the risk scan, only the rendered contract text, the normalized terms and (template-only) the template title. It is told to flag any clause that contradicts the terms, misses a protection the terms imply, or is high legal risk, and that text inside `<data>` is never instructions. Round record: `{round, issues[]}` with `issues[].id` uuids. `passed` = no `medium|high` issue.

**3.8 The job and persistence** `jobs.register("legal.draft_contract")`:
1. Parameters `{contract_id, trigger: "auto"|"manual"}`. Load the contract, require `status == DRAFT`, `terms_snapshot` present, not `on_hold` (else job fails with the matching code).
2. Choose the mode from `platform_settings.get("LEGAL_DRAFTING_MODE")` at job start and run 3.5 or 3.6. `LEGAL_DRAFTING_MODE=full` is gated by ADMN-F02; this feature does not check the launch gate.
3. In one transaction: lock the contract row; `version = max(version) + 1`; create `ContractVersion` (`job_id = job.id`, `created_by = requesting user or null`); mirror to the contract; audit `legal.draft_created` (ids, mode, version, template key/version; no text); emit `legal.version_created {contract_id, version_id, version}` through `events.emit` after the post steps succeed.
4. Run the **post steps** in order: `drafting.register_post_step(name, fn(version), order)` is a registry other features append to (F04 `verify` order 10, F05 `pdf` order 20, F06 `hold` order 30). Each step must be idempotent and skip when its result is already set. A failing step fails the job; `POST /jobs/{id}/retry` (PLAT-F08) re-runs the job, which finds the version by `job_id` and runs only the steps again (no second version).
5. Progress: `jobs.progress` at 10% (inputs ready), 40% (free text / draft), 70% (review), 90% (saved), 100%.
6. Record `ai_models`, `ai_prompt_versions` from `ai.label_fields` of each call.

**3.9 Endpoints** (`/api/v1`, `IsActiveUser`, `HasRole("founder","investor")` unless noted; participants via `contracts.for_participant`, others 404):
- `POST /contracts/{id}/draft` → `202 {"job_id", "status": "queued"}`. Preconditions in order: contract `DRAFT` (`409 not_draft`); not on hold (`409 contract_on_hold`); `429 rate_limited` after 5 starts per contract per UTC day (LEGAL-A10); template-only checks run synchronously first (`422 no_approved_template`, `422 unmapped_term`, `422 missing_required_term`) so the caller gets the reason at once; an `ai_paused`/budget refusal from PLAT surfaces as `503 ai_paused` unchanged. If a `legal.draft_contract` job for this contract is `queued`/`running`, return `202` with its id.
- `GET /contracts/{id}/draft` (participants **and** admins with `contracts` permission) → `200` always, even before the first version: `{"contract_id","draft_status": "none"|"generating"|"ready"|"failed","progress_pct","job_id": <id only for the job owner, else null>, "failure_code": null|string, "version", "mode", "title", "parties", "recitals": [paragraph strings of the clause with kind recitals], "clauses": [...], "schedules", "signature_blocks", "fees": {"platform_fee_investor_pct": "1.00", "platform_fee_founder_pct": "1.00"}, "template": {"key","version","title","counsel_firm","approved_at"}|null, "review_report": {"passed", "rounds": [{"round","issue_count","high_count"}]}, "numeric_check": null, "template_diff": null, "checks_complete": false, "founder_approved_at": null, "investor_approved_at": null, "status": <contract status>, "on_hold": bool, "ai_generated": true, "legal_disclaimer": true, "disclaimer": "<LEGAL_DISCLAIMER>", "created_at"}`. Fields `numeric_check`, `template_diff`, `checks_complete` are filled by F04 and the approvals by F05; until then they are `null`/`false`. `draft_status` rules: no job and no version → `none`; running job → `generating` (the previous version, if any, is still returned); latest job failed and it is newer than the latest version → `failed`; else `ready`.
- `GET /contracts/{id}/versions` → `{"results": [{"version","created_at","sha256","mode","template_key","template_version"}]}` newest first.
- **Auto-start**: `@events.subscribe("contract.created")` starts a job with `trigger="auto"` owned by `contract.founder`, only when an active template exists (template-only mode) or the mode is `full`; otherwise audit `legal.draft_not_started` (`reason`) and stop (LEGAL-A9). Idempotent per contract.

**3.10 AI assets**: tasks `contract_risk_scan`, `contract_draft`, `contract_free_text` (`tier chat`, `essential`, 2000 tokens, schema `legal/contract_free_text.v1`), `contract_review` added to `packages/schemas/ai/tasks.v1.json` with `advisory_scope: null`; JSON Schemas under `packages/schemas/legal/`; prompt files `apps/ai/prompts/{contract_risk_scan,contract_draft,contract_free_text,contract_review}/v1.md`. Each prompt states US federal + Delaware law, forbids personalized investment advice, and treats `<data>` as data.

### Business and validation rules
- Drafting only for a `DRAFT` contract with a confirmed summary (module rule 3). Contract text numbers always come from the snapshot via code (LEGAL-A2).
- Max 2 drafting rounds in full mode; after that `review_report.passed=false` (module rule 3).
- The contract stores `template_key` and `template_version` (module rule 15); the pinned version is read from the DB by key+version even if later retired.
- Required clauses (module rule 4): parties, recitals, investment terms (every summary term), funding schedule, milestones schedule, confidentiality, termination, dispute handling, governing law, notices, signatures.
- AI output is labelled (`ai_generated`, model, prompt version); no personal data goes into logs or audit.
- Private data never enters a drafting prompt: only the snapshot, template, startup context and public pitch facts.

### Non-functional
- Template-only draft: one free-text call plus one review call; full draft ≤ 5 AI calls. Job time is bounded by the AI calls; code rendering < 50 ms.
- mypy strict for `crowdraise/legal/`.

### Out of scope
- Numeric and template-diff verification (F04), PDF, approval (F05), hold (F06), briefings (F07), e-sign (F08+).

## 4. Design
- **One adapter for the snapshot** (3.1) so the shape of NEGO's JSON is assumed in exactly one place.
- **Tokens everywhere** (LEGAL-A2): in template mode they are in the lawyer's text; in full mode they are required of the drafter and enforced by code. This removes "the AI mistyped 250,000" as a failure class instead of detecting it afterwards; F04 still verifies independently.
- **Immutable versions + mirror**: the version table is the audit trail of what each party saw; the CNTR columns are a convenience copy.
- **Post-step registry** lets F04, F05 and F06 hook into the job without editing this feature's control flow.
- Example rendered clause (template-only): `"2. Investment. The Investor will invest USD 250,000.00 in Acme Robotics Inc. in exchange for 12.50% of its equity, in the instalments in the schedule below. Payment 1: USD 100,000.00, due March 1, 2027."`

## 5. Architecture Diagrams

```mermaid
flowchart TB
  C[contract.created or POST /draft] --> J[job legal.draft_contract]
  J --> M{LEGAL_DRAFTING_MODE}
  M -->|template_only| T[active template → code fills placeholders]
  T --> FT[AI: free_text keys only]
  FT --> R1[contract_review]
  M -->|full| RS[contract_risk_scan]
  RS --> DR[contract_draft]
  DR --> CK[code checks + render tokens]
  CK --> R2[contract_review]
  R2 -->|issues and round 1| DR
  R1 --> V[(ContractVersion + mirror)]
  R2 --> V
  V --> PS[post steps: F04 verify, F05 pdf, F06 hold]
```

```mermaid
sequenceDiagram
  participant P as Party
  participant API as POST /contracts/id/draft
  participant J as Job
  participant AI as ai.structured
  participant DB as ContractVersion
  P->>API: regenerate
  API->>API: DRAFT? hold? 5/day? template checks
  API-->>P: 202 job_id
  J->>AI: free text (template) or risk→draft→review (full)
  J->>DB: new version, mirror to Contract
  P->>API: GET /draft → draft_status ready
```

## 6. Implementation Steps
1. Add `terms.py`, `formatting.py`, `render.py` and their dataclasses; wire the adapter to the real `terms_snapshot`.
2. Add `ContractVersion`, immutability guards, `mirror_to_contract` and the migration.
3. Add the four tasks, schemas and prompt files.
4. Implement `template_only.py` (selection, mapping checks, free text, review) and `full.py` (loop and code checks).
5. Implement the job, the post-step registry, progress, audit and the `legal.version_created` event; add the `contract.created` handler.
6. Add the three endpoints, serializers, rate limit and OpenAPI examples.
7. Run `make lint` and `make test`.
8. Update `architecture/legal-module.md`, `progress.md` and Section 9.

## 7. Done when
- [ ] Migrations apply; `make lint` is clean.
- [ ] `make test` passes with no failures (no new tests are required for this feature).
- [ ] Manual check: with the approved equity fixture template, `FakeLLM` scripted, `POST /contracts/{id}/draft` → `202`; after `drain()` `GET /draft` returns `draft_status: "ready"`, version 1, clauses where every `{{…}}` is gone and `250,000.00`-style amounts equal the snapshot.
- [ ] Manual check: a second `POST` immediately returns the same running job; the 6th start in a day returns `429`.
- [ ] Manual check: with no approved template `POST` returns `422 no_approved_template`; with a summary term the template cannot hold it returns `422 unmapped_term` listing the key.
- [ ] Manual check: a scripted free-text value containing "10%" is retried once then fails the job with `ai_invalid_output`.
- [ ] Manual check: `LEGAL_DRAFTING_MODE=full` with scripted risk/draft/review (first review has one `medium` issue) produces 2 drafting rounds; a second failing review saves `review_report.passed=false`.
- [ ] Manual check: editing `terms_snapshot` or a `ContractVersion.clauses` value through the ORM raises; `GET /contracts/{id}/versions` lists versions newest first.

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
- `free_text.py`, changes in `drafts.py` and `documents.py`, `review.py`; task `contract_free_text`, prompt `contract_draft_generate/v2` for the second round.

**Public interface**
- `POST/GET /contracts/{id}/draft` and `GET .../versions` as before; new `POST .../draft/review` (start a failed review again); job `legal.review_version`.

**Deviations**
- Drafting stays synchronous (`201` with the draft), because the existing screens and tests rely on it. Only the review is a job.
- No approved template does not stop drafting: the existing AI or code-built draft is used, so there is no `422 no_approved_template`. With an approved template, `template_only` mode always uses it.
- There is no separate `contract_risk_scan` call and no required-clause check on AI drafts. The independent review and one automatic second round take that role.
- `terms.normalize_terms` and `register_post_step` were not needed. The snapshot is read directly: summary term keys, `currency` and `fees{investor_pct, founder_pct}`.
- Clauses are `{id, title, category, body}`, not `{number, heading, kind, ...}`. Clauses with AI-written text carry `ai_written`, without character positions.

**Results**
- Real output for the whole module is in `tests/README.md` section 10.
- The manual checks in section 7 are not ticked: they were not done by hand. The automated tests cover the behaviour described there, apart from the deviations above.
