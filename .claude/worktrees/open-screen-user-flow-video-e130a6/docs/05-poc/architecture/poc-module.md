# POC module architecture (living document)

The Implementer updates this file after every feature: change the feature's node from `⬜ planned` to `✅ built`, add components, edges and data that really exist, and correct anything that differs from the plan. PLAT, AUTH, ONBD and PITCH are built before POC (their files are in `modules/01-plat` … `modules/04-pitch`).

POC is the only module with two extra deployables: `apps/poc-runtime` (FastAPI, built by you in POC-F06) and `apps/poc-web` (Vite/React renderer, built by the **frontend engineer**, POC-F07, from the runtime API contract in Section 4 below). Abbas decided on 2026-12-02 that `apps/poc-web` is frontend work, so no prompt file exists for it and you never create files under `apps/poc-web/` or `apps/web/` (A-31).

## 1. Component diagram

```mermaid
flowchart TB
  subgraph PLAT["PLAT (built)"]
    JOBS[jobs.register/start]
    AI[ai.structured + AI service]
    BUD[ai_budget policy]
    SET[platform_settings]
    STO[storage / S3]
    NOT[notify + CATALOG]
    AUD[audit.record]
    EV[events]
    SJ[service JWT]
  end
  subgraph PITCH["PITCH (built)"]
    CTX[startups.get_context]
    ST[Startup, live_demo_url]
    QA[qa.register_stage]
  end
  subgraph CORE["Core app crowdraise.poc"]
    F01[F01 poc_spec.v1 schema + validator + safety ✅ built]
    F02[F02 templates + gold example candidates ✅ built]
    F03[F03 StartupMember + access ✅ built]
    F04[F04 PocSite + generation + cache ✅ built]
    F05[F05 versions, undo, check hook ✅ built]
    F06C[F06 previews + snapshot publisher ✅ built]
    F08[F08 visual edits ✅ built]
    F09[F09 chat patch edits ✅ built]
    F10[F10 publish, takedown, expiry ✅ built]
    F11[F11 quotas, usage, credit slot ✅ built]
    F12[F12 upgrade tier (flag off) ✅ built]
    F15[F15 spec checker + fit check + QA stage ✅ built]
  end
  subgraph PKG["packages/poc-spec (Python)"]
    SCH[poc_spec.v1.json + validator]
    ENG[flow engine + JSONLogic allow-list]
  end
  subgraph RUN["apps/poc-runtime (FastAPI) ✅ built"]
    F06R[F06 snapshot reader, sandbox, flows, CSP, rate limit, refresh]
  end
  WEB["apps/poc-web (frontend engineer, F07)"]
  S3[(S3: poc-snapshots/, poc-previews/, poc-assets/)]
  RD[(Redis: sandboxes, snapshot cache, last-viewed)]
  F01 --> SCH
  F06R --> ENG
  F15 --> ENG
  F04 --> F02 & F03 & CTX & AI & JOBS & BUD
  F04 --> F05
  F05 --> F08 --> F09
  F09 --> F06C
  F06C --> S3
  F10 --> S3
  F10 -->|service JWT refresh| F06R
  F06R --> S3 & RD
  WEB -.runtime API.-> F06R
  F11 --> F04 & F09
  F12 --> F10 & F11
  F15 --> F05 & F10 & QA
  F10 --> ST
  F10 --> NOT
```

## 2. Data model

```mermaid
erDiagram
  STARTUP ||--o| POC_SITE : has
  STARTUP ||--o{ STARTUP_MEMBER : team
  POC_SITE ||--o{ POC_SPEC_VERSION : versions
  POC_SITE ||--o{ POC_CHAT_EDIT : edits
  POC_SITE ||--o{ POC_UPGRADE : upgrades
  POC_TEMPLATE ||--o{ POC_SITE : "starts from"
  USER ||--o{ POC_USAGE : meters
  USER ||--o{ STARTUP_MEMBER : "is member"
```

Core models live in app `crowdraise.poc` (`PocSite`, `PocSpecVersion`, `PocChatEdit`, `PocTemplate`, `PocUpgrade`, `PocUsage`, `StartupMember`). Added fields beyond `module.md` §6 (allowed): `PocSite.last_generation_error` (jsonb null), `PocSite.expiry_warned_at`, `PocSite.expired_at`, `PocSite.purged_at`, `PocSite.published_at`, `PocSite.acknowledged_soft_failures_for` (int null: version whose soft failures the owner acknowledged). `PocSpecVersion` is immutable via `save()`/`delete()`/`QuerySet.update()`/`QuerySet.delete()`, with one narrow exception: `versions.set_check_report(version, report)` calls `_update_check_report_only` to recompute `check_report` only (POC-F15).

## 3. Storage layout (S3 bucket `S3_BUCKET`, Redis DB shared with Core)

| Key | Written by | Read by | Content |
|---|---|---|---|
| `s3: poc-snapshots/{poc_id}/live.json` | Core (F10) | runtime | `{"poc_id","version","published_at","spec","assets":[file_id…]}` |
| `s3: poc-snapshots/{poc_id}/assets/{file_id}` | Core (F10) | runtime | clean uploaded images copied at publish |
| `s3: poc-previews/{poc_id}/{ref}.json` | Core (F06 `previews.create`) | runtime | `{"poc_id","ref","spec","created_at"}`; `ref` = `v{n}` for a version or `c{preview_id}` for a chat preview; objects removed after 24 h by a lifecycle note + daily Core sweep |
| `redis: poc:{poc_id}:snapshot` | runtime | runtime | cached live snapshot JSON, TTL 300 s, deleted by the refresh endpoint |
| `redis: poc:{poc_id}:visitor:{sid}` | runtime | runtime | hash of changed or created records (`rec:{entity}:{id}` → JSON) plus `__persona`; TTL 24 h; ≤500 `rec:` fields |
| `redis: poc:{poc_id}:preview:{ref}:visitor:{sid}` | runtime | runtime | same shape for draft previews, TTL 1 h |
| `redis: poc:lastviewed` | runtime (`HSET poc_id epoch`) | Core beat task (F10) | pending view timestamps; Core `RENAME`s the hash then reads it |
| `redis: poc:rl:{ip}:{minute}` | runtime | runtime | per-IP rate-limit counter |

The runtime has **no** Core database settings, no Django, no `DATABASE_URL`. Its S3 credentials are read-only for the `poc-snapshots/` and `poc-previews/` prefixes.

## 4. Runtime API contract (what the frontend engineer builds `apps/poc-web` against)

Served from the PoC origin `POC_BASE_URL` (default `https://poc.crowdraise.app`). All JSON errors use the standard envelope. All responses carry the CSP header from module rule 11. The only cookie is `poc_sid` (random 128-bit, HttpOnly, `Secure; SameSite=None; Partitioned` in production because the demo is embedded in an iframe on the main app origin; `SameSite=Lax` and not `Secure` when `POC_COOKIE_DEV=true`). The runtime sets it on the first `/api/` call.

| Method and path | Purpose | Response |
|---|---|---|
| `GET /{poc_id}` and `GET /{poc_id}/{anything}` | Serves `index.html` of the built `apps/poc-web` (`POC_WEB_DIST_DIR`) so client-side routing works; `GET /assets/*` serves its static files. If the dist folder is missing: a plain page "PoC web app not built" (dev only). | HTML |
| `GET /api/{poc_id}/spec` | Live snapshot | `200 {"poc_id","version","published_at","spec","ai_generated":true}`; no live version, unpublished, taken down or expired → `404 {"error":{"code":"poc_not_available","message":"This demo is not available."}}` |
| `GET /api/{poc_id}/spec?preview_token=…` | Draft preview (team members only; token from Core) | same shape plus `"preview": true`, header `Cache-Control: no-store`; bad or expired token → `404 poc_not_available` (never reveals existence) |
| `GET /api/{poc_id}/sandbox/{entity}` | Records of an entity for this visitor (sample data merged with the visitor's changes) | `200 {"results":[{"id":"…", "<field>":…}], "total":n}` |
| `POST /api/{poc_id}/sandbox/{entity}` | Create a record | `201` record with generated `id` (`u-<n>`); `409 sandbox_full` at 500 changes; `422 validation_error` on field types |
| `PATCH /api/{poc_id}/sandbox/{entity}/{record_id}` | Update a record (partial) | `200` record; `404`; `409 sandbox_full` |
| `POST /api/{poc_id}/sandbox/reset` | Reset demo | `204` |
| `GET /api/{poc_id}/sandbox/state` | Visitor state | `200 {"persona": "<key>|null","changed_records": n,"max_changed_records": 500}` |
| `PUT /api/{poc_id}/sandbox/persona` | Persona switcher | body `{"persona": "<key>"}` → `200 {"persona"}`; unknown key → `422` |
| `POST /api/{poc_id}/flows/{flow_key}/run` | Run a declared flow server-side with the shared flow engine | body `{"inputs": {…}, "context": {"record_id": "…"}}` → `200 {"ok": true, "effects": [...], "persona": "<key>|null"}`; effects are applied by the frontend in order: `{"type":"navigate","page":"<page key>"}`, `{"type":"toast","level":"info|success|error","message":"…"}`, `{"type":"record_created","entity","record"}`, `{"type":"record_updated","entity","record"}`, `{"type":"payment_simulated","amount","currency","label"}`, `{"type":"persona_changed","persona"}`; a failing step → `422 flow_failed {"details":{"step":i,"reason":"…"}}` with the effects so far discarded |
| `GET /api/{poc_id}/assets/{file_id}` | Uploaded images referenced by the spec (`file:<uuid>`) | image bytes with `Cache-Control: public, max-age=300` |
| `GET /health` | Liveness | `200 {"status":"ok"}` |

The frontend renders only from the spec and these endpoints. It does not evaluate flows or JSONLogic itself (that is why checks and runtime behaviour cannot drift apart), makes no request to any other origin, and shows the banner "Demo — not a real product" on every page.

Internal (service JWT, iss `core`, aud `poc-runtime`): `POST /internal/snapshots/{poc_id}/refresh` → `204`.

## 5. Public interface summary (update as built)

| Feature | Exposes |
|---|---|
| F01 | `packages/poc-spec` (`poc_spec.v1.json`, `validate(spec)`, `safety.check(spec)`, `sanitize_svg`, `register_content_check`, `ALLOWED_OPERATORS`, `fixtures/`), `packages/schemas/poc/poc_spec.v1.json`, `scripts/sync_poc_schema.py`, `crowdraise.poc.spec` (`validate`, `validate_spec`, `validate_or_raise`, `ALLOWED_OPERATORS`, `register_content_check`, `SpecError`), `manage.py poc_validate_spec` |
| F02 | `PocTemplate` (`TemplateKey`), `crowdraise.poc.templates` (`get`, `pick`, `seed_templates`, `load_template_files`), `manage.py poc_seed_templates`, `seed.register("poc_templates")`, `templates/<key>.json` (10), `crowdraise.poc.examples` (`load`, `load_index`), `examples/<key>/*.json` (25 candidates) + `examples/index.json` |
| F03 | `StartupMember` (`StartupMemberRole`), owner backfill (`poc.0003`), `crowdraise.poc.members` (`ensure_owner`, `is_owner`, `is_team_member`, `team_ids`, `studio_startups`, `get_startup_for_team`, `list_members`, `invite_member`, `remove_member`), `startups.is_team_member` re-export, `GET/POST /api/v1/startups/{startup_id}/members`, `DELETE /api/v1/startups/{startup_id}/members/{user_id}`, notification `startup.member_invited` |
| F04 | `PocSite` (`PocSiteStatus`, `PocTier`), `PocSpecVersion` (`EditSource`, immutability guard), `POST/GET /api/v1/startups/{startup_id}/poc`, job `poc.generate`, event handler `@events.subscribe("pitch.completed")`, AI task `poc_spec_generate` (`prompts/poc_spec_generate/v1.md`, `token_budget=30000`), hooks `generation.register_checker/register_fit_checker`, `poc.register_system_reporter`, `quotas` pass-through stub |
| F05 | `crowdraise.poc.versions` (`create`, `latest`, `get`, `list`, `list_queryset`, `undo`, `rollback_copy`, `purge`, `register_checker`, `register_expiry_recomputer`), `crowdraise.poc.access` (`get_poc_for_team`, `get_poc_for_owner`), `GET /api/v1/pocs/{poc_id}/versions[/{v}]`, `POST /api/v1/pocs/{poc_id}/undo` |
| F06 | `packages/poc-spec` (`jsonlogic.evaluate`, `EngineError`, `engine.run_flow`, `InMemoryState`, `SandboxState`, `coerce_and_validate_record`), `apps/poc-runtime` FastAPI service (Section 4 contract, CSP/cookie/rate-limit middleware, `DATABASE_URL` guard, internal refresh), Core `crowdraise.poc.previews` (`create`, `link`, `create_preview_link`, `sweep_old_previews`), `POST /api/v1/pocs/{poc_id}/preview-link`, beat task `poc.sweep_previews`, `crowdraise.poc.runtime_client` (provider `poc_runtime`), `infra/docker/poc-runtime.Dockerfile`, Compose `poc-runtime`, `make test-poc-runtime`, CI `test-poc-runtime` |
| F08 | `POST /pocs/{id}/edits/visual`, `visual_paths.py` |
| F09 | `PocChatEdit`, `POST /pocs/{id}/edits/chat[/{pid}/accept|reject]`, AI task `poc_chat_patch` |
| F10 | publish, unpublish, restore endpoints, `poc.takedown/clear_takedown`, beat tasks (expiry, views flush), `publishing.register_gate` |
| F11 | `PocUsage`, `quotas.check_and_consume/refund/usage`, `poc.register_credit_spender` |
| F12 | `PocUpgrade`, `POST/GET /pocs/{id}/upgrade`, `poc.list_upgrade_requests/decide_upgrade`, provider `poc_containers`, runtime `/custom/` route |
| F15 | spec checker (`checks.run(spec, template, context)`), `check_report`, `poc_examples_review` command, QA stage `poc_spec`, `make qa-poc` |

## 6. Assumptions about other modules (POC-local; I could not change those modules' files)

| # | Assumption | Source |
|---|---|---|
| POC-A1 | PITCH exposes `from crowdraise.startups import services as startups` with `startups.get_context(startup_id, version=None)` returning an object with `version`, `content` (`project_context.v1`: `identity{name, tagline, industry, stage, slug}`, `revenue_model`, `funding{ask_minor, currency, …}`), `markdown`, `source_hash`; `startups.set_live_demo_url(startup, url_or_none)`; `startups.visible_to(user)`; `Startup.owner`, `Startup.status`, `Startup.version`. | PITCH thread, 2026-12-02 |
| POC-A2 | `pitch.completed` payload is `{startup_id, session_id, context_version}`. | PITCH thread |
| POC-A3 | PITCH-F13 offers `crowdraise.startups.qa.register_stage(name, *, offline=fn(fixture)->StageResult, live=fn(fixture, ctx)->StageResult)`, runner `manage.py qa_run --mode offline|live [--stage]`, fixtures at `apps/ai/evals/regression/<nn>-<slug>/` (`startup.json`, `answers.json`, `expect.json`, `stored/<kind>.json`, `baseline/`). POC adds the stage `poc_spec` and files `stored/poc_spec.json` and `expect.poc.json` per fixture without editing PITCH's own files. | PITCH thread |
| POC-A4 | AUTH provides `JWTAuthentication`, `IsActiveUser`, `HasRole(*roles)`, `get_object_for_user`. Non-team users get 404 (rule 1) so POC never uses `HasAdminPermission`. | AUTH |
| POC-A5 | ONBD gives a `User` with `status == "active"` after onboarding and `role` in `founder|investor|engineer`. Editors may have any role but must be `active`. | ONBD, AUTH |
| POC-A6 | PLAT-F16 `CATALOG` already holds `poc.live`, `poc.spec_generated`, `poc.edit_accepted`, `poc.quota_exceeded`, `poc.expiring`, `poc.expired`, `poc.upgrade_approved|rejected|started|expired`. POC-F03 adds `startup.member_invited` and extends the pinned list in PLAT-F16's catalogue test (an allowed extension, as AUTH-F01 did). | PLAT-F16 |
| POC-A7 | ADMN-F04 will file system reports. Until it registers itself with `poc.register_system_reporter(fn)`, filing is a no-op. ADMN-F12 calls `poc.takedown`, `poc.clear_takedown`, `poc.list_upgrade_requests`, `poc.decide_upgrade`. MKT-F06 calls `poc.register_credit_spender`. | module rules |
| POC-A8 | The frontend engineer's `apps/poc-web` exists only after this module. Until then the runtime serves the "not built" page and every runtime check uses `curl`. | Abbas decision |

## 7. Local decisions (POC-D)

- **POC-D1 Flow engine location.** The flow engine and JSONLogic allow-list live in the Python package `packages/poc-spec` and run on the server (runtime for visitors, Core for the checker). `apps/poc-web` calls `POST /api/{poc_id}/flows/{flow_key}/run`. One implementation, so the checker and the runtime cannot disagree (module rule 15).
- **POC-D2 Hook-based layering.** Later features plug into earlier ones without edits to their public behaviour: `versions.register_checker` (F15 → F05), `generation.register_checker` (F15 → F04), `publishing.register_gate` (F15 → F10), `quotas` module with a pass-through body in F04 that F11 replaces.
- **POC-D3 Rollback.** Publishing a version that is not the latest first creates a new version (copy, `edit_source=rollback`, `parent_version` = the chosen version) and publishes that one, so every change is a new immutable version and exactly one version is live.
- **POC-D4 Undo.** Undo creates a new version whose spec equals the spec of the latest version's parent; its `parent_version` is the latest version. Undoing again therefore redoes.
- **POC-D5 Cache scope.** The generation cache key is looked up among this PoC's own versions only, so no startup ever receives another startup's spec.
- **POC-D6 Gold examples.** F02 authors the 25 example specs as `candidate`; only a person promotes one to `gold` after clicking through it (Appendix E). Generation uses `gold` examples only and works with the template default alone while none exist.
- **POC-D7 Banned content.** There is no moderation classifier in the platform yet. F01 ships a bundled deny-list (`banned_terms.txt`) and a hook `safety.register_content_check(fn)`.

## 8. Environment variables introduced by this module

`POC_BASE_URL`, `POC_RUNTIME_URL` (Core → runtime), `POC_IMAGE_HOST_ALLOWLIST` (comma list, default `images.unsplash.com,images.pexels.com`), `POC_PREVIEW_SIGNING_KEY` (base64 32 bytes, Core and runtime), `POC_PREVIEW_TTL_S=600`, `POC_WEB_DIST_DIR`, `POC_COOKIE_DEV`, `POC_RATE_LIMIT_PER_MIN=120`, `POC_SANDBOX_TTL_S=86400`, `POC_SANDBOX_MAX_CHANGES=500`, `POC_GENERATIONS_PER_DAY=5`, `POC_AI_EDITS_PER_MONTH=20`, `AI_MODEL_POC_SPEC_GENERATE`, `AI_MODEL_POC_CHAT_PATCH`, `AI_MODEL_POC_FIT_CHECK`, `AI_MODEL_POC_UPGRADE_CODEGEN` (defaults per tier), `POC_UPGRADE_*` limits (F12).
