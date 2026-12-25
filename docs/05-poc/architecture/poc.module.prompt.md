# Module: PoC Runtime & Studio (POC)

## 0. Instructions to the Implementer
All features of this module are implemented and tested. Do not add features. Your job: run a few end-to-end pipeline checks across the features, finalise the architecture file, and write the module report.
Before starting, confirm that every backend feature in `progress.md` is ✅ **and** that the POC test README (`tests/README.md`) row is ✅ with its gate met (POC-T01 … POC-T98 passing). Rows marked FE are the frontend engineer's and are not checked. If anything is missing, stop and report.
The module's tests live in `tests/README.md` (A-33). This file adds only the cross-feature pipeline checks in Section 4.

## 1. Module Overview
POC gives every pitch a clickable demo without a backend per startup. The AI writes a small structured spec (`poc_spec.v1`); one shared runtime renders it on a separate origin with a throwaway sandbox per visitor; the founder and the team edit it (free visual edits, patch-only AI chat edits), version it, undo, roll back and publish it, within quotas and the AI budget. A spec checker stops broken demos, and a flag-gated upgrade tier can run real generated code in isolated containers (off by default).

### Final public interface
- **HTTP, Core (`/api/v1`, team members; others get 404)**: `POST|GET /startups/{id}/poc`, `GET|POST /startups/{id}/members`, `DELETE /startups/{id}/members/{user_id}`, `GET /pocs/{poc_id}/versions[/{v}]`, `POST /pocs/{poc_id}/undo`, `POST /pocs/{poc_id}/edits/visual`, `POST|GET /pocs/{poc_id}/edits/chat`, `POST /pocs/{poc_id}/edits/chat/{preview_id}/accept|reject`, `POST /pocs/{poc_id}/preview-link`, `POST /pocs/{poc_id}/versions/{v}/publish`, `DELETE /pocs/{poc_id}/live`, `POST /pocs/{poc_id}/restore`, `GET|POST /pocs/{poc_id}/check`, and (flag) `POST|GET|DELETE /pocs/{poc_id}/upgrade`, `POST /pocs/{poc_id}/upgrade/renew`.
- **HTTP, runtime (PoC origin, public)**: `GET /{poc_id}`, `GET /api/{poc_id}/spec`, `GET|POST|PATCH /api/{poc_id}/sandbox/{entity}[/{record_id}]`, `POST /api/{poc_id}/sandbox/reset`, `GET /api/{poc_id}/sandbox/state`, `PUT /api/{poc_id}/sandbox/persona`, `POST /api/{poc_id}/flows/{flow_key}/run`, `GET /api/{poc_id}/assets/{file_id}`, `ANY /{poc_id}/custom/*` (upgrade tier), `GET /health`; internal `POST /internal/snapshots/{poc_id}/refresh`. Full contract: `architecture/poc-module.md` §4 (the frontend engineer builds `apps/poc-web` on it).
- **Python**: `poc.takedown`, `poc.clear_takedown`, `poc.register_credit_spender`, `poc.register_system_reporter`, `poc.list_upgrade_requests`, `poc.decide_upgrade`, `members.is_team_member/is_owner`, `startups.is_team_member`, `versions.create/register_checker`, `generation.register_checker`, `publishing.register_gate`, `quotas.check_and_consume/usage`, `templates.pick`, `examples.load`, `spec.validate`, package `poc_spec` (schema, validator, safety, `run_flow`, `InMemoryState`).
- **Events**: `poc.spec_generated`, `poc.cache_hit`, `poc.version_created`, `poc.edit_previewed`, `poc.edit_accepted`, `poc.edit_rejected`, `poc.live`, `poc.unpublished`, `poc.taken_down`, `poc.takedown_cleared`, `poc.expiring`, `poc.expired`, `poc.restored`, `poc.member_added`, `poc.member_removed`, `poc.upgrade_requested|approved|rejected|started|expired`, `poc.quota_exceeded`.
- **Commands and tasks**: `poc_seed_templates`, `poc_validate_spec`, `poc_examples_review`, `poc_qa_accept_baseline`, `make qa-poc`; beat: `poc.expiry_daily`, `poc.flush_views`, `poc.sweep_previews`, `poc.expire_chat_previews`, `poc.upgrade_idle`, `poc.upgrade_expire`.

### How other modules consume it
PITCH shows `startup.live_demo_url` (set by POC) and `poc_url`; ADMN-F04 reads PoC sites as moderation targets, registers `poc.register_system_reporter`, and calls `poc.takedown`/`poc.clear_takedown`; ADMN-F12 lists and decides upgrades; MKT-F06 registers the credit spender; MATCH uses the live-demo badge. The frontend engineer builds the Studio, team screen, pitch-page embed and `apps/poc-web` on the OpenAPI schema and the runtime contract.

## 2. Feature Index

| Order | ID | Feature | Prompt file |
|---|---|---|---|
| 1 | POC-F01 | PoC spec schema, validator and safety check | [features/POC-F01-poc-spec-schema-validator-and-safety-check.prompt.md](features/POC-F01-poc-spec-schema-validator-and-safety-check.prompt.md) |
| 2 | POC-F02 | Product-type templates | [features/POC-F02-product-type-templates.prompt.md](features/POC-F02-product-type-templates.prompt.md) |
| 3 | POC-F03 | Startup team members | [features/POC-F03-startup-team-members.prompt.md](features/POC-F03-startup-team-members.prompt.md) |
| 4 | POC-F04 | Spec generation with cache | [features/POC-F04-spec-generation-with-cache.prompt.md](features/POC-F04-spec-generation-with-cache.prompt.md) |
| 5 | POC-F05 | Versions, undo and rollback | [features/POC-F05-versions-undo-and-rollback.prompt.md](features/POC-F05-versions-undo-and-rollback.prompt.md) |
| 6 | POC-F06 | Runtime API and per-visitor sandbox | [features/POC-F06-runtime-api-and-per-visitor-sandbox.prompt.md](features/POC-F06-runtime-api-and-per-visitor-sandbox.prompt.md) |
| — | POC-F07 | Web generic PoC runtime renderer | frontend engineer (A-31) |
| 7 | POC-F08 | Visual edits | [features/POC-F08-visual-edits.prompt.md](features/POC-F08-visual-edits.prompt.md) |
| 8 | POC-F09 | Patch-only AI chat edits | [features/POC-F09-patch-only-ai-chat-edits.prompt.md](features/POC-F09-patch-only-ai-chat-edits.prompt.md) |
| 9 | POC-F10 | Publish, unpublish, takedown and expiry | [features/POC-F10-publish-unpublish-takedown-and-expiry.prompt.md](features/POC-F10-publish-unpublish-takedown-and-expiry.prompt.md) |
| 10 | POC-F11 | Quotas, usage meter and credit slot | [features/POC-F11-quotas-usage-meter-and-credit-slot.prompt.md](features/POC-F11-quotas-usage-meter-and-credit-slot.prompt.md) |
| 11 | POC-F12 | Upgrade tier behind a flag | [features/POC-F12-upgrade-tier-behind-a-flag.prompt.md](features/POC-F12-upgrade-tier-behind-a-flag.prompt.md) |
| — | POC-F13 | Web PoC Studio | frontend engineer (A-31) |
| — | POC-F14 | Web team members and pitch-page embed | frontend engineer (A-31) |
| 12 | POC-F15 | PoC spec checker and fit check | [features/POC-F15-poc-spec-checker-and-fit-check.prompt.md](features/POC-F15-poc-spec-checker-and-fit-check.prompt.md) |
| — | Tests | POC test README | [tests/README.md](tests/README.md) |

## 3. Final Architecture

Update `architecture/poc-module.md` so every node is ✅ and matches the code, then copy its component and ER diagrams here. The major flows to show:

```mermaid
sequenceDiagram
  title Flow A: pitch → PoC draft → edit → publish → visitor
  participant P as pitch.completed
  participant G as poc.generate job
  participant T as Team (Studio)
  participant C as Core
  participant S3 as S3
  participant R as poc-runtime
  participant V as Visitor
  P->>G: first time only
  G->>C: spec v1 (checked)
  T->>C: visual edit / chat preview → accept
  T->>C: publish (owner)
  C->>S3: live.json
  C->>R: refresh (service JWT)
  V->>R: spec, sandbox, flows
```

```mermaid
sequenceDiagram
  title Flow B: chat edit under quota and budget
  participant T as Team member
  participant Q as quotas
  participant AI as ai.structured
  participant K as checker
  T->>Q: check_and_consume ai_edit
  Q->>AI: poc_chat_patch
  AI-->>K: patch applied in memory + checks 1-8
  K-->>T: preview + report (nothing saved)
  T->>T: accept → new version
```

## 4. Full-Pipeline Test Plan

Write these in `apps/core/crowdraise/poc/tests/pipeline/` (Core-driven, with the runtime as an ASGI app against Compose Redis and MinIO, FakeLLM everywhere). Reuse the README fixtures.

| ID | Scenario | Steps | Expected result |
|---|---|---|---|
| P01 | Pitch to live demo | Complete a pitch (event), run the job, publish v1 as owner, visitor fetches spec and runs the first required flow | Valid spec, checks pass, snapshot served, flow effects returned, `startup.live_demo_url` set, PITCH's public detail returns `poc_url` |
| P02 | Cache end to end | Regenerate unchanged; change the pitch and regenerate | First: `cache_hit`, FakeLLM calls unchanged, no quota; second: AI call, new cache key |
| P03 | Edit loop | Visual edit, chat preview/accept, undo, undo, rollback publish | Versions strictly increasing and immutable; one live version; every change has parent and source; AI label correct |
| P04 | Visitor isolation | Two visitors mutate sandboxes through forms and flows; owner republishes; one resets | No cross-visitor leakage, published spec unchanged, reset restores sample data, republish does not wipe a visitor's overlay unexpectedly (document the behaviour) |
| P05 | Quota and budget interplay | Reach the monthly edit limit; then drop the AI budget to `degrade_1`; then charging on with a spender | 429 at 21, `ai_paused` for new AI calls but cache hits and visual edits work, credit path works only with charging on |
| P06 | Safety stack | Feed a hostile spec (script text, outside image, bad JSONLogic) through generation, visual edit, chat patch and upgrade code | Rejected at each entry point with specific codes; nothing stored, published or run |
| P07 | Takedown and expiry across modules | Publish; call `poc.takedown`; try publish; clear; expire with time travel; restore; purge | Public URL 404 after takedown, republish blocked, notifications sent, restore/purge windows honoured, `live_demo_url` cleared whenever the PoC stops being live |
| P08 | Checker gate across features | Generate a spec with a soft finding; chat edit breaks a flow; publish without and with acknowledgement; hard failure | Preview shows failing report; publish blocked/acknowledged as specified; hard never acknowledgeable |
| P09 | Upgrade tier lifecycle | Flag off → 403; flag on → request, approve, build with fake provider, proxy, idle, renew, expire; takedown mid-run | Fail-closed behaviour, isolation arguments recorded, tier returns to default, no container left in the fake |
| P10 | Runtime independence | Run the runtime with Core stopped and Postgres stopped | Published demos keep working from S3 and Redis; refresh and publishing fail cleanly; runtime health stays 200 |
| P11 | Notifications and PII | Run P01–P09 and scan audit rows, outbox payloads and logs | No emails, names, instruction text or spec content in audit/events; mandatory takedown email present |
| P12 | OpenAPI contract | Fetch `/api/v1/schema` | Every Core POC endpoint listed with request/response schemas and the error examples named in the feature files |
| P13 | Regression | Run the full backend suite (`make test`) and `make qa-poc` | All pass |

## 5. Implementation Steps
1. Write the pipeline checks above, reusing the README fixtures.
2. Run them. For each failure, find the real defect, fix it in the owning feature's code in the smallest way, and add a regression test next to that feature's README tests (ID `POC-T9x+`, continuing after T98).
3. Re-run until the pipeline checks and the full suite are green.
4. Update `architecture/poc-module.md` (everything ✅), `progress.md` (module row ✅) and fill the report below.

## 6. Definition of Done
- [x] Test README gate met (POC-T01 … POC-T98)
- [x] Pipeline checks P01–P13 written and passing
- [x] Full suite for all modules passing
- [x] Module architecture file shows everything ✅ and matches the code
- [x] Module Implementation Report (below) filled with real output

## 7. Module Implementation Report

### Final Folder Structure, Configuration, and Environment Variables
- **`packages/poc-spec/`**:
  - `poc_spec/schema/poc_spec.v1.json`: canonical `poc_spec.v1` JSON Schema (synced to `packages/schemas/poc/poc_spec.v1.json` via `scripts/sync_poc_schema.py`).
  - `poc_spec/validate.py`, `poc_spec/safety.py`, `poc_spec/data/banned_terms.txt`, `poc_spec/jsonlogic.py`, `poc_spec/engine.py`, `poc_spec/errors.py`.
  - `poc_spec/fixtures/{valid,invalid,expected.json}` and `tests/test_engine.py`.
- **`apps/core/crowdraise/poc/`**:
  - `models.py` + `migrations/0001`..`0007`: `PocTemplate`, `StartupMember`, `PocSite`, `PocSpecVersion`, `PocChatEdit`, `PocUsage`, `PocUpgrade`.
  - `access.py`, `members.py`, `spec.py`, `templates.py`, `examples.py`, `generation.py`, `versions.py`, `visual.py`, `visual_paths.py`, `chat_edits.py`, `quotas.py`, `previews.py`, `publishing.py`, `expiry.py`, `upgrades.py`, `containers.py`, `runtime_client.py`, `reporting.py`, `qa.py`, `events.py`, `jobs.py`, `tasks.py`, `seeds.py`.
  - `checks/`: `__init__.py`, `code_checks.py`, `contrast.py`, `fit.py`.
  - `api/`: `urls.py`, `views.py`, `serializers.py`.
  - `management/commands/`: `poc_seed_templates.py`, `poc_validate_spec.py`, `poc_examples_review.py`, `poc_qa_accept_baseline.py`.
  - `templates/` (10 product-type JSON templates) and `examples/` (`index.json` + 23 example specs across 10 industries).
  - `tests/`: `conftest.py`, `factories.py`, `test_*.py` (`POC-T01`..`T98` Core tests), and `tests/pipeline/test_poc_pipeline.py` (`P01`..`P12`).
- **`apps/poc-runtime/`**:
  - `app/`: `config.py` (enforces `assert_no_database_credentials()`), `main.py`, `sandbox.py`, `security.py`, `service_jwt.py`, `storage.py`, `errors.py`, `logging.py`.
  - `tests/`: `conftest.py`, `test_runtime_spec_and_headers.py`, `test_runtime_sandbox_and_flows.py`, `test_runtime_custom_proxy.py`.
- **Key Environment Variables** (`infra/.env.example`):
  - `POC_RUNTIME_BASE_URL`, `POC_PREVIEW_SIGNING_KEY`, `POC_COOKIE_DEV`, `POC_PUBLIC_DOMAIN`, `POC_STATIC_ROOT`.
  - `PROVIDER_POC_RUNTIME`, `PROVIDER_POC_CONTAINERS`, `POC_CONTAINER_RUNNER_URL`.
  - Feature/platform settings: `UPGRADE_TIER_ENABLED` (default `false`), `CHARGING_ENABLED` (default `false`).

### Pipeline Check Commands and Real Results
- **POC pipeline checks (`P01`–`P12`)**:
  `cd apps/core && set -a && source ../../infra/.env && set +a && uv run pytest crowdraise/poc/tests/pipeline/ -q` → **`12 passed in 5.43s`**
- **POC Core suite (`POC-T01`–`T98` Core + `P01`–`P12`)**:
  `cd apps/core && set -a && source ../../infra/.env && set +a && uv run pytest crowdraise/poc/tests/ -q` → **`95 passed in 27.34s`**
- **POC runtime suite (`POC-T53`–`T59`, `T61`, `T63`–`T67`, `T86`)**:
  `set -a && source infra/.env && set +a && make test-poc-runtime` → **`14 passed in 1.36s`**
- **POC spec engine (`POC-T60`)**:
  `uv run --project apps/core pytest packages/poc-spec/tests -q` → **`1 passed in 0.12s`**
- **Full Core suite (`P13`)**:
  `AUTH_COOKIE_SECURE=true PITCH_DEMO_FAKE_COMPLETE=false make test-core` → **`1200 passed in 193.77s (0:03:13)`**
- **AI & Realtime suites (`P13`)**:
  `make test-ai` → **`85 passed, 18 deselected in 0.50s`**; `make test-rt` → **`44 passed in 6.60s`**
- **QA gate & lint**:
  `make qa-poc` → **all 12 fixtures `PASS`, `gate_passed=True`**; `make lint` → **all ruff, mypy, schema sync, and env checks passed**.

### Integration Points with Other Modules
- **PITCH (`crowdraise.startups`)**: Subscribes to `pitch.completed` via `poc.events`; `Startup.live_demo_url` is updated on publish (`publishing.py`) and cleared on unpublish/takedown/expiry; public pitch detail reads `live_demo_url`.
- **PLAT**:
  - `poc.reporting` registers the `poc` system-status reporter and per-user/overall usage metrics.
  - `poc.quotas` calls the registered credit spender slot when `CHARGING_ENABLED=true`.
  - `poc.qa` registers the `poc_spec` stage with `startups.qa` (`make qa-poc`).
  - `poc.checks.register_hooks()` hooks deterministic & fit checks into `generation`, `versions`, and `publishing.register_gate(checks.publish_gate)`.
  - `poc.tasks` schedules 6 Celery Beat tasks (`poc.expiry_daily`, `poc.flush_views`, `poc.sweep_previews`, `poc.expire_chat_previews`, `poc.upgrade_idle`, `poc.upgrade_expire`).
  - `poc.runtime_client` and `poc.containers` register `poc_runtime` and `poc_containers` providers.

### How to Run, Test, and Extend
- **Add a template**: Drop `<type>.json` in `apps/core/crowdraise/poc/templates/`, validate with `uv run python manage.py poc_validate_spec`, and seed with `uv run python manage.py poc_seed_templates`.
- **Add a flow step type**: Implement the step in `packages/poc-spec/poc_spec/engine.py`, update `packages/poc-spec/poc_spec/schema/poc_spec.v1.json`, run `python3 scripts/sync_poc_schema.py`, and add unit tests in `packages/poc-spec/tests/test_engine.py`.
- **Promote an example to gold**: Validate with `uv run python manage.py poc_examples_review` and update `apps/core/crowdraise/poc/examples/index.json`.
- **Accept a QA baseline**: Run `uv run python manage.py poc_qa_accept_baseline --reviewer "<Name>"` (refuses when `CI` is set; writes `apps/ai/evals/baseline/poc_spec.json`).

### Known Limitations and Risks
- Frontend features `POC-F07` (Web generic PoC runtime renderer), `POC-F13` (Web PoC Studio), and `POC-F14` (Web team members & pitch-page embed) are out of scope for backend implementation (A-31); nightly headless-browser QA requires `apps/poc-web`.
- Upgrade tier (`POC-F12`) currently uses `FakeContainerProvider` behind `UPGRADE_TIER_ENABLED=false`; no real container orchestrator adapter is wired yet.
- Republishing a new version does not migrate existing visitor Redis sandbox overlays (`poc_visitor:{poc_id}:{visitor_id}:*`); visitors keep their overlay until TTL expiry or explicit reset.
- Local `infra/.env` sets `AUTH_COOKIE_SECURE=false` and `PITCH_DEMO_FAKE_COMPLETE=true` for local browser walkthroughs, so running `make test-core` locally requires `AUTH_COOKIE_SECURE=true PITCH_DEMO_FAKE_COMPLETE=false`, and `make test-poc-runtime` requires `infra/.env` variables exported in the shell when `~/.aws/config` uses an SSO/login profile.
