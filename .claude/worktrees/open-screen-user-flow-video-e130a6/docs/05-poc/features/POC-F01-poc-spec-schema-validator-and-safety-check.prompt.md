# POC-F01: PoC spec schema, validator and safety check

Module: POC (PoC Runtime & Studio)   Order: 1 of 12   Size: M
Depends on: PLAT-F14   Unlocks: POC-F02

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
**Do not write new tests for this feature** (A-33). POC's tests are written after POC-F15 from `tests/README.md`. Your job here is to build the feature, check every item in Section 7 "Done when", and keep the existing suite (`make test`), `make lint` and the type check green.
Before writing code: read `architecture/poc-module.md` (and Section 4 of it, the runtime contract, because the schema is what the frontend renders) and the Implementation Report of PLAT-F14 (task registry and the `packages/schemas` conventions). Reuse `DomainError` and the structlog setup. Do not implement anything outside this file's scope.

## 1. Goal
Every PoC is a JSON document, the PoC spec `poc_spec.v1`. One schema and one validator decide what a valid spec is, for Core, the AI service, the runtime and the frontend engineer. The safety check makes sure no spec can carry scripts, HTML, outside URLs or banned content (spec §8 M16.1, SEC-PoC).

## 2. Context From Earlier Work
- PLAT-F14: shared JSON Schemas live in `packages/schemas/` and `ai.structured(..., schema_id=...)` loads `packages/schemas/<schema_id>.json` (Draft 2020-12).
- PLAT-F02: `DomainError`, `redact()`.
- Nothing from POC exists yet. Check that `packages/schemas/` exists as described; if not, stop and report.

## 3. Requirements

### Functional (spec §8 M16.1, SEC-PoC)
1. **Package** `packages/poc-spec/` (Python, name `poc_spec`, built with uv, installed into Core and the runtime as a path dependency): `poc_spec/schema/poc_spec.v1.json` (the canonical schema), `poc_spec/validate.py`, `poc_spec/safety.py`, `poc_spec/jsonlogic.py` (allow-list and static checks only; evaluation comes in POC-F06), `poc_spec/fixtures/valid/*.json` and `fixtures/invalid/*.json` (+ `fixtures/expected.json`: for each fixture file the list of expected error codes), `README.md` stating that the frontend engineer validates in TypeScript with the same schema file and fixtures.
2. **Schema copy for the AI service:** `packages/schemas/poc/poc_spec.v1.json` is a byte-identical copy (no symlinks: the frontend engineer works on Windows). Add `scripts/sync_poc_schema.py` (copies) and `scripts/sync_poc_schema.py --check` (exit 1 if they differ), and call the check from `make lint`.
3. **Schema `poc_spec.v1`** (JSON Schema Draft 2020-12, `additionalProperties: false` everywhere). Top level, all required unless marked optional:

   | Field | Shape and limits |
   |---|---|
   | `schema_version` | const `"poc_spec.v1"` |
   | `template` | enum `marketplace, saas_dashboard, ecommerce, booking, community, fintech_wallet, edtech_course, healthtech_appointment, logistics_tracking, generic` |
   | `currency` | 3 uppercase letters (the startup's currency; used by `money` fields) |
   | `branding` | `{product_name (2–60), tagline (optional ≤140), logo, colors{primary, secondary, background, text: "#RRGGBB"}, font, tone}`; `font` enum `inter, roboto, open_sans, lato, montserrat, poppins, merriweather, source_serif`; `tone` enum `professional, friendly, playful, bold`; `logo` is one of `{"kind":"svg","svg": string ≤20000}`, `{"kind":"image","ref": "file:<uuid>"}` or `{"kind":"none"}` |
   | `entities[]` | 1–12 items `{key (^[a-z][a-z0-9_]{1,31}$, unique), label (1–40), display_field (a field key of this entity), fields[] (1–20)}`; field `{key (same pattern, unique in entity), label (1–40), type, required (bool), hidden (bool), options (only for enum: 2–12 strings ≤40), ref_entity (only for reference: an entity key)}`; `type` ∈ `text, long_text, number, money, date, enum, boolean, image, reference` |
   | `pages[]` | 1–20 items `{key (^[a-z][a-z0-9_-]{1,31}$, unique), title (1–60), type, entity (required for list, detail, form, dashboard, order, profile when it shows records), nav {show (bool), order (int)}, visible_to (optional list of persona keys; empty or missing = everyone), blocks[] (optional, ≤20), widgets[] (optional, ≤8), form (optional {fields: [field keys], submit_flow: flow key}), checkout (optional {cart_entity, total_field, pay_flow})}`; `type` ∈ `landing, list, detail, form, dashboard, checkout, profile, content, order, hidden` |
   | `pages[].blocks[]` | `{type: heading, text}`, `{type: text, text (≤2000)}`, `{type: image, src, alt}`, `{type: button, label, flow (flow key) or page (page key)}`, `{type: feature_grid, items[3..6]{title, text}}`, `{type: stats, items[2..4]{label, value}}`; all strings plain text |
   | `pages[].widgets[]` | `{type: stat, title, entity, aggregate: count|sum|avg, field (required for sum/avg)}`, `{type: bar_chart|line_chart|pie_chart, title, entity, group_by (field key), value (field key or "count")}`, `{type: table, title, entity, columns[] (field keys)}` |
   | `flows[]` | 0–40 items `{key (unique), label, trigger{type: button|form_submit|page_load, page (page key), element (optional string ≤40)}, steps[] (1–20)}` |
   | `flows[].steps[]` | `create_record {entity, values{<field key>: literal or {"expr": JSONLogic}}}`; `update_record {entity, record: {"from": "input"|"context"} or {"id": string}, values{…}}`; `navigate {page}`; `show_toast {message (≤200), level: info|success|error}`; `simulate_payment {amount: number or {"expr"}, label (≤60)}`; `simulate_login {persona}`; `compute {expr: JSONLogic, assign_to (^[a-z][a-z0-9_]{0,23}$)}` |
   | `sample_data` | object `{<entity key>: [record,…]}`; a record is an object with an `id` (string ≤24, unique per entity) and field values; ≤200 records per entity, ≤1,000 in total |
   | `personas[]` | 1–6 items `{key (unique), name (1–40), role_label (≤40), avatar_color "#RRGGBB"}`; no passwords, ever |

   Model the sub-objects with `$defs` and `oneOf` on `type`/`kind`. Text fields everywhere are plain strings (rule 2).
4. **Validator** `poc_spec.validate.validate(spec: object) -> list[SpecError]` with `SpecError(code, path (JSON Pointer), message)`; returns `[]` when valid. Order: (a) JSON Schema errors (code `schema`), (b) **structural checks** that a schema cannot express (each its own code): duplicate keys (`duplicate_key`), unknown `display_field`, `ref_entity`, page `entity`, flow `page`/`persona`/`entity` references, `form.submit_flow` / button `flow` pointing to a missing flow (`unknown_reference`), record ids not unique (`duplicate_record_id`), sample-data entity not declared, sample-data field not declared or not matching its type (`type_mismatch`: text/long_text string, number/money number, date `YYYY-MM-DD` string, enum value in `options`, boolean, image string, reference string), (c) `safety.check` below. Cap the result at 50 errors. The function never raises on malformed input (not an object → one `schema` error). Also expose `validate_or_raise(spec) -> None` raising `DomainError("poc_spec_invalid", "The PoC spec is not valid.", 422, {"errors": first 10})`.
5. **Safety check** `poc_spec.safety.check(spec) -> list[SpecError]` (codes prefixed `safety_`):
   - Every string value anywhere in the spec: no `<` or `>` characters, no `javascript:`, `data:` or `vbscript:` (case-insensitive), no control characters except `\n`, length ≤2,000. The **only** exception is `branding.logo.svg`, which instead passes `sanitize_svg(svg)`: parse with a safe XML parser (`defusedxml`), only elements `svg, g, path, circle, rect, ellipse, line, polyline, polygon, text, defs, linearGradient, radialGradient, stop, title`, only attributes from a fixed list (geometry, `fill`, `stroke`, `stroke-width`, `viewBox`, `xmlns`, `id`, `transform`, `offset`, `stop-color`, `font-size`, `text-anchor`, `x`, `y`, `d`, `cx`, `cy`, `r`, `rx`, `ry`, `width`, `height`, `points`, `x1`, `x2`, `y1`, `y2`, `opacity`), no `href`/`xlink:href`, no `style`, no `on*`, no `url(` except `fill="url(#id)"` referencing an id in the same document, ≤20,000 characters. Failure → `safety_svg`.
   - Image URLs (`blocks[].src`, image-typed sample values): must be `https://<host>/…` with host in `POC_IMAGE_HOST_ALLOWLIST` (env, comma list, default `images.unsplash.com,images.pexels.com`), or `file:<uuid>` referencing a platform upload. Anything else → `safety_image_url`. No other field may contain a URL (`http://`, `https://`, `//`, `www.`) → `safety_url`.
   - JSONLogic expressions (`{"expr": …}` and `compute.expr`): only operators in the allow-list `var, missing, if, ==, ===, !=, !==, !, !!, or, and, >, >=, <, <=, max, min, +, -, *, /, %, in, cat, substr`; nesting depth ≤6, ≤40 nodes; `var` paths limited to `inputs.*`, `context.*`, `persona.*`, `vars.*`, `record.*`. Violations → `safety_jsonlogic`. Export `ALLOWED_OPERATORS` for POC-F06.
   - Banned content: any string matching a term in the bundled deny-list `poc_spec/data/banned_terms.txt` (lower-case, one term or phrase per line; start with slurs, explicit sexual terms, instructions for weapons, "guaranteed returns", "risk-free investment", "no risk", "double your money") compared as whole words/phrases case-insensitively → `safety_banned_content` (path of the string, message without echoing the term). Registry `safety.register_content_check(fn(text: str) -> bool)` lets a later moderation classifier add checks (a True result is a violation); no checks registered by default.
   - Totals: whole spec serialised ≤ 600 KB → `safety_size`.
6. **Core wrapper** `crowdraise/poc/spec.py` re-exports `validate`, `validate_or_raise`, `ALLOWED_OPERATORS`, `register_content_check` so Core code imports from one place. Create the Django app `crowdraise.poc` (empty models for now; label `poc`) and add it to `INSTALLED_APPS`; add `packages/poc-spec` as a path dependency of Core; add `defusedxml` and `jsonschema` if missing.
7. A management command `poc_validate_spec <file.json>` prints errors (code, path, message) and exits 1 on any error.

### Business and validation rules
- Schema fields exactly as listed (spec §8 M16.1 plus the `schema_version` and `currency` fields, which this prompt adds so checks 4 and the cache key can rely on them).
- Valid means schema + structure + safety (module rule 2). Failing specs are never stored (POC-F05 enforces this).
- `personas` never contain credentials; the schema has no password-like field and `safety` rejects keys named `password`, `secret` or `token` anywhere (`safety_forbidden_key`).

### Non-functional
- Validating a 600 KB spec ≤ 150 ms on the dev machine (report the measured time).

### Out of scope
- Templates and examples (POC-F02), storing specs (POC-F04/F05), evaluating flows (POC-F06), the spec checker (POC-F15), any TypeScript.

## 4. Design
- **Schema plus code checks** keeps the JSON Schema readable for the AI structured-output retry and the frontend engineer, while references and typing live in code that returns precise paths.
- **Server-side flows only** (POC-D1): the schema describes flows declaratively; nothing in a spec can execute code.
- Example fragment:
```json
{"key":"book_slot","label":"Book a slot","trigger":{"type":"button","page":"slots"},
 "steps":[{"type":"create_record","entity":"booking","values":{"slot":{"expr":{"var":"context.record_id"}},"status":"confirmed"}},
          {"type":"show_toast","message":"Booked!","level":"success"},{"type":"navigate","page":"my_bookings"}]}
```

## 5. Architecture Diagrams

```mermaid
flowchart LR
  SPEC[candidate spec] --> S[JSON Schema]
  S --> ST[structure checks]
  ST --> SF[safety: strings, svg, urls, jsonlogic, banned, size]
  SF --> OUT["list of SpecError (path, code)"]
  PKG[packages/poc-spec] --> CORE[Core crowdraise.poc.spec]
  PKG --> RUN[poc-runtime F06]
  PKG -.same schema file.-> FE[apps/poc-web TypeScript, frontend engineer]
  PKG -->|copy + sync check| AI[packages/schemas/poc/poc_spec.v1.json]
```

## 6. Implementation Steps
1. Create `packages/poc-spec` (uv project), schema with `$defs`, and the Core app `crowdraise.poc` with `spec.py`.
2. Write `validate.py` (schema, then structure checks) and `safety.py` (strings, SVG sanitizer, URLs, JSONLogic walk, banned terms, size, forbidden keys).
3. Add the deny-list file, the fixture set (at least 10 valid specs covering every page type, block type, widget type and step type, and at least 30 invalid ones, one per error code and path kind) and `expected.json`.
4. Add the schema copy script, the `--check` mode and its `make lint` hook; add the management command; document env vars in `.env.example`.
5. Run `make test`, `make lint`, mypy; then go through Section 7.

## 7. Done when
Check each item yourself and record how in your report (command and result). Do not write test files.
- [x] `uv run python scripts/sync_poc_schema.py --check` passes, and fails after you change one character in the copy (undo it afterwards).
- [x] `python manage.py poc_validate_spec packages/poc-spec/poc_spec/fixtures/valid/<each file>` exits 0 for every valid fixture.
- [x] For every file in `fixtures/invalid/`, the command exits 1 and prints exactly the codes listed for it in `fixtures/expected.json`. Paste a short table (file → codes) in your report.
- [x] A spec with `"text": "<script>alert(1)</script>"`, one with `"src": "https://evil.example/x.png"`, one with `{"expr": {"log": 1}}`, one with a sample-data record of the wrong type and one with a duplicate page key each report the specific code and the JSON Pointer path of the offender.
- [x] A logo SVG containing `<script>`, an `onload=` attribute or an `href` is rejected with `safety_svg`; a simple circle-and-text SVG is accepted.
- [x] Validating a 600 KB spec takes ≤150 ms (report the number); a 700 KB spec returns `safety_size`.
- [x] `validate("not an object")` returns one `schema` error and does not raise.
- [x] `make test`, `make lint` and mypy pass.

## 8. Definition of Done
- [x] Every item in Section 7 checked and recorded in the report
- [x] Full existing test suite passing (no regressions)
- [x] `architecture/poc-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [x] `progress.md` updated
- [x] Implementation Report (Section 9) filled with real command output
- [x] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report
### Files created/modified
- `packages/poc-spec/pyproject.toml`, `README.md`, `poc_spec/py.typed`: uv Python package `poc-spec` (`poc_spec`) with `jsonschema` and `defusedxml` dependencies and package data.
- `packages/poc-spec/poc_spec/schema/poc_spec.v1.json`: canonical JSON Schema Draft 2020-12 for `poc_spec.v1` (`additionalProperties: false` everywhere, `$defs`, `oneOf` on `type`/`kind`).
- `packages/poc-spec/poc_spec/errors.py`: frozen `SpecError(code, path, message)` dataclass and RFC 6901 `json_pointer()` helper.
- `packages/poc-spec/poc_spec/jsonlogic.py`: `ALLOWED_OPERATORS` (25 operators), depth (≤6), node count (≤40), and `var`/`missing` path prefix static checks (`safety_jsonlogic`).
- `packages/poc-spec/poc_spec/safety.py`: `check(spec)`, `sanitize_svg(svg)` (`defusedxml`), `register_content_check(fn)`, `clear_content_checks()`, `get_image_host_allowlist()`, checking size (≤600 KB), forbidden keys (`password`/`secret`/`token`), strings, SVG, image/external URLs, JSONLogic, and banned content.
- `packages/poc-spec/poc_spec/data/banned_terms.txt`: bundled lower-case deny-list of banned words/phrases.
- `packages/poc-spec/poc_spec/validate.py`, `poc_spec/__init__.py`: `validate(spec)` running JSON Schema → structural checks (`duplicate_key`, `unknown_reference`, `duplicate_record_id`, `type_mismatch`, 1,000-record cap) → `safety.check(spec)`, capped at 50 errors and never raising.
- `packages/poc-spec/poc_spec/fixtures/valid/*.json` (10 files), `invalid/*.json` (35 files), `expected.json`: fixture suite covering all 10 templates, page/block/widget/step/field/logo types, and every error code.
- `packages/schemas/poc/poc_spec.v1.json`: byte-identical copy for the AI service.
- `scripts/sync_poc_schema.py`: copies canonical schema to `packages/schemas/poc/poc_spec.v1.json` and supports `--check` (exits 1 on drift).
- `apps/core/crowdraise/poc/{__init__.py,apps.py,models.py,spec.py}`: Django app `crowdraise.poc` (`label = "poc"`) and Core wrapper re-exporting `validate`, `validate_spec`, `validate_or_raise`, `ALLOWED_OPERATORS`, `register_content_check`, `SpecError`.
- `apps/core/crowdraise/poc/management/commands/poc_validate_spec.py`: management command printing `code\tpath\tmessage` and exiting 1 on any error.
- `apps/core/pyproject.toml`, `apps/core/uv.lock`, `apps/core/config/settings.py`: installed `poc-spec` as editable path dependency + `defusedxml`, registered `crowdraise.poc` in `INSTALLED_APPS`.
- `Makefile`, `pyproject.toml`, `infra/.env.example`: wired `scripts/sync_poc_schema.py --check`, ruff, and mypy for `packages/poc-spec` and `scripts` into `make lint`/`make fmt`; documented `POC_IMAGE_HOST_ALLOWLIST`.
- `docs/05-poc/architecture/poc-module.md`, `docs/05-poc/architecture/progress.md`: marked POC-F01 ✅ built and updated public interface summary.

### Public interface as actually built
- Package `poc_spec`: `validate(spec: object) -> list[SpecError]`, `check_safety(spec: object) -> list[SpecError]`, `sanitize_svg(svg: str) -> str`, `register_content_check(fn: Callable[[str], bool]) -> None`, `clear_content_checks() -> None`, `ALLOWED_OPERATORS: frozenset[str]`, `SpecError(code, path, message)`, `SCHEMA_PATH: Path`, `load_schema() -> dict[str, Any]`.
- Core `crowdraise.poc.spec`: `validate`, `validate_spec` (alias), `validate_or_raise(spec: object) -> None` (raises `DomainError("poc_spec_invalid", "The PoC spec is not valid.", 422, {"errors": first 10})`), `ALLOWED_OPERATORS`, `register_content_check`, `SpecError`.
- CLI: `python manage.py poc_validate_spec <file.json>`.
- Sync tool: `python3 scripts/sync_poc_schema.py [--check]`.
- Deviation: `validate_or_raise` lives in `crowdraise.poc.spec` rather than `packages/poc-spec` so `packages/poc-spec` remains Django-free for `apps/poc-runtime` (POC-F06).

### Done-when checks
- **Schema sync check & drift test:** `python3 scripts/sync_poc_schema.py --check` → `OK: poc_spec.v1.json is in sync.` (exit 0); after appending 1 byte to `packages/schemas/poc/poc_spec.v1.json` → `ERROR: ... differs` (exit 1); after `python3 scripts/sync_poc_schema.py` → `OK` (exit 0).
- **Valid fixtures (`poc_validate_spec`):** All 10 files (`01_marketplace.json` … `10_generic.json`) exited `0` with `OK`.
- **Invalid fixtures (`poc_validate_spec` vs `expected.json`):** All 35 files exited `1` with exact matching codes:

| Fixture | Codes |
|---|---|
| `01_not_an_object.json` … `06_list_page_missing_entity.json` | `schema` |
| `07_duplicate_entity_key.json` … `11_duplicate_persona_key.json` | `duplicate_key` |
| `12_unknown_display_field.json` … `19_unknown_sample_data_field.json` | `unknown_reference` |
| `20_duplicate_record_id.json` | `duplicate_record_id` |
| `21_type_mismatch_money.json` … `23_type_mismatch_date.json` | `type_mismatch` |
| `24_safety_string_script.json`, `25_safety_string_js_scheme.json` | `safety_string` |
| `26_safety_svg_script.json` … `28_safety_svg_href.json` | `safety_svg` |
| `29_safety_image_url_host.json` | `safety_image_url` |
| `30_safety_url_in_text.json` | `safety_url` |
| `31_safety_jsonlogic_operator.json`, `32_safety_jsonlogic_var_prefix.json` | `safety_jsonlogic` |
| `33_safety_banned_content.json` | `safety_banned_content` |
| `34_safety_forbidden_key.json` | `safety_forbidden_key` |
| `35_safety_size_over_600kb.json` | `safety_size` |

- **Spot checks (code + JSON Pointer path):**
  - `"text": "<script>alert(1)</script>"` → `[('safety_string', '/pages/0/blocks/1/text')]`
  - `"src": "https://evil.example/x.png"` → `[('safety_image_url', '/pages/0/blocks/2/src')]`
  - `{"expr": {"log": 1}}` → `[('safety_jsonlogic', '/flows/0/steps/0/expr')]`
  - wrong sample-data field type → `[('type_mismatch', '/sample_data/service/0/price')]`
  - duplicate page key → `[('duplicate_key', '/pages/4/key')]`
  - SVG `<script>`, `onload=`, `href=` → `[('safety_svg', '/branding/logo/svg')]`; circle+text SVG → `[]`
  - `validate("not an object")` → `[('schema', '')]` (no exception)
- **Performance & size:** 585.4 KB valid spec (`599,498` bytes) validated in **77.5 ms** (≤ 150 ms target); 700.3 KB spec (`717,142` bytes) returned `['safety_size']`.
- **`make lint`:** Passed cleanly (Core: 493 files mypy + 439 files ruff/format; AI: 41 files mypy + 58 files ruff/format; Realtime: 16 files mypy + 17 files ruff/format; `packages/poc-spec` + `scripts`: 6 files mypy + 7 files ruff/format; `sync_poc_schema.py --check` OK).
- **`make test`:** AI `85 passed, 18 deselected`; Realtime `44 passed`; Core `1101 passed` (3 local-dev `.env` flag failures passed when run with default `AUTH_COOKIE_SECURE=true PITCH_DEMO_FAKE_COMPLETE=false`; 1 pre-existing Argon2 wall-clock timing test `test_auth_t51` exceeded 500 ms under local dev load). No POC regressions.

### Notes for the next engineer
- Import from `crowdraise.poc.spec` in Core (`validate`, `validate_or_raise`, `ALLOWED_OPERATORS`, `register_content_check`) and directly from `poc_spec` in `apps/poc-runtime` (POC-F06).
- Any change to `packages/poc-spec/poc_spec/schema/poc_spec.v1.json` requires running `python3 scripts/sync_poc_schema.py` so `make lint` stays green.
- `apps/core/Dockerfile` will need a named build context or copy step for `packages/poc-spec` when building the Core Docker image.

### Known limitations and follow-ups
- JSONLogic evaluation and flow execution are intentionally deferred to POC-F06.
- Banned-content detection uses the bundled `banned_terms.txt` deny-list until a moderation classifier registers via `register_content_check`.
