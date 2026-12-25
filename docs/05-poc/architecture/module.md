# Module 05 POC: PoC Runtime & Studio

Build order: **05** of 19  ·  Code: `POC`  ·  Features: 15  ·  Spec source: M16 (FR3.1.4 as redesigned; BO-2; LI-2 / CON-5 [X]; COST-1; SEC-PoC; PER-4; D-19–D-22; §1.10 #6); M16.2 template fields, M16.11 spec checker, Appendix E [QA]

Status: feature prompt files generated (Phase 2 and 3). 3 feature(s) marked (FE) are built by the frontend engineer from the frontend spec and get no Implementer prompt file; the backend features provide every API they need.

## 1. Purpose

Give every pitch a clickable, working proof of concept without a backend per startup: the AI writes a small structured PoC spec (`poc_spec.v1`) from the project context, one shared PoC runtime (a generic React renderer plus a small runtime API) renders any valid spec on a separate origin with a throwaway per-visitor sandbox, and the founder and their team edit it in a studio (free visual edits, patch-only AI chat edits, versions, undo, rollback, publish), within quotas and the global AI budget.

## 2. Scope

- PoC spec schema `poc_spec.v1`, JSON Schema validation and the safety check (§8 M16.1).
- Product-type templates (`marketplace`, `saas_dashboard`, `ecommerce`, `booking`, `community`, `fintech_wallet`, `edtech_course`, `healthtech_appointment`, `logistics_tracking`, `generic`) (§8 M16.2).
- Spec generation with the small model and a content-hash cache (§8 M16.3, COST-1).
- Immutable spec versions with undo and rollback (§8 M16.5).
- Startup team members (owner, editors) (§8 M16.9).
- Shared runtime: `apps/poc-runtime` FastAPI service with published snapshots and per-visitor Redis sandboxes; generic frontend `apps/poc-web` on the PoC origin with CSP, demo banner, persona switcher and Reset demo (§8 M16.4, SEC-PoC).
- Visual edits (no AI call) and chat edits that return only a JSON Patch (RFC 6902) with preview and accept/reject (§8 M16.5).
- Publish, unpublish, takedown hook, expiry with warning and restore (§8 M16.6, D-21).
- Quotas and usage metering; credit slot left for MKT; pilot hard limits while `CHARGING_ENABLED=false` (§8 M16.8, D-20, COST-2).
- Upgrade tier (real generated code in ephemeral containers) behind `UPGRADE_TIER_ENABLED` (default off, D-19), gated by Admin approval in the pilot (D-22).
- Web PoC Studio, team members screen and the PoC embed on the pitch page.
- Gold example specs (2–3 per template, 25 total) and the spec checker (M16.11, Appendix E).

### Not in scope

- Admin review of PoC upgrade requests and PoC takedown decisions (ADMN-F12 uses `poc.takedown` and the upgrade request records).
- Selling credits (MKT-F06 registers a `CreditSpender`; until then and while charging is off, credit-priced actions are blocked).
- Real payments, real login, outbound email or network calls from any PoC (LI-2 / CON-5 intent).

## 3. Dependencies

| Module | What this module uses from it |
|---|---|
| 01 PLAT (Platform Foundation) | jobs, files, LLM gateway, quotas, AI budget, settings, audit, notifications, web shell |
| 02 AUTH (Authentication & Authorization) | permissions |
| 03 ONBD (Profile Onboarding & User Verification) | active founder and eligible users for team invites |
| 04 PITCH (Startup Pitch & Documents) | startup, project context, `pitch.completed`, pitch detail page |

Used by: MKT, ADMN

## 4. User stories

- As a founder, when my pitch is complete I get a working demo of my product at a public link without writing code.
- As a founder, I change texts, colours, logo, sample data and page order myself without spending AI quota.
- As a founder, I describe a change in chat, see a preview of exactly what will change, and accept or reject it.
- As a founder, I undo an edit or roll back to any earlier version, and only I publish.
- As a founder, I invite my co-founders as editors.
- As an investor or any visitor, I click through the demo, try its flows on sample data, and reset it; nothing I do affects anyone else.
- As a founder, I see how much of my AI quota is left.

## 5. Features

Ordered so each feature depends only on earlier features (in this module or in earlier modules).

| # | ID | Feature | Size | Depends on | Spec |
|---|---|---|---|---|---|
| 1 | POC-F01 | PoC spec schema, validator and safety check | M | PLAT-F14 | §8 M16.1 |
| 2 | POC-F02 | Product-type templates | S | POC-F01 | §8 M16.2 |
| 3 | POC-F03 | Startup team members | S | PITCH-F01, ONBD-F07 | §8 M16.9 |
| 4 | POC-F04 | Spec generation with cache | M | POC-F02, POC-F03, PITCH-F03, PLAT-F08, PLAT-F21 | §8 M16.3, COST-1 |
| 5 | POC-F05 | Versions, undo and rollback | S | POC-F04 | §8 M16.5 |
| 6 | POC-F06 | Runtime API and per-visitor sandbox | L | POC-F05, PLAT-F13 | §8 M16.4, SEC-PoC |
| 7 | POC-F07 | Web generic PoC runtime renderer (FE) | L | POC-F06 | §8 M16.4 |
| 8 | POC-F08 | Visual edits | M | POC-F05 | §8 M16.5.1 |
| 9 | POC-F09 | Patch-only AI chat edits | M | POC-F08, POC-F06 | §8 M16.5.2, D-20 |
| 10 | POC-F10 | Publish, unpublish, takedown and expiry | M | POC-F09 | §8 M16.6, D-21 |
| 11 | POC-F11 | Quotas, usage meter and credit slot | S | POC-F09 | §8 M16.8, COST-1, COST-2 |
| 12 | POC-F12 | Upgrade tier behind a flag | L | POC-F10, POC-F11 | §8 M16.7, D-19, D-22 |
| 13 | POC-F13 | Web PoC Studio (FE) | L | POC-F12, PITCH-F10 | §12 PoC Studio |
| 14 | POC-F14 | Web team members and pitch-page embed (FE) | S | POC-F13, PITCH-F11 | §8 M16.9–16.10, §12 |
| 15 | POC-F15 | PoC spec checker and fit check | M | POC-F12 | §8 M16.11, Appendix E (spec checker) |

### POC-F01: PoC spec schema, validator and safety check  (M)

- **Description:** Define `poc_spec.v1` as a JSON Schema shared by Core, the AI service and the runtime (package `packages/poc-spec`), plus the safety check and a JSONLogic operator allow-list.
- **Inputs:** A candidate spec (JSON).
- **Outputs:** `validate(spec) -> list[Error]` in Python; schema file `poc_spec.v1.json` (the frontend engineer validates in TypeScript with the same file).
- **Key rules:**
  - Schema fields exactly as spec §8 M16.1 (branding, template, entities, pages, flows, sample_data, personas).
  - Safety rules per module rules; a shared fixture set of valid and invalid specs is published in `packages/poc-spec/fixtures/` so the frontend engineer can check the TypeScript validator against the same results.
- **Depends on:** PLAT-F14  ·  **Unlocks:** POC-F02
- **Spec:** §8 M16.1
- **Prompt file (Phase 2):** `features/POC-F01-poc-spec-schema-validator-and-safety-check.prompt.md`

### POC-F02: Product-type templates  (S)

- **Description:** Ten template default specs seeded as `PocTemplate` rows, each valid against the schema, and a selector that picks a template from the context's industry and revenue model.
- **Inputs:** Template JSON files; project context.
- **Outputs:** `PocTemplate` rows; `templates.pick(context) -> key` (fallback `generic`).
- **Key rules:**
  - Every template has ≥3 pages, ≥1 entity with sample data and ≥1 flow.
  - Seed is idempotent by (key, version).
  - Each template declares `required_pages`, `required_flows`, `min_records`, `required_personas` and ships 2–3 gold example specs; the generation prompt includes the template default and 1 gold example of the same type (2 if the budget allows).
- **Depends on:** POC-F01  ·  **Unlocks:** POC-F04
- **Spec:** §8 M16.2
- **Prompt file (Phase 2):** `features/POC-F02-product-type-templates.prompt.md`

### POC-F03: Startup team members  (S)

- **Description:** `StartupMember` with owner backfill, invite of registered active users as editors by email, removal, and the `startups.is_team_member(user, startup)` check.
- **Inputs:** `POST /startups/{id}/members {email}`, `DELETE /startups/{id}/members/{user_id}`.
- **Outputs:** Member list; notification to the invited user.
- **Key rules:**
  - Owner only; max 10 editors (A); inviting an unknown email returns the same 202 as success (no enumeration) and sends nothing.
  - Editors gain studio access only; they never edit the startup record or pitch.
- **Depends on:** PITCH-F01, ONBD-F07  ·  **Unlocks:** POC-F04
- **Spec:** §8 M16.9
- **Prompt file (Phase 2):** `features/POC-F03-startup-team-members.prompt.md`

### POC-F04: Spec generation with cache  (M)

- **Description:** `PocSite` creation, generation job calling the AI service task `poc_spec_generate`, cache-key lookup, validation with one retry, version 1 creation, quotas and AI budget checks.
- **Inputs:** `pitch.completed` (first time) or `POST /startups/{id}/poc`.
- **Outputs:** `{job_id}`; `PocSpecVersion` with `edit_source` `ai_generate` or `cache_hit`; events `poc.spec_generated` / `poc.cache_hit`.
- **Key rules:**
  - Cache, quota, budget and validation rules per module rules.
  - Usage counters increment only on a real AI call.
- **Depends on:** POC-F02, POC-F03, PITCH-F03, PLAT-F08, PLAT-F21  ·  **Unlocks:** POC-F05
- **Spec:** §8 M16.3, COST-1
- **Prompt file (Phase 2):** `features/POC-F04-spec-generation-with-cache.prompt.md`

### POC-F05: Versions, undo and rollback  (S)

- **Description:** Version list and read endpoints, undo, and the version-creation service every edit path uses.
- **Inputs:** `GET /pocs/{poc_id}/versions`, `POST /pocs/{poc_id}/undo`.
- **Outputs:** New version rows; `poc.version_created`.
- **Key rules:**
  - `versions.create(poc, spec, source, parent, actor, patch=None)` validates before insert; versions are never updated or deleted except by expiry purge.
- **Depends on:** POC-F04  ·  **Unlocks:** POC-F06, POC-F08
- **Spec:** §8 M16.5
- **Prompt file (Phase 2):** `features/POC-F05-versions-undo-and-rollback.prompt.md`

### POC-F06: Runtime API and per-visitor sandbox  (L)

- **Description:** New FastAPI service `apps/poc-runtime`: snapshot fetch and cache, sandbox CRUD over a copy of sample data in Redis, server-side flow execution with the shared flow engine, reset, rate limits, CSP, draft preview links and the internal refresh endpoint.
- **Inputs:** Published snapshots in S3; visitor requests.
- **Outputs:** Runtime API per module interface.
- **Key rules:**
  - Runtime rules per module rules; sandbox writes validated against the entity field types.
  - Docker image and Compose service added; health endpoint `/health`.
- **Depends on:** POC-F05, PLAT-F13  ·  **Unlocks:** POC-F07, POC-F09
- **Spec:** §8 M16.4, SEC-PoC
- **Prompt file (Phase 2):** `features/POC-F06-runtime-api-and-per-visitor-sandbox.prompt.md`

### POC-F07: Web generic PoC runtime renderer (FE)  (L)

- **Description:** New Vite app `apps/poc-web` served from the PoC origin that renders any valid spec: navigation, page types (landing, list, detail, form, dashboard with Recharts, checkout, profile, content, order), flows, personas, demo banner and Reset demo.
- **Inputs:** `GET /api/{poc_id}/spec`, sandbox API.
- **Outputs:** Rendered demo at `{POC_BASE_URL}/{poc_id}`; `?preview_token=` mode for draft previews.
- **Key rules:**
  - Preview mode loads a draft version through a 10-minute signed preview token issued by Core to team members; previews are never cached publicly. Built by the frontend engineer against the runtime API contract in `modules/05-poc/architecture/poc-module.md` (Abbas, 2026-12-02).
  - Theme from `branding`; fonts only from the fixed list; no external requests.
- **Depends on:** POC-F06  ·  **Unlocks:** —
- **Spec:** §8 M16.4
- **Owner:** frontend engineer (frontend spec). No Implementer prompt file.

### POC-F08: Visual edits  (M)

- **Description:** Endpoint applying a client-built JSON Patch limited to visual paths (texts, labels, colours, logo, sample data, order and visibility of pages and fields) to the latest draft, with no AI call.
- **Inputs:** `POST /pocs/{poc_id}/edits/visual {patch, base_version}`.
- **Outputs:** New version (`edit_source=visual`).
- **Key rules:**
  - Allowed path prefixes listed in `poc/visual_paths.py`; any other path → `422 path_not_allowed`.
  - Stale base → `409 stale_base_version`.
- **Depends on:** POC-F05  ·  **Unlocks:** POC-F09
- **Spec:** §8 M16.5.1
- **Prompt file (Phase 2):** `features/POC-F08-visual-edits.prompt.md`

### POC-F09: Patch-only AI chat edits  (M)

- **Description:** Chat edit flow: AI task `poc_chat_patch` returns a JSON Patch, Core validates and stores a preview with diff and preview URL, the user accepts or rejects.
- **Inputs:** `POST /pocs/{poc_id}/edits/chat`, `.../accept|reject`.
- **Outputs:** `PocChatEdit`; on accept a new version (`edit_source=chat_patch`); events `poc.edit_previewed/accepted/rejected`.
- **Key rules:**
  - Quota, credit slot and budget rules per module rules.
  - Accept by an editor notifies the owner (`poc.edit_accepted`).
- **Depends on:** POC-F08, POC-F06  ·  **Unlocks:** POC-F10, POC-F11
- **Spec:** §8 M16.5.2, D-20
- **Prompt file (Phase 2):** `features/POC-F09-patch-only-ai-chat-edits.prompt.md`

### POC-F10: Publish, unpublish, takedown and expiry  (M)

- **Description:** Publish any version as the single live one, unpublish, the takedown service, expiry warnings and purge, and restore.
- **Inputs:** Publish/unpublish/restore endpoints; daily beat task.
- **Outputs:** Snapshot pushed to runtime; `startup.live_demo_url`; events `poc.live`, `poc.unpublished`, `poc.expiring`, `poc.expired`, `poc.restored`.
- **Key rules:**
  - Publishing and takedown rules per module rules; publish is owner only and refused while `taken_down` (`409 poc_taken_down`).
  - Views counted by the runtime (`last_viewed_at`, batched every 5 min).
- **Depends on:** POC-F09  ·  **Unlocks:** POC-F12, ADMN-F04
- **Spec:** §8 M16.6, D-21
- **Prompt file (Phase 2):** `features/POC-F10-publish-unpublish-takedown-and-expiry.prompt.md`

### POC-F11: Quotas, usage meter and credit slot  (S)

- **Description:** `PocUsage` counters, the quota service used by F04 and F09, the `CreditSpender` registry (empty until MKT), and the usage endpoint data for the studio meter.
- **Inputs:** Generation and edit attempts.
- **Outputs:** `quotas.check_and_consume(user, poc, kind)`; usage in `GET /startups/{id}/poc`.
- **Key rules:**
  - Pilot: with `CHARGING_ENABLED=false` no credit is ever spent and limits are hard.
  - `429` responses emit `poc.quota_exceeded` (in-app).
- **Depends on:** POC-F09  ·  **Unlocks:** POC-F12, MKT-F06
- **Spec:** §8 M16.8, COST-1, COST-2
- **Prompt file (Phase 2):** `features/POC-F11-quotas-usage-meter-and-credit-slot.prompt.md`

### POC-F12: Upgrade tier behind a flag  (L)

- **Description:** Upgrade request records and gate, codegen task, `PocContainerProvider` interface with a fake, build/run/scale-to-zero/expiry lifecycle, and the `/custom/` route in the runtime — all off unless `UPGRADE_TIER_ENABLED=true`.
- **Inputs:** `POST /pocs/{poc_id}/upgrade`; Admin decision through `poc.decide_upgrade` (ADMN-F12).
- **Outputs:** `PocUpgrade` lifecycle; events `poc.upgrade_*`.
- **Key rules:**
  - Flag, limits and isolation per module rules; tests run with the flag on and the fake provider.
  - No real container platform adapter is built now (A-03).
- **Depends on:** POC-F10, POC-F11  ·  **Unlocks:** POC-F13, POC-F15, ADMN-F12
- **Spec:** §8 M16.7, D-19, D-22
- **Prompt file (Phase 2):** `features/POC-F12-upgrade-tier-behind-a-flag.prompt.md`

### POC-F13: Web PoC Studio (FE)  (L)

- **Description:** Studio at `/startups/:id/poc`: live preview iframe, visual edit mode (inline text, colour pickers, logo upload, sample data table, drag to reorder, show/hide), chat edit panel with patch diff and accept/reject, version history with undo and rollback, publish/unpublish, usage and quota meter, upgrade request (hidden when the flag is off).
- **Inputs:** POC APIs.
- **Outputs:** Route `/startups/:id/poc`.
- **Key rules:**
  - Shows the AI-generated label and the demo-only notice.
  - Unsaved visual edits are kept per tab in session storage until saved or discarded.
- **Depends on:** POC-F12, PITCH-F10  ·  **Unlocks:** POC-F14
- **Spec:** §12 PoC Studio
- **Owner:** frontend engineer (frontend spec). No Implementer prompt file.

### POC-F14: Web team members and pitch-page embed (FE)  (S)

- **Description:** Team members screen (invite, remove) and the PoC embed on the investor pitch page: sandboxed iframe of the live URL plus "Open in new tab", hidden when there is no live version.
- **Inputs:** Members API; `poc_url` from the public pitch API.
- **Outputs:** Route `/startups/:id/team`; PoC tab on `/startups/:id/view`.
- **Key rules:**
  - iframe `sandbox="allow-scripts allow-forms"` without `allow-same-origin`.
  - Editors see the Studio link on their dashboard.
- **Depends on:** POC-F13, PITCH-F11  ·  **Unlocks:** ADMN-F20
- **Spec:** §8 M16.9–16.10, §12
- **Owner:** frontend engineer (frontend spec). No Implementer prompt file.

### POC-F15: PoC spec checker and fit check  (M)

- **Description:** Code checks 1–8 using the shared flow engine, the small-model fit check, `check_report` storage, hard/soft failure handling, the "Fix before publishing" list and acknowledgement in the Studio, and checks on edit previews.
- **Inputs:** Candidate spec versions and edit previews.
- **Outputs:** `PocSpecVersion.check_report`; publish requires acknowledgement of soft failures.
- **Key rules:**
  - Rules per module rules; the flow engine is the same package the runtime uses (no second implementation).
  - Fit check is budget class `reducible`.
- **Depends on:** POC-F12  ·  **Unlocks:** —
- **Spec:** §8 M16.11, Appendix E (spec checker)
- **Prompt file (Phase 2):** `features/POC-F15-poc-spec-checker-and-fit-check.prompt.md`

## 6. Data entities

| Entity | Fields | Notes |
|---|---|---|
| PocSite | id, startup, poc_id (10-char public id, unique), template, live_version nullable, status {generating, draft, live, unpublished, taken_down, expired}, tier {default, upgrade}, last_viewed_at, last_edited_at, expires_at, public_url, takedown_reason | §7; one per startup (A). |
| PocSpecVersion | id, poc, version:int, parent_version nullable, spec:jsonb (`poc_spec.v1`), edit_source {ai_generate, cache_hit, visual, chat_patch, undo, rollback, upgrade}, patch:jsonb nullable, cache_key, created_by, ai_model, ai_prompt_version, ai_generated:bool, created_at, check_report:jsonb | Immutable; unique (poc, version). |
| PocChatEdit | id, poc, base_version, instruction (≤1,000), patch:jsonb, diff:jsonb, status {previewed, accepted, rejected, invalid, expired}, charged_credit:bool, created_by, created_at | Preview expires after 30 min (A). |
| PocTemplate | key, product_type, default_spec:jsonb, version, required_pages[], required_flows[], min_records{entity: n}, required_personas[] | Seeded from `apps/core/crowdraise/poc/templates/*.json`. |
| PocUpgrade | id, poc, requested_by, gate {credit, admin_approval}, status {requested, approved, rejected, building, running, scaled_to_zero, expired, failed}, container_ref, expires_at, renewed:bool, decided_by, decision_reason | Only when `UPGRADE_TIER_ENABLED`. |
| PocUsage | id, user, poc nullable, period (YYYY-MM or YYYY-MM-DD for daily generations), spec_generations, ai_edits, credits_spent | Counters updated in the same transaction as the action. |
| StartupMember | id, startup, user, role {owner, editor}, invited_by, created_at | Owner row created for every startup (backfill). |

### Relationships

```mermaid
erDiagram
  STARTUP ||--o| POC_SITE : "has"
  STARTUP ||--o{ STARTUP_MEMBER : "team"
  POC_SITE ||--o{ POC_SPEC_VERSION : "versions"
  POC_SITE ||--o{ POC_CHAT_EDIT : "edits"
  POC_SITE ||--o{ POC_UPGRADE : "upgrades"
  POC_TEMPLATE ||--o{ POC_SITE : "starts from"
  USER ||--o{ POC_USAGE : "meters"
```

## 7. Business rules

1. Access: owner and editors (StartupMember) can read drafts, preview and edit; only the owner publishes, unpublishes, deletes members or requests an upgrade; anyone with the link sees only the live version. Non-team users calling studio endpoints → 404.
2. Spec validation: JSON Schema `poc_spec.v1` plus the safety check: image URLs only from `POC_IMAGE_HOST_ALLOWLIST` or platform-hosted uploads; no `<`, `javascript:` or `data:` except allowed SVG logo data; text fields plain text ≤2,000 chars; `sample_data` ≤200 records per entity and ≤1,000 in total; JSONLogic expressions only from the allowed operator set; banned-content check via the moderation classifier. Failure → one AI retry with the errors, then the job is `failed` and a `system` content report is filed through `reports.file_system_report` once ADMN exists (no-op before).
3. Generation: task `poc_spec_generate` (default `claude-haiku-5-5`, `AI_MODEL_POC_SPEC`), token budget ≤30k; cache key `sha256(context.source_hash + template_id + prompt_version + schema_version)`; a hit creates a version with `edit_source=cache_hit` and no AI call. Triggered on `pitch.completed` (first time only) and by `POST /startups/{id}/poc`.
4. Chat edits: task `poc_chat_patch` (small model), token budget ≤6k; output is only a JSON Patch against `base_version`; applied in memory, re-validated; invalid → `PocChatEdit.status=invalid` with errors and no version. Accept creates a version only if `base_version` is still the latest draft (`409 stale_base_version`).
5. Every accepted change (visual, chat, regenerate, undo, rollback) creates a new immutable version with `parent_version`. Undo creates a copy of the parent. Rollback publishes any earlier version.
6. Quotas checked before any AI call: 5 spec generations per user per day, 20 AI edits per PoC per calendar month (D-20), then `429 poc_quota_exceeded` with `details{limit, resets_at}` unless a `CreditSpender` is registered and `CHARGING_ENABLED=true`, in which case 1 credit is spent. Cache hits and visual edits never count.
7. AI budget: `poc_spec_generate` and `poc_chat_patch` are budget class `reducible`; at `degrade_1` only cache hits are served and chat edits return `503 ai_paused`; visual edits, the runtime and sandboxes never depend on the budget (COST-2).
8. Publishing: exactly one live version per PoC; publish writes the snapshot to S3 `poc-snapshots/{poc_id}/live.json` and notifies the runtime (`POST /internal/snapshots/{poc_id}/refresh`, service JWT) in one step after commit; sets `startup.live_demo_url`; emits `poc.live`. Unpublish removes the snapshot and the runtime shows "This demo is not available".
9. Takedown: `poc.takedown(poc, actor, reason)` unpublishes, sets `taken_down` and blocks republish until `poc.clear_takedown` (used by ADMN).
10. Runtime: `apps/poc-runtime` reads only published snapshots (S3 + Redis cache), never the Core DB. Sandbox data in Redis under `poc:{poc_id}:visitor:{session}` with TTL 24 h and at most 500 changed records (`409 sandbox_full`, Reset demo offered). Visitor session id is a random cookie scoped to the PoC origin; no other cookies or storage. Per-IP rate limit 120 req/min.
11. PoC origin `POC_BASE_URL` (default `https://poc.crowdraise.app`) is separate from the main app. CSP: `default-src 'self'; connect-src 'self'; form-action 'self'; img-src 'self' <allow-listed hosts>; frame-ancestors <WEB_ORIGIN>`. Every page shows the banner "Demo — not a real product"; flows `simulate_payment` and `simulate_login` never call anything outside the sandbox.
12. Expiry (D-21): never-published drafts deleted after 90 days without edits; a published PoC whose startup is not `published|funded` expires after 180 days without views or edits; `poc.expiring` 7 days before; restore from the latest version within 30 days.
13. Upgrade tier: all endpoints return `403 feature_disabled` while `UPGRADE_TIER_ENABLED=false` (default, D-19). When on: owner only; 1 active per startup, 3 per user per month; gate = Admin approval (always in the pilot) or 1 upgrade credit when charging is on; task `poc_upgrade_codegen` (`claude-opus-5-5`); build and run through `PocContainerProvider` (fake now) with 0.5 vCPU, 512 MB, no secrets, no outbound network, scale to zero, 7-day lifetime renewable once; served at `{POC_BASE_URL}/{poc_id}/custom/`; on expiry the default tier is shown again.
14. Every spec version and chat edit made by AI is labelled AI-generated (LI-7); the studio shows the label.
15. Spec checker (after schema and safety validation): every page reachable; pages bound to entities with enough sample records; typed and resolvable records; no placeholder data; every flow run by the runtime flow engine on a copy of sample data; every `required_flows` journey completes; forms have submit flows; contrast ≥4.5:1; plus one small-model fit check (skipped when the AI budget is degraded). Hard failures join the single retry then fail the job; soft failures create the draft with a "Fix before publishing" list and the owner may publish after acknowledging. Checks 1–8 also run on every visual and chat edit preview.

## 8. Draft public interface

Routes are under `/api/v1` unless they start with `/health`, `/internal`, `/ws` or `/v1` (AI service). Conventions are in `02-implementer-instructions.md`.

- `POST /startups/{id}/poc` (generate or cache hit → `{job_id}`), `GET /startups/{id}/poc` (PoC, live version, drafts, usage)
- `GET /pocs/{poc_id}/versions`, `GET /pocs/{poc_id}/versions/{v}`
- `POST /pocs/{poc_id}/edits/visual {patch, base_version}` → new version
- `POST /pocs/{poc_id}/edits/chat {instruction, base_version}` → `{preview_id, patch, diff, preview_url}`; `POST /pocs/{poc_id}/edits/chat/{preview_id}/accept|reject`
- `POST /pocs/{poc_id}/undo`, `POST /pocs/{poc_id}/versions/{v}/publish`, `DELETE /pocs/{poc_id}/live`, `POST /pocs/{poc_id}/restore`
- `POST /pocs/{poc_id}/preview-link {version | preview_id}` → `{url, expires_at}` (team members only)
- `POST /pocs/{poc_id}/upgrade`, `GET /pocs/{poc_id}/upgrade`
- `GET/POST /startups/{id}/members`, `DELETE /startups/{id}/members/{user_id}`
- Runtime (PoC origin, public): `GET /{poc_id}` (frontend), `GET /api/{poc_id}/spec`, `GET/POST/PATCH /api/{poc_id}/sandbox/{entity}`, `POST /api/{poc_id}/sandbox/reset`, `POST /api/{poc_id}/flows/{flow_key}/run`; internal `POST /internal/snapshots/{poc_id}/refresh`
- Python: `poc.takedown(...)`, `poc.clear_takedown(...)`, `poc.register_credit_spender(fn)`, `poc.list_upgrade_requests(status)`, `poc.decide_upgrade(upgrade, decision, actor, reason)`
- Events: `poc.spec_generated`, `poc.cache_hit`, `poc.version_created`, `poc.edit_previewed`, `poc.edit_accepted`, `poc.edit_rejected`, `poc.live`, `poc.unpublished`, `poc.expiring`, `poc.expired`, `poc.restored`, `poc.upgrade_requested`, `poc.upgrade_approved`, `poc.upgrade_rejected`, `poc.upgrade_started`, `poc.upgrade_expired`, `poc.quota_exceeded`

## 9. Acceptance criteria

- [ ] A completed pitch produces a valid PoC spec, and the shared runtime renders a clickable demo at `{POC_BASE_URL}/<poc_id>` with working flows on sample data.
- [ ] Regenerating from unchanged pitch content is a cache hit with no AI call (asserted with `FakeLLM` call count).
- [ ] Two visitors' sandbox changes are invisible to each other and to the published spec; Reset demo restores sample data.
- [ ] A visual edit makes no AI call and creates a version; a chat edit returns a patch and preview and changes nothing until accepted; undo and rollback work.
- [ ] Non-team users get 404 on studio endpoints; anyone with the link views the live version.
- [ ] With charging off, the 21st AI edit in a month returns `429 poc_quota_exceeded`.
- [ ] With the upgrade flag off, upgrade endpoints return `403 feature_disabled`.
- [ ] `poc.takedown` removes the PoC from its public URL and blocks republish.
- [ ] The runtime has no database credentials for Core (checked by a settings test) and every response carries the CSP header.
- [ ] Every generated PoC passes spec checks 1–8; an edit that breaks a flow shows as failing in its preview.

## 10. Assumptions that apply

See `00-overview.md` §3: A-03, A-04, A-14, A-20, A-25. Rules in this file marked "(A)" are module-level assumptions filling a gap in the spec.
