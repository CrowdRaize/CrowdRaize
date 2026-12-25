# POC: PoC runtime and studio

Turns a startup's completed pitch context (`project_context.v1`) into an interactive, versioned demo application defined by a declarative JSON spec (`poc_spec.v1`), lets startup team members refine it via visual or patch-only AI chat edits, runs deterministic and fit checks before publishing, pushes immutable snapshots to S3, and serves live and preview demos from an isolated, database-free FastAPI runtime with per-visitor Redis sandboxes (plus a flag-gated custom container upgrade tier).

> **Where the code lives.** POC spans three code areas in the monorepo: `apps/core/crowdraise/poc/` (Django Core app `poc`: models, templates, generation, versions, edits, checks, previews, publishing, expiry, quotas, upgrades, REST API, and management commands), `apps/poc-runtime/` (isolated FastAPI runtime serving snapshots, per-visitor sandboxes, flows, CSP headers, and `/custom` container proxy), and `packages/poc-spec/` (shared Python package owning `poc_spec.v1.json`, validation, safety checks, JSONLogic allow-list, and the server-side flow engine). Related assets live in `packages/schemas/poc/poc_spec.v1.json`, `packages/schemas/ai/poc_{chat_patch,fit_check,upgrade_code}.v1.json`, `apps/ai/prompts/poc_{spec_generate,chat_patch,fit_check,upgrade_codegen}/`, `apps/ai/evals/regression/*/stored/poc_spec.json` (12 QA fixtures), `infra/docker/poc-runtime.Dockerfile`, `infra/docker-compose.yml`, `scripts/sync_poc_schema.py`, and the root `Makefile`. This README sits in `docs/05-poc/` beside `features/`, `tests/README.md`, `architecture/progress.md`, and `architecture/poc-module.md`.

> **How this README was written.** From the code on disk plus `architecture/progress.md` and `architecture/poc-module.md`. Statements about test counts (`98/98` planned test IDs and `13/13` pipeline checks) come from `architecture/progress.md` and were **not re-run** for this document. Anything not confirmed in code is marked *(unverified)*. Frontend deliverables (`POC-F07` `apps/poc-web` renderer, `POC-F13` Web PoC Studio, and `POC-F14` team members & pitch-page embed) belong to the frontend engineer and are not built yet.

## Table of contents

1. [Overview](#1-overview)
2. [Project status: what works today](#2-project-status-what-works-today)
3. [System architecture](#3-system-architecture)
4. [Request lifecycles and state machines](#4-request-lifecycles-and-state-machines)
5. [Concept guide](#5-concept-guide)
6. [Endpoint reference](#6-endpoint-reference)
7. [Configuration, scheduled work, testing](#7-configuration-scheduled-work-testing)
8. [Known gaps and things to check](#8-known-gaps-and-things-to-check)

---

## 1. Overview

The journey, by `PocSite` status:

| PoC status | What POC does there |
|---|---|
| `generating` | Triggered automatically by `pitch.completed` or manually via `POST /startups/{id}/poc`. Picks a `PocTemplate`, checks this PoC's content-hash cache, calls `poc_spec_generate`, validates schema/safety/code checks (with 1 retry), and saves `PocSpecVersion` v1. |
| `draft` | Startup team (`owner` and `editor`s) edits the spec visually or via patch-only AI chat previews, reviews check reports, tests signed draft previews on `poc-runtime`, and undoes changes. Never visible to public visitors. |
| `live` | Owner publishes a checked version: pushes `live.json` + clean image assets to S3, updates `Startup.live_demo_url`, and invalidates `poc-runtime`'s cache. Visitors interact with per-visitor Redis sandboxes and server-side flows. |
| `unpublished` | Owner removed the live demo (`DELETE /pocs/{id}/live`) or an admin cleared a takedown. S3 live snapshot is deleted and `live_demo_url` is cleared; version history remains editable and republishable. |
| `taken_down` | Admin or system reporter blocked the PoC (`poc.takedown`). S3 live snapshot and any running upgrade container are removed; generation and publishing are blocked until `poc.clear_takedown`. |
| `expired` | Automatically transitioned after 90 days (never published) or 180 days idle (unless `live` on a `published`/`funded` startup). Owner can `POST /pocs/{id}/restore` within 30 days; afterwards `versions.purge()` deletes versions (`purged_at` set). |

Core capability map:

| Need | POC answer | Where |
|---|---|---|
| Safe, declarative app definition | `poc_spec.v1` JSON Schema, structural/safety checks, SVG sanitizer, banned-term deny-list | `packages/poc-spec/`, `poc/spec.py` |
| Starting structure per vertical | 10 seeded `PocTemplate` product types and 25 example specs | `poc/templates/`, `poc/examples/` |
| Shared editing without exposing drafts | `StartupMember` (`owner` / `editor`) and 404 non-enumeration access helpers | `poc/members.py`, `poc/access.py` |
| Repeatable initial generation | `poc.generate` job, per-PoC content-hash cache, single validation retry | `poc/generation.py` |
| Non-destructive editing history | Immutable `PocSpecVersion` rows, copy-on-undo, copy-on-rollback publish | `poc/versions.py` |
| Fast UI tweaks & natural-language edits | Allow-listed visual patches and patch-only AI chat previews (`PocChatEdit`) | `poc/visual.py`, `poc/chat_edits.py` |
| Parity between static checks and runtime | Shared Python JSONLogic evaluator and `run_flow` engine | `packages/poc-spec/poc_spec/{jsonlogic,engine}.py` |
| Public demos isolated from Core DB | Database-free `apps/poc-runtime` reading S3 snapshots and storing visitor diffs in Redis | `apps/poc-runtime/` |
| Pre-publish quality bar | 8 deterministic code checks (hard vs soft), optional fit check, `poc_spec` QA stage | `poc/checks/`, `poc/qa.py` |
| Abuse, cost, and lifecycle controls | Daily/monthly quotas + credit slot, takedown, 90d/180d idle expiry + 30d purge | `poc/quotas.py`, `poc/publishing.py`, `poc/expiry.py` |
| Escape hatch beyond declarative specs | Flag-gated `PocUpgrade` container codegen & `/custom` reverse proxy | `poc/upgrades.py`, `poc/containers.py` |

Cross-module interfaces exposed for other modules: `startups.is_team_member` (re-export), `poc.takedown` / `poc.clear_takedown` and `poc.list_upgrade_requests` / `poc.decide_upgrade` (for ADMN), `poc.register_system_reporter` (for ADMN-F04), and `poc.register_credit_spender` (for MKT-F06).

## 2. Project status: what works today

Source: `docs/05-poc/architecture/progress.md` (all backend rows marked done by the implementer) and the code present on disk.

| ID | Feature | Status | Notes |
|---|---|---|---|
| F01 | PoC spec schema, validator and safety check | Built | `packages/poc-spec` (`poc_spec.v1.json`, `validate`, `safety.check`, `sanitize_svg`, `banned_terms.txt`), `scripts/sync_poc_schema.py` |
| F02 | Product-type templates | Built | 10 templates (`templates/*.json`) + `PocTemplate`; 25 example specs (`examples/index.json`, all currently `candidate`) |
| F03 | Startup team members | Built | `StartupMember` (`owner` / `editor`), migration backfill for existing startup owners, invite/remove API |
| F04 | Spec generation with cache | Built | `PocSite`, `PocSpecVersion`, `pitch.completed` subscriber, `poc.generate` job, per-PoC cache hit, 1 retry on invalid output |
| F05 | Versions, undo and rollback | Built | Immutable `PocSpecVersion`, cursor-paginated history, undo (parent copy), `rollback` copy on publish of older version |
| F06 | Runtime API and per-visitor sandbox | Built | `packages/poc-spec` flow engine + JSONLogic allow-list, `apps/poc-runtime`, Core `previews` & `poc_runtime` provider |
| F07 | Web generic PoC runtime renderer (`apps/poc-web`) | Frontend engineer | Not built yet; `apps/poc-runtime` returns 503 `"PoC web app not built"` until `POC_WEB_DIST_DIR` is populated |
| F08 | Visual edits | Built | Allow-listed path patches (`visual_paths.py`), optimistic concurrency via `base_version` |
| F09 | Patch-only AI chat edits | Built | `PocChatEdit` (`previewed`/`accepted`/`rejected`/`expired`/`invalid`), RFC 6902 patch preview (max 40 ops, 30 KB), accept/reject |
| F10 | Publish, unpublish, takedown and expiry | Built | S3 `live.json` + clean image copies, runtime cache refresh with retry, `live_demo_url` sync, takedown, 90d/180d expiry & 30d purge |
| F11 | Quotas, usage meter and credit slot | Built | `PocUsage`: 5 generations/day/user, 20 AI edits/month/PoC, automatic refund on failure, `MKT-F06` credit hook slot |
| F12 | Upgrade tier behind a flag | Built | `PocUpgrade` (`UPGRADE_TIER_ENABLED`, off by default), static AST/bandit safety check, `FakePocContainers` only (`real=None`), `/custom` proxy |
| F13, F14 | Web PoC Studio, team & embed UI | Frontend engineer | Not built yet; not tracked here |
| F15 | PoC spec checker and fit check | Built | 8 deterministic code checks (`checks/code_checks.py`), LLM fit check (`checks/fit.py`), `make qa-poc` (12 fixtures) |
| Tests | `tests/README.md` (`POC-T01` … `POC-T98`) | Passing per `progress.md` | Reported `98/98` across Core, `apps/poc-runtime`, and `packages/poc-spec` |
| Module | `poc.module.prompt.md` pipeline checks | Passing per `progress.md` | Reported `13/13` (`P01–P13`) in `poc/tests/pipeline/test_poc_pipeline.py` |

Test files on disk: `apps/core/crowdraise/poc/tests/test_{chat_edits,checks,fit,gates,generation,members,previews,publish,qa_stage,quotas,safety,spec_validation,takedown_expiry,templates,upgrade,versions,visual_edits}.py`, `apps/core/crowdraise/poc/tests/pipeline/test_poc_pipeline.py`, `apps/poc-runtime/tests/test_runtime_{custom_proxy,sandbox_and_flows,spec_and_headers}.py`, and `packages/poc-spec/tests/test_engine.py`.

## 3. System architecture

### 3.1 High-level architecture

```mermaid
flowchart TB
  subgraph Callers["Callers"]
    TEAM["Startup team<br/>(owner, editor)"]
    VIS["Demo visitor<br/>(browser / iframe)"]
    OPS["Operators<br/>make / manage.py"]
  end

  subgraph POC["crowdraise.poc (Core)"]
    direction TB
    API["api/<br/>views, serializers, urls"]
    MEM["members.py + access.py<br/>StartupMember, 404 non-enum"]
    GEN["generation.py + templates.py + examples.py<br/>cache, retry, PocTemplate"]
    EDT["visual.py + visual_paths.py + chat_edits.py<br/>visual & patch-only AI edits"]
    VER["versions.py + checks/ + qa.py<br/>immutable history, 8 checks, fit, QA stage"]
    PUB["previews.py + publishing.py + expiry.py<br/>S3 snapshots, signed links, lifecycle"]
    QUP["quotas.py + reporting.py + upgrades.py<br/>limits, credit slot, upgrade tier"]
  end

  subgraph Shared["packages/poc-spec (shared Python)"]
    SCH["poc_spec.v1.json<br/>validate + safety + sanitize_svg"]
    ENG["jsonlogic.py + engine.py<br/>run_flow + operator allow-list"]
  end

  subgraph Runtime["apps/poc-runtime (FastAPI, no DB)"]
    SEC["SecurityHeadersMiddleware<br/>CSP, rate limit, poc_sid cookie"]
    RAPI["/api/{poc_id}/{spec,sandbox,flows,assets}<br/>+ /{poc_id}/custom proxy"]
    RINT["POST /internal/snapshots/{poc_id}/refresh"]
  end

  subgraph Others["Other modules"]
    AUTH["AUTH<br/>JWTAuthentication, IsActiveUser"]
    PLAT["PLAT<br/>files/s3, ai.structured, ai_budget,<br/>jobs, audit, events, notify,<br/>providers, platform_settings, service_jwt"]
    PITCH["PITCH<br/>pitch.completed, get_context,<br/>set_live_demo_url, qa.register_stage"]
    LATER["Later modules: ADMN, MKT<br/>takedown, decide_upgrade,<br/>system_reporter, credit_spender"]
  end

  PG[("Postgres 17<br/>(Core only)")]
  S3[("S3 / MinIO<br/>poc-snapshots/ & poc-previews/")]
  RD[("Redis<br/>sandboxes, snapshot cache,<br/>lastviewed, rate limit, fit_rl")]

  TEAM -->|"REST (Bearer JWT)"| API
  OPS --> POC
  API --> AUTH
  API --> MEM & GEN & EDT & VER & PUB & QUP
  PITCH -->|"pitch.completed"| GEN
  GEN & PUB & VER -->|"get_context, set_live_demo_url, qa.register_stage"| PITCH
  GEN & EDT & VER & PUB & QUP -->|"ai.*, jobs, audit, events, notify, settings"| PLAT
  PUB & QUP -->|"providers: poc_runtime, poc_containers"| PLAT
  LATER -.->|"hooks & admin calls"| PUB & QUP
  POC --> PG
  GEN & EDT & VER & PUB --> SCH
  VER --> ENG
  PUB & EDT & QUP --> S3
  PUB & QUP -->|"service JWT (iss=core)"| RINT
  VIS -->|"HTTPS / iframe"| SEC --> RAPI
  RAPI --> ENG
  RAPI -->|"read-only prefixes"| S3
  RAPI --> RD
  RINT --> RD
  PUB -->|"flush lastviewed"| RD
```

`apps/poc-runtime` is a separate deployable container (`infra/docker/poc-runtime.Dockerfile`, `poc-runtime` in `infra/docker-compose.yml`). It has **no** Django dependency and **no** `DATABASE_URL` (startup fails closed via `assert_no_database_credentials()` if `DATABASE_URL` is present).

### 3.2 Data model

```mermaid
erDiagram
  STARTUP ||--o| POC_SITE : has
  STARTUP ||--o{ STARTUP_MEMBER : team
  USER ||--o{ STARTUP_MEMBER : "is member"
  USER ||--o{ POC_USAGE : meters
  POC_SITE ||--o{ POC_SPEC_VERSION : versions
  POC_SITE ||--o{ POC_CHAT_EDIT : "chat edits"
  POC_SITE ||--o{ POC_UPGRADE : upgrades
  POC_SITE }o--o| POC_SPEC_VERSION : "live_version"

  STARTUP_MEMBER {
    uuid startup_id FK
    uuid user_id FK "unique with startup"
    string role "owner, editor"
    uuid invited_by_id FK "nullable"
  }
  POC_TEMPLATE {
    string key "unique with version"
    int version
    string product_type
    jsonb default_spec
    jsonb required_pages
    jsonb required_flows
    jsonb min_records
    jsonb required_personas
    boolean active
  }
  POC_SITE {
    uuid startup_id FK "unique"
    string poc_id UK "10-char lowercase"
    string template "TemplateKey"
    uuid live_version_id FK "nullable"
    string status "generating, draft, live, unpublished, taken_down, expired"
    string previous_status
    string tier "default, upgrade"
    timestamptz last_viewed_at
    timestamptz last_edited_at
    timestamptz expires_at
    string takedown_reason
    jsonb last_generation_error
    timestamptz expiry_warned_at
    timestamptz expired_at
    timestamptz purged_at
    timestamptz published_at
    int acknowledged_soft_failures_for
    boolean snapshot_pending
  }
  POC_SPEC_VERSION {
    uuid poc_id FK
    int version "unique per poc"
    int parent_version "nullable"
    jsonb spec "immutable poc_spec.v1"
    string edit_source "ai_generate, cache_hit, visual, chat_patch, undo, rollback, upgrade"
    jsonb patch
    string cache_key "64-char sha256"
    uuid created_by_id FK
    boolean ai_generated
    string ai_model
    string ai_prompt_version
    jsonb check_report
  }
  POC_CHAT_EDIT {
    uuid poc_id FK
    int base_version
    string instruction
    string summary
    jsonb patch "RFC 6902 ops"
    jsonb diff
    string status "previewed, accepted, rejected, invalid, expired"
    boolean charged_credit
    jsonb errors
    timestamptz expires_at
    int resulting_version
  }
  POC_USAGE {
    uuid user_id FK
    uuid poc_id FK "nullable (daily gen row)"
    string period "YYYY-MM-DD or YYYY-MM"
    int spec_generations
    int ai_edits
    int credits_spent
  }
  POC_UPGRADE {
    uuid poc_id FK
    uuid requested_by_id FK
    int base_version
    string gate "credit, admin_approval"
    string status "requested, approved, rejected, building, running, scaled_to_zero, expired, failed"
    string container_ref
    string image_ref
    string upstream_url
    timestamptz expires_at
    boolean renewed
    uuid decided_by_id FK
    string decision_reason
    jsonb failure
    string credit_ref
    timestamptz last_active_at
    string files_sha256
  }
```

Database and ORM guards confirmed in `models.py`: one `PocSite` per `Startup`; unique 10-char `poc_id` generated from `abcdefghjkmnpqrstuvwxyz23456789`; unique `(startup, user)` on `StartupMember` (`on_delete=PROTECT` for `user`); unique `(key, version)` on `PocTemplate`; unique `(poc, version)` on `PocSpecVersion` with immutability enforced in `save()`, `delete()`, `QuerySet.update()`, and `QuerySet.delete()` (only `_update_check_report_only` and `versions.purge()` may touch existing rows); unique `(user, poc, period)` with `nulls_distinct=False` on `PocUsage`.

### 3.3 Feature dependencies and hook wiring

```mermaid
flowchart LR
  F01["F01 poc_spec.v1 + safety"] --> F02["F02 templates + examples"]
  F01 --> F06["F06 runtime + flow engine"]
  F03["F03 StartupMember + access"] --> F04["F04 generation + cache"]
  F02 --> F04
  F04 --> F05["F05 immutable versions + undo"]
  F05 --> F08["F08 visual edits"] --> F09["F09 AI chat patch edits"]
  F05 --> F06 --> F10["F10 publish, takedown, expiry"]
  F11["F11 quotas + credit slot"] --> F04
  F11 --> F09
  F10 --> F12["F12 upgrade tier"]
  F11 --> F12
  F15["F15 code checks + fit + QA"] -->|register_checker| F04
  F15 -->|register_checker| F05
  F15 -->|register_gate| F10
```

POC uses hook-based layering (`POC-D2`): `checks/__init__.py` (`F15`) registers callbacks into `generation` (`F04`), `versions` (`F05`), `publishing` (`F10`), and `startups.qa` (`PITCH-F13`), while `quotas.py` (`F11`) provides `register_credit_spender` for `MKT-F06`.

### 3.4 Storage layout (S3 and Redis)

| Key | Written by | Read by | Content & TTL |
|---|---|---|---|
| `s3: poc-snapshots/{poc_id}/live.json` | Core (`publishing`) | `poc-runtime` | `{"poc_id","version","published_at","spec","assets":[file_id…]}` |
| `s3: poc-snapshots/{poc_id}/assets/{file_id}` | Core (`publishing`) | `poc-runtime` | Clean uploaded PNG/JPEG copied at publish |
| `s3: poc-snapshots/{poc_id}/upgrade.json` | Core (`upgrades`) | `poc-runtime` | `{"upstream_url","expires_at"}` for `/custom` proxy |
| `s3: poc-previews/{poc_id}/{ref}.json` | Core (`previews`, `chat_edits`) | `poc-runtime` | `{"poc_id","ref","spec","created_at"}` (`v{n}` or `c{hex}`); swept after 24 h |
| `redis: poc:{poc_id}:snapshot` | `poc-runtime` | `poc-runtime` | Cached live snapshot JSON, TTL `300 s`, deleted by `/internal/snapshots/{poc_id}/refresh` |
| `redis: poc:{poc_id}:upgrade` | `poc-runtime` | `poc-runtime` | Cached upgrade config or `"__NONE__"` sentinel, TTL `60 s`, cleared on refresh |
| `redis: poc:{poc_id}:visitor:{sid}` | `poc-runtime` | `poc-runtime` | Hash of `rec:{entity}:{id}` diffs + `__persona`, TTL `POC_SANDBOX_TTL_S` (`86400 s`), max 500 records |
| `redis: poc:{poc_id}:preview:{ref}:visitor:{sid}` | `poc-runtime` | `poc-runtime` | Draft preview sandbox hash, TTL `3600 s` |
| `redis: poc:lastviewed` | `poc-runtime` | Core beat (`poc.flush_views`) | Hash `{poc_id: epoch}`; Core atomically `RENAME`s before reading |
| `redis: poc:rl:{ip}:{minute}` | `poc-runtime` | `poc-runtime` | Per-IP rate-limit counter (`POC_RATE_LIMIT_PER_MIN`, default `120`) |
| `redis: poc:fit_rl:{poc_id}:{YYYY-MM-DD}` | Core (`checks`) | Core (`checks`) | Daily LLM fit-check counter (limit `5` per PoC/day) |

## 4. Request lifecycles and state machines

### 4.1 PoC site status machine

```mermaid
stateDiagram-v2
  [*] --> generating: pitch.completed or POST /startups/{id}/poc
  generating --> draft: spec generated (or cache hit)
  generating --> [*]: generation failed (no versions yet)
  draft --> live: owner POST /versions/{v}/publish
  live --> live: owner publishes newer version / rollback copy
  live --> unpublished: owner DELETE /live
  unpublished --> live: owner publishes again
  draft --> taken_down: takedown (S3 cleared, upgrades stopped)
  live --> taken_down: takedown (S3 cleared, live_demo_url=None)
  unpublished --> taken_down: takedown
  taken_down --> unpublished: clear_takedown (owner must republish)
  draft --> expired: 90d never published (or 180d idle)
  unpublished --> expired: 180d idle
  live --> expired: 180d idle (unless startup published or funded)
  expired --> draft: owner POST /restore (before purge)
  expired --> purged: 30d after expired_at (versions.purge)
```

Whenever a `PocSite` leaves `live` (`unpublish`, `takedown`, or `expire_site`), Core sets `live_version = None`, clears `Startup.live_demo_url`, deletes `poc-snapshots/{poc_id}/` from S3, and asks `poc-runtime` to drop its cached snapshot.

### 4.2 Initial spec generation, caching, and single retry

```mermaid
sequenceDiagram
  autonumber
  participant TR as Trigger (pitch.completed or POST /poc)
  participant G as generation.py + Celery (poc.generate)
  participant T as templates.pick + examples
  participant Q as quotas.py
  participant AI as ai.structured (poc_spec_generate)
  participant C as poc_spec.validate + 8 checks
  participant DB as PocSite + PocSpecVersion

  TR->>G: start_generation (check team, context exists, not generating, not taken_down)
  G->>T: pick TemplateKey from project_context.v1 + load gold examples
  G->>G: compute cache_key (template, context hash, gold example ids)
  alt cache_key already exists on THIS PoC (POC-D5)
    G->>DB: create new PocSpecVersion (edit_source=cache_hit), emit poc.cache_hit
  else cache miss
    G->>Q: check_and_consume spec_generation (5/day/user, or credit)
    G->>AI: structured call (budget 30000)
    AI-->>G: candidate poc_spec.v1
    G->>C: schema + safety + 8 code checks
    alt hard errors on attempt 1
      G->>AI: retry ONCE with hard error paths & messages
      AI-->>G: revised spec
      G->>C: re-validate
    end
    alt still hard errors or AI failed
      G->>Q: refund quota
      G->>DB: save last_generation_error + optional system_reporter
    else valid (hard_errors empty)
      G->>G: run fit-check hook (skipped cleanly if reducible AI paused)
      G->>DB: save immutable PocSpecVersion, set status=draft, audit + emit + notify poc.spec_generated
    end
  end
```

### 4.3 Visual edits, undo, and immutable version lineage

`POST /pocs/{poc_id}/edits/visual` requires `base_version == latest.version`, applies JSON Patch ops only against allow-listed paths in `visual_paths.py`, checks `template.min_records` after `sample_data` removals, validates the full resulting spec, and runs the 8 code checks before creating a new `PocSpecVersion`.

| Allowed visual patch target | Allowed ops | Guard |
|---|---|---|
| `/branding/{product_name,tagline,tone,font,logo}`, `/branding/colors/{primary,secondary,background,text}` | `replace` | Spec schema + contrast check (soft) |
| `/pages/{i}/title`, `.../blocks/{j}/(text\|label\|alt\|title\|value)`, `.../items/{k}/...`, `.../widgets/{j}/title` | `replace` | Schema + no-placeholder check (soft) |
| `/pages/{i}/nav/{show,order}`, `/pages/{i}` | `replace`, `move` (page reorder) | Reachability check (hard) |
| `/entities/{i}/label`, `/entities/{i}/fields/{j}/(label\|hidden\|required)` | `replace` | Data-binding & forms checks (hard) |
| `/personas/{i}/(name\|role_label\|avatar_color)` | `replace` | Template `required_personas` check (hard) |
| `/sample_data/{entity}/{i}[/{field}]`, `/sample_data/{entity}/-` | `replace`, `add`, `remove` | `check_min_records_after_apply` enforces `template.min_records` |

Version lineage for undo and rollback (`POC-D3`, `POC-D4`):

```mermaid
flowchart LR
  V1["v1<br/>ai_generate<br/>parent: null"] --> V2["v2<br/>visual<br/>parent: 1"]
  V2 -->|"POST /undo"| V3["v3 (copy of v1 spec)<br/>undo<br/>parent: 2"]
  V3 -->|"POST /undo again (redoes)"| V4["v4 (copy of v2 spec)<br/>undo<br/>parent: 3"]
  V4 -->|"POST /versions/2/publish"| V5["v5 (copy of v2 spec)<br/>rollback<br/>parent: 4 -> live_version"]
```

### 4.4 Patch-only AI chat edits and signed draft previews

```mermaid
stateDiagram-v2
  [*] --> previewed: valid patch (expires in 30 min)
  [*] --> invalid: patch violates schema, safety, checks, or rules (quota refunded)
  previewed --> accepted: POST /edits/chat/{id}/accept (creates PocSpecVersion)
  previewed --> rejected: POST /edits/chat/{id}/reject
  previewed --> expired: beat poc.expire_chat_previews (04:35 UTC) or base_version moved
  accepted --> [*]
  rejected --> [*]
  expired --> [*]
  invalid --> [*]
```

```mermaid
sequenceDiagram
  autonumber
  participant U as Team member
  participant API as chat_edits.py + previews.py
  participant AI as ai.structured (poc_chat_patch)
  participant S3 as S3 / MinIO
  participant RT as poc-runtime

  U->>API: POST /pocs/{id}/edits/chat {instruction (1-1000 chars), base_version}
  API->>API: verify base_version == latest, consume monthly AI edit quota (20/mo) or credit
  API->>AI: structured call (budget 6000)
  AI-->>API: declined | summary + RFC 6902 patch (<= 40 ops, <= 30 KB, add/remove/replace/move)
  API->>API: reject forbidden prefixes (/schema_version, /template, /currency), apply patch, validate + 8 checks
  alt declined or invalid
    API->>API: refund quota, record PocChatEdit (invalid) -> 422
  else valid
    API->>S3: write poc-previews/{poc_id}/c{edit_id}.json
    API-->>U: 201 PocChatEdit (status=previewed, diff, preview_spec)
    U->>API: POST /pocs/{id}/preview-link {preview_id or version}
    API-->>U: {url, expires_at} (10-min HS256 JWT, aud=poc-preview)
    U->>RT: GET /api/{poc_id}/spec?preview_token=...
    RT->>S3: read poc-previews/{poc_id}/{ref}.json (isolated 1 h sandbox)
    RT-->>U: 200 spec + preview=true (Cache-Control: no-store)
    U->>API: POST /pocs/{id}/edits/chat/{id}/accept
    API-->>U: 201 new PocSpecVersion (edit_source=chat_patch)
  end
```

### 4.5 Quality checker, fit rubric, and publish gate

```mermaid
flowchart TD
  A["Candidate or edited poc_spec.v1"] --> B["poc_spec.validate + safety.check<br/>(JSON Schema, refs, banned_terms.txt, sanitize_svg, image hosts)"]
  B -->|schema/safety error| F1["Validation fails (retry in F04 / 422 in F08, F09)"]
  B -->|ok| C["8 deterministic code checks (checks/code_checks.py)"]
  C -->|any hard check fails| HF["status = hard_fail -> publish blocked (409 poc_check_failed)"]
  C -->|hard pass, soft fails| SF{"owner passes acknowledge_soft_failures=true?"}
  SF -->|no| SB["status = soft_fail -> 409 soft_failures_unacknowledged"]
  SF -->|yes| SA["record acknowledged_soft_failures_for + audit poc.soft_failures_acknowledged"]
  C -->|all pass| P["status = pass"]
  P --> FIT{"include_fit=true or generation hook?"}
  SA --> FIT
  FIT -->|ai_budget blocks reducible| SK["fit = skipped (reason: budget)"]
  FIT -->|budget allows & <= 5/day| LLM["Check 9: poc_fit_check LLM rubric (soft)"]
```

The 8 code checks plus Check 9 (`fit`) also run in offline regression via `make qa-poc` (`crowdraise/poc/qa.py` stage `poc_spec` over 12 fixtures in `apps/ai/evals/regression/`, failing if any fixture fails or live mean drops by more than `0.3`).

### 4.6 Publishing, S3 snapshot push, and runtime invalidation

```mermaid
sequenceDiagram
  autonumber
  participant O as Startup owner
  participant PUB as publishing.py
  participant GATE as F15 publish_gate
  participant S3 as S3 / MinIO
  participant RT as poc-runtime

  O->>PUB: POST /pocs/{id}/versions/{v}/publish {acknowledge_soft_failures?}
  PUB->>PUB: reject taken_down/generating/expired (409); idempotent if already live on v
  PUB->>S3: validate_publish_assets (owned, clean PNG/JPEG Documents, else 409 asset_unavailable)
  alt v != latest version
    PUB->>PUB: create rollback copy version first (POC-D3)
  end
  PUB->>GATE: run/check CheckReport (409 poc_check_failed or 409 soft_failures_unacknowledged)
  PUB->>PUB: set status=live, live_version, snapshot_pending=true, recompute expiry,<br/>startups.set_live_demo_url, audit poc.published, emit + notify poc.live
  Note over PUB,S3: on_commit enqueues poc.push_snapshot
  PUB->>S3: copy clean assets to poc-snapshots/{id}/assets/{file_id} + write live.json
  PUB->>RT: POST /internal/snapshots/{id}/refresh (60s service JWT)
  alt runtime unreachable
    PUB->>PUB: keep snapshot_pending=true, retry task (10s, 30s, 120s, 600s, 1800s backoff)
  else ok
    PUB->>PUB: set snapshot_pending=false
  end
```

### 4.7 Visitor sandbox and server-side flow execution

```mermaid
sequenceDiagram
  autonumber
  participant V as Visitor browser
  participant RT as poc-runtime (FastAPI)
  participant ENG as packages/poc-spec (run_flow)
  participant RD as Redis
  participant S3 as S3 / MinIO

  V->>RT: GET /api/{poc_id}/spec (or CRUD /sandbox/*, POST /flows/{flow_key}/run)
  RT->>RD: INCR poc:rl:{ip}:{minute} (429 rate_limited if > 120/min)
  RT->>RT: resolve or mint 128-bit poc_sid cookie
  RT->>RD: GET poc:{poc_id}:snapshot
  alt cache miss
    RT->>S3: read poc-snapshots/{poc_id}/live.json
    RT->>RD: SETEX 300s
  end
  RT->>RD: HSET poc:lastviewed {poc_id} epoch (debounced)
  alt POST /api/{poc_id}/flows/{flow_key}/run
    RT->>RD: HGETALL poc:{poc_id}:visitor:{sid}
    RT->>ENG: run_flow(spec, flow_key, inputs, context, BufferedRedisSandboxState)
    Note over ENG: Steps: compute, create_record, update_record,<br/>navigate, show_toast, simulate_payment, simulate_login
    alt step fails, validation fails, or > 500 changes / 8 KB record
      ENG-->>RT: FlowResult(ok=false, error)
      RT-->>V: 422 flow_failed / 409 sandbox_full (buffered writes discarded)
    else all steps succeed
      ENG-->>RT: FlowResult(ok=true, effects)
      RT->>RD: atomic pipeline HSET pending_sets + EXPIRE
      RT-->>V: 200 {ok: true, effects, persona}
    end
  end
```

### 4.8 Quota and prepaid credit decision tree

```mermaid
flowchart TD
  A["quotas.check_and_consume(user, poc, kind)"] --> B["Lock PocUsage row for period<br/>(YYYY-MM-DD for generation, YYYY-MM for AI edit)"]
  B --> C{"used < free limit?<br/>(5 gen/day/user or 20 edits/mo/PoC)"}
  C -->|yes| D["increment counter -> allow (charged_credit=false)"]
  C -->|no| E{"CHARGING_ENABLED=true AND<br/>credit_spender registered?"}
  E -->|yes| F["call credit_spender -> increment credits_spent -> allow (charged_credit=true)"]
  E -->|no| G["emit + notify poc.quota_exceeded -> raise 429 poc_quota_exceeded"]
```

If downstream AI generation or chat-patch validation fails after consumption, `quotas.refund(...)` decrements the counter (or invokes the registered credit refund callback).

### 4.9 Custom container upgrade tier (`PocUpgrade` state machine and proxy)

```mermaid
stateDiagram-v2
  [*] --> requested: owner POST /upgrade (UPGRADE_TIER_ENABLED=true, max 3/mo)
  [*] --> approved: credit gate succeeds immediately
  requested --> approved: admin decide_upgrade(approve)
  requested --> rejected: admin decide_upgrade(reject)
  approved --> building: job poc.upgrade_build (codegen + AST/bandit scan passed)
  approved --> failed: codegen, AST/bandit scan, or scanner unavailable
  building --> running: poc_containers.build + run (7d TTL)
  building --> failed: container provider error
  running --> scaled_to_zero: beat poc.upgrade_idle (15 min idle)
  scaled_to_zero --> running: visitor request wakes container
  running --> expired: beat poc.upgrade_expire (after expires_at; 1 renewal allowed)
  scaled_to_zero --> expired: beat poc.upgrade_expire
  requested --> [*]: owner DELETE /upgrade
  rejected --> [*]
  failed --> [*]
  expired --> [*]
```

```mermaid
sequenceDiagram
  autonumber
  participant O as Startup owner
  participant UP as upgrades.py + poc.upgrade_build
  participant AI as ai.structured (poc_upgrade_codegen)
  participant SC as AST + bandit scanner
  participant CT as poc_containers provider
  participant S3 as S3 / MinIO
  participant RT as poc-runtime (/custom proxy)

  O->>UP: POST /pocs/{id}/upgrade {base_version}
  UP->>UP: check UPGRADE_TIER_ENABLED, <= 3/user/mo, no active upgrade
  UP->>AI: generate code bundle (<= 40 files, <= 300 KB)
  UP->>SC: enforce allowed extensions (.py/.html/.js/.css/.json/.txt/.svg),<br/>deny subprocess/socket/requests/eval/exec, run bandit (fail closed)
  UP->>CT: build & run(cpu=0.5, memory_mb=512, network="none")
  UP->>S3: write poc-snapshots/{poc_id}/upgrade.json {upstream_url, expires_at}
  UP->>RT: refresh runtime cache
  Note over RT: Visitor GET|POST|PATCH /{poc_id}/custom/* (405 others):<br/>256 KB req / 5 MB resp cap, 30 s timeout, hop-by-hop/cookie/auth headers stripped
```

### 4.10 Idle expiry, 7-day warning, restore, and 30-day purge

```mermaid
flowchart TD
  V["poc.flush_views (every 5 min)<br/>& edit/publish hooks"] --> R["expiry.recompute(poc)"]
  R --> N{"never published?"}
  N -->|yes| E1["expires_at = last_edited_or_created + 90 days"]
  N -->|no| L{"live AND startup<br/>published or funded?"}
  L -->|yes| E2["expires_at = null (no expiry)"]
  L -->|no| E3["expires_at = max(last_viewed_at, last_edited_at, published_at) + 180 days"]
  D["Daily beat poc.expiry_daily (03:30 UTC)"] --> A["Active (draft/live/unpublished) within 7d & unwarned"]
  A --> A1["set expiry_warned_at, emit + notify poc.expiring"]
  D --> B["Active past expires_at"]
  B --> B1["expire_site: status=expired, clear S3 + live_demo_url, emit + notify poc.expired"]
  D --> C["Expired >= 30 days ago (purged_at is null)"]
  C --> C1["versions.purge(poc): delete PocSpecVersion rows, set purged_at, audit poc.purged<br/>(POST /restore now returns 409 poc_purged)"]
```

## 5. Concept guide

**Runtime isolation and security headers.** `apps/poc-runtime` shares zero database credentials or Django code with Core (`assert_no_database_credentials()` aborts startup if `DATABASE_URL` is set) and uses S3 credentials scoped read-only to `poc-snapshots/` and `poc-previews/`. `SecurityHeadersMiddleware` strips any CORS headers and attaches `Content-Security-Policy: default-src 'self'; connect-src 'self'; form-action 'self'; img-src 'self' https://images.unsplash.com https://images.pexels.com data:; style-src 'self' 'unsafe-inline'; script-src 'self'; frame-ancestors <WEB_ORIGIN>`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, and `Cross-Origin-Resource-Policy: same-origin`. Visitor state uses a single `poc_sid` cookie (`HttpOnly; Secure; SameSite=None; Partitioned` in production; `SameSite=Lax` without `Secure` when `POC_COOKIE_DEV=true`).

**One flow and JSONLogic engine (`POC-D1`).** `packages/poc-spec` executes the 7 flow step types (`compute`, `create_record`, `update_record`, `navigate`, `show_toast`, `simulate_payment`, `simulate_login`), entity field validation (`boolean`, `date`, `enum`, `reference`, etc.), and an allow-listed JSONLogic subset (`==`, `===`, `!=`, `!==`, `<`, `<=`, `>`, `>=`, `and`, `or`, `!`, `!!`, `+`, `-`, `*`, `/`, `%`, `in`, `var`, `if`, `cat`). Neither `apps/web` nor `apps/poc-web` evaluates flows locally, so publish checks and visitor runs always match.

**Canonical schema sync.** `packages/poc-spec/poc_spec/schema/poc_spec.v1.json` is the single source of truth and is mirrored to `packages/schemas/poc/poc_spec.v1.json`; `scripts/sync_poc_schema.py --check` runs in `make lint`.

**Team roles and 404 non-enumeration.** `StartupMember` supports `owner` and up to `10` `editor`s (any `active` user role). Outsiders get `404 not_found` *before* body validation on all Studio/member routes; editors calling owner-only endpoints get `403 forbidden_role`; invalid/missing/unpublished/taken-down/expired demos or bad `preview_token`s on `poc-runtime` return `404 poc_not_available`.

**8 deterministic checks + Check 9 fit rubric (`POC-F15`).**

| # | Check | Severity | Verifies |
|---|---|---|---|
| 1 | Reachability | `hard` | Every page is reachable from navigation or flow `navigate` steps |
| 2 | Data bindings | `hard` | Components reference valid entity keys, field keys, and flows |
| 3 | Records valid | `hard` | Sample records pass field type coercion and entity constraints |
| 4 | No placeholder data | `soft` | Flags lorem ipsum, TBD, and generic placeholder text |
| 5 | Flows run | `hard` | Executes every declared flow against sample data via `packages/poc-spec` |
| 6 | Template conformance | `hard` | Meets `PocTemplate` `required_pages`, `required_flows`, `min_records`, and `required_personas` |
| 7 | Forms and logins | `hard` | Forms bind valid fields/flows; no unprompted login gates blocking entry |
| 8 | Contrast | `soft` | Theme colors meet contrast checks (`checks/contrast.py`) |
| 9 | Product fit (`include_fit=true`) | `soft` | Optional `poc_fit_check` LLM rubric against `project_context.v1` (5/day/PoC; skips when `ai_budget` pauses `reducible` tasks) |

**Audit actions, domain events, and notifications.**
- Audit (`audit.record`): `poc.member_added`, `poc.member_removed`, `poc.spec_generated`, `poc.version_created`, `poc.visual_edit`, `poc.chat_previewed`, `poc.chat_accepted`, `poc.chat_rejected`, `poc.soft_failures_acknowledged`, `poc.published`, `poc.unpublished`, `poc.taken_down`, `poc.takedown_cleared`, `poc.restored`, `poc.purged`, `poc.upgrade_requested`, `poc.upgrade_approved`, `poc.upgrade_rejected`, `poc.upgrade_renewed`, `poc.upgrade_cancelled`.
- Outbox events (`events.emit`): `poc.member_added`, `poc.member_removed`, `poc.spec_generated`, `poc.cache_hit`, `poc.version_created`, `poc.edit_previewed`, `poc.edit_accepted`, `poc.edit_rejected`, `poc.live`, `poc.unpublished`, `poc.taken_down`, `poc.takedown_cleared`, `poc.expiring`, `poc.expired`, `poc.restored`, `poc.quota_exceeded`, `poc.upgrade_requested`, `poc.upgrade_approved`, `poc.upgrade_rejected`, `poc.upgrade_started`, `poc.upgrade_expired`.
- Notifications (`notify()`): `startup.member_invited`, `poc.spec_generated`, `poc.edit_accepted`, `poc.live`, `poc.taken_down`, `poc.expiring`, `poc.expired`, `poc.quota_exceeded`, `poc.upgrade_approved`, `poc.upgrade_rejected`, `poc.upgrade_started`, `poc.upgrade_expired`.

## 6. Endpoint reference

### 6.1 Core Studio REST API (`/api/v1/...`, requires `IsActiveUser`)

| Method and path | Access | Purpose |
|---|---|---|
| `GET/POST /startups/{startup_id}/members`, `DELETE .../members/{user_id}` | Team / Owner | List team, invite active user as `editor` (`202`), remove editor (`204`) |
| `GET/POST /startups/{startup_id}/poc` | Team | Retrieve PoC summary + quota + latest check, or start `poc.generate` (`202`) |
| `GET /pocs/{poc_id}/versions`, `GET /pocs/{poc_id}/versions/{v}` | Team | Cursor-paginated version list, or full spec + `check_report` for `v` |
| `POST /pocs/{poc_id}/undo` | Team | Append a new version copying `latest.parent_version`'s spec |
| `POST /pocs/{poc_id}/preview-link` | Team | Create S3 preview snapshot and mint 10-min HS256 `preview_token` |
| `POST /pocs/{poc_id}/edits/visual` | Team | Apply allow-listed JSON Patch ops against `base_version` (`201`) |
| `GET/POST /pocs/{poc_id}/edits/chat`, `POST .../chat/{preview_id}/accept\|reject` | Team | List/create patch-only AI chat edit previews, accept into version (`201`), or reject |
| `GET/POST /pocs/{poc_id}/check` | Team | Read stored `check_report` or recompute (`include_fit=true` runs Check 9) |
| `POST /pocs/{poc_id}/versions/{v}/publish`, `DELETE /pocs/{poc_id}/live`, `POST /pocs/{poc_id}/restore` | Owner | Publish (creating `rollback` copy if needed), unpublish, or restore `expired` PoC |
| `GET/POST/DELETE /pocs/{poc_id}/upgrade`, `POST /pocs/{poc_id}/upgrade/renew` | Owner | Inspect, request, cancel, or renew custom container upgrade (behind `UPGRADE_TIER_ENABLED`) |

### 6.2 Isolated `poc-runtime` HTTP API (`POC_BASE_URL`)

| Method and path | Purpose |
|---|---|
| `GET /health`, `GET /health/ready` | Liveness and Redis + S3 readiness probe |
| `GET /api/{poc_id}/spec[?preview_token=…]` | Serve live snapshot or signed draft preview (`Cache-Control: no-store`); sets `poc_sid` |
| `GET/POST /api/{poc_id}/sandbox/{entity}`, `PATCH .../sandbox/{entity}/{record_id}` | List merged sample + visitor records, create (`201`), or patch in visitor's Redis hash |
| `POST /api/{poc_id}/sandbox/reset`, `GET .../sandbox/state`, `PUT .../sandbox/persona` | Reset visitor sandbox (`204`), read state (`max 500`), or switch persona |
| `POST /api/{poc_id}/flows/{flow_key}/run` | Execute server-side flow via `packages/poc-spec`; return ordered `effects` |
| `GET /api/{poc_id}/assets/{file_id}` | Serve published clean PNG/JPEG asset (`Cache-Control: public, max-age=300`) |
| `POST /internal/snapshots/{poc_id}/refresh` | Invalidate cached snapshot & upgrade config (service JWT `iss=core`, `aud=poc-runtime`) |
| `GET\|POST\|PATCH /{poc_id}/custom[/{subpath}]` | Reverse proxy to running upgrade container (`405` on other methods) |
| `GET /{poc_id}[/{subpath}]`, `GET /assets/{asset_path}` | Serve built `apps/poc-web` SPA (`POC_WEB_DIST_DIR`) or 503 `"PoC web app not built"` |

**Domain error codes** (from `poc/api/serializers.py` and `apps/poc-runtime`): `member_limit_reached`, `cannot_remove_owner`, `context_missing`, `generation_in_progress`, `poc_taken_down`, `poc_spec_invalid`, `nothing_to_undo`, `stale_base_version`, `poc_purged`, `path_not_allowed`, `patch_invalid`, `poc_not_editable`, `chat_patch_invalid`, `chat_request_declined`, `preview_expired`, `preview_not_pending`, `poc_quota_exceeded`, `poc_not_publishable`, `asset_unavailable`, `not_live`, `not_expired`, `feature_disabled`, `upgrade_already_active`, `upgrade_quota_exceeded`, `poc_not_upgradable`, `already_renewed`, `illegal_transition`, `poc_check_failed`, `soft_failures_unacknowledged`, plus runtime `poc_not_available`, `sandbox_full`, `flow_failed`, `rate_limited`, `payload_too_large`, and `upstream_unavailable`.

## 7. Configuration, scheduled work, testing

**Environment variables & platform settings:** `POC_BASE_URL` (default `https://poc.crowdraise.app`), `POC_RUNTIME_URL` (Core → runtime), `POC_PREVIEW_SIGNING_KEY` (base64 32-byte HS256 key shared by Core & `poc-runtime`), `POC_PREVIEW_TTL_S` (`600`), `POC_IMAGE_HOST_ALLOWLIST` (`images.unsplash.com,images.pexels.com`), `POC_WEB_DIST_DIR`, `POC_COOKIE_DEV`, `POC_RATE_LIMIT_PER_MIN` (`120`), `POC_SANDBOX_TTL_S` (`86400`), `POC_SANDBOX_MAX_CHANGES` (`500`), `POC_GENERATIONS_PER_DAY` (`5`), `POC_AI_EDITS_PER_MONTH` (`20`), and `AI_MODEL_POC_{SPEC_GENERATE,CHAT_PATCH,FIT_CHECK,UPGRADE_CODEGEN}`. Platform settings used: `UPGRADE_TIER_ENABLED` (default `false`), `CHARGING_ENABLED` (default `false`), and `AI_MONTHLY_BUDGET`.

**Celery beat schedule** (`apps/core/config/celery.py`):

| Task | Schedule | Purpose |
|---|---|---|
| `poc.flush_views` | every 5 min (`300 s`) | Atomically `RENAME` `poc:lastviewed`, update `PocSite.last_viewed_at`, recompute `expires_at` |
| `poc.upgrade_idle` | every 10 min (`600 s`) | Scale idle running upgrade containers to zero after 15 min |
| `poc.upgrade_expire` | hourly at `:15` | Destroy expired upgrade containers and remove `upgrade.json` |
| `poc.expiry_daily` | 03:30 UTC daily | Send 7-day warnings, expire overdue PoCs, purge versions 30d after `expired_at` |
| `poc.sweep_previews` | 04:30 UTC daily | Delete `poc-previews/` S3 objects older than 24 h |
| `poc.expire_chat_previews` | 04:35 UTC daily | Mark stale `PocChatEdit(status=previewed)` rows as `expired` |

**Commands:**

```sh
make up                  # Postgres, Redis, Chroma, ClamAV, MinIO, Mailpit
make up-app              # also core, worker, beat, ai, realtime, poc-runtime
make test-poc-runtime    # apps/poc-runtime pytest (unsets DATABASE_URL)
make qa-poc              # offline QA stage poc_spec across 12 regression fixtures
make lint                # ruff + mypy + python3 scripts/sync_poc_schema.py --check
cd apps/core && uv run pytest crowdraise/poc/tests -q
cd packages/poc-spec && uv run pytest -q
```

Management commands (`cd apps/core && uv run python manage.py ...`): `poc_seed_templates`, `poc_validate_spec <file.json>`, `poc_examples_review`, and `poc_qa_accept_baseline`. The full test catalogue (`POC-T01` to `POC-T98`) is in `docs/05-poc/tests/README.md`.

## 8. Known gaps and things to check

- **Frontend apps/screens are not built yet:** `apps/poc-web` (`POC-F07`) does not exist in this repo yet—`GET /{poc_id}` on `poc-runtime` returns 503 `"PoC web app not built"` unless `POC_WEB_DIST_DIR` points to a built bundle. `apps/web` also does not yet include PoC Studio (`POC-F13`) or the team members / pitch-page embed UI (`POC-F14`).
- **Real container provider is not wired:** `poc_containers` registers `real=None` (`FakePocContainers` only), and `UPGRADE_TIER_ENABLED` defaults to `false`.
- **All 25 reference examples are still `candidate`:** Every entry in `crowdraise/poc/examples/index.json` has `"status": "candidate"`; none has been human-promoted via `poc_examples_review` to `"gold"`, so `poc_spec_generate` currently uses template defaults without gold examples (`POC-D6`).
- **Cross-module callers not wired yet:** `poc.register_system_reporter` is a no-op until `ADMN-F04`; admin takedown (`poc.takedown` / `clear_takedown`) and upgrade approval (`list_upgrade_requests` / `decide_upgrade`) await `ADMN-F12`; prepaid over-quota credits (`poc.register_credit_spender`) await `MKT-F06`.
- **Content safety is lexical and structural:** `packages/poc-spec` enforces `banned_terms.txt`, URL/image host allow-lists, and SVG sanitization; no ML moderation classifier is registered on `safety.register_content_check`.
- **Live LLM path untested here:** `make qa-live` and live `poc_spec_generate` / `poc_chat_patch` / `poc_fit_check` require a real `ANTHROPIC_API_KEY` and were not run for this document.
