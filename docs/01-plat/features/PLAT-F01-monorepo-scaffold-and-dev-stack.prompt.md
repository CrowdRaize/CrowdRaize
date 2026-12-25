# PLAT-F01: Monorepo scaffold and dev stack

Module: PLAT (Platform Foundation)   Order: 1 of 19   Size: M
Depends on: —   Unlocks: PLAT-F02

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/plat-module.md`. This is the first feature, so there are no earlier Implementation Reports. Do not implement anything outside this file's scope.

## 1. Goal
Create the empty-but-runnable CrowdRaise repository: the folder layout every later feature writes into, the Python toolchains for the three backend services, and a Docker Compose stack that boots every infrastructure dependency locally with one command. After this feature a developer can run `make up` and see Postgres, Redis, Chroma, ClamAV, MinIO and Mailpit healthy, and `make test` runs (empty but passing) test suites for each service.

The web app (`apps/web`) belongs to the frontend engineer (A-31). You do not create it.

## 2. Context From Earlier Work
- Nothing exists yet. Start from an empty Git repository (a `README.md` and `docs/prompts/` with these prompt files may already be there; keep them).
- Verify before starting: `docker compose version` reports Compose v2, `uv --version` works, Python 3.12 is available. If any is missing, stop and report.

## 3. Requirements

### Functional (spec §4, §5.1)
1. Repository layout exactly as in `02-implementer-instructions.md` §4, for the backend parts:
   - `apps/core/` Django project placeholder (a `pyproject.toml` and an empty `crowdraise/__init__.py`; the Django project itself is created in PLAT-F02).
   - `apps/ai/` FastAPI service placeholder (`pyproject.toml`, `app/__init__.py`).
   - `apps/realtime/` FastAPI gateway placeholder (`pyproject.toml`, `app/__init__.py`).
   - `packages/schemas/` with a `README.md` stating it holds versioned JSON Schemas shared by Core and the AI service.
   - `infra/` holding `docker-compose.yml`, `.env.example` and later Dockerfiles.
   - Do **not** create `apps/web/`, `apps/mobile/`, `apps/poc-runtime/` or `apps/poc-web/` (later modules or the frontend engineer).
2. Each Python app is its own uv project (`pyproject.toml` with `requires-python = ">=3.12,<3.13"`), with dev dependencies `pytest`, `ruff`, `mypy`. A root `pyproject.toml` holds shared ruff and mypy settings only (no package).
3. Docker Compose (`infra/docker-compose.yml`) services, each with a healthcheck:

   | Service | Image | Port (host) | Healthcheck |
   |---|---|---|---|
   | `postgres` | `postgres:17` | 5432 | `pg_isready -U crowdraise` |
   | `redis` | `redis:8` | 6379 | `redis-cli ping` |
   | `chroma` | `chromadb/chroma:0.6.3` | 8001→8000 | HTTP `GET /api/v2/heartbeat` (fallback `/api/v1/heartbeat`) |
   | `clamav` | `clamav/clamav:stable` | 3310 | `clamdscan --ping 1` or TCP check on 3310 |
   | `minio` | `minio/minio:latest` pinned to a dated tag | 9000, 9001 | `mc ready local` or HTTP `/minio/health/live` |
   | `mailpit` | `axllent/mailpit` | 1025 (SMTP), 8025 (UI) | HTTP `/livez` |

   Postgres uses database `crowdraise`, user `crowdraise`, password from `.env`. Named volumes for Postgres, MinIO and Chroma data. A one-shot `minio-init` service creates the private bucket `crowdraise-dev`.
4. `Makefile` at the repo root with targets: `up` (compose up -d and wait for healthy), `down`, `logs`, `ps`, `test` (runs every backend suite), `test-core`, `test-ai`, `test-rt`, `lint` (ruff check + mypy for every app), `fmt` (ruff format). Targets that do not apply yet must still run and succeed (an empty test suite is a pass; see step 6).
5. `infra/.env.example` lists every variable with a one-line comment and a safe dev value or an empty value for secrets. Initial variables: `POSTGRES_PASSWORD`, `DATABASE_URL`, `REDIS_URL`, `CHROMA_URL`, `CLAMAV_HOST`, `CLAMAV_PORT`, `S3_ENDPOINT_URL`, `S3_BUCKET`, `S3_ACCESS_KEY`, `S3_SECRET_KEY`, `SMTP_HOST`, `SMTP_PORT`. Later features append to this file.
6. Each Python app has `tests/test_smoke.py` with one test that imports the package, so `make test` proves the toolchain works.
7. `.gitignore` covers `.env`, `.venv/`, `__pycache__/`, `.mypy_cache/`, `.ruff_cache/`, `.pytest_cache/`, `node_modules/`, `dist/`, coverage files.
8. Root `README.md` "Getting started" section: prerequisites, `cp infra/.env.example infra/.env`, `make up`, `make test`.

### Business and validation rules
- No secret values committed anywhere. `.env` is ignored; `.env.example` holds placeholders only.
- All image versions pinned (no bare `latest` without a dated tag).

### Non-functional
- `make up` reaches all-healthy in under 3 minutes on a laptop with images cached.
- Commands work on Linux and macOS (POSIX shell in the Makefile; no bash-only syntax in recipes unless `SHELL := /bin/bash` is set).

### Out of scope
- Django project, settings, health endpoints (PLAT-F02). CI and service Dockerfiles (PLAT-F03). Any frontend code (A-31).

## 4. Design
- **Monorepo with one uv project per service**, not one shared virtualenv: services deploy separately and must not import each other's code. Rejected: a single Poetry workspace (slower, couples dependency sets); pip-tools (no lockfile per app).
- **Compose lives in `infra/`** and the Makefile calls `docker compose -f infra/docker-compose.yml --env-file infra/.env`.
- **MinIO** stands in for S3 locally (`02-implementer-instructions.md` §3 Files).
- Interfaces created: only Make targets and the env file. No HTTP interfaces yet.
- Error cases: `make up` must exit non-zero if any service fails its healthcheck within 180 s (use `docker compose up -d --wait --wait-timeout 180`).

## 5. Architecture Diagrams

```mermaid
flowchart LR
  DEV[Developer] -->|make up| COMPOSE[docker compose]
  COMPOSE --> PG[(postgres:17)]
  COMPOSE --> RD[(redis:8)]
  COMPOSE --> CH[(chroma 0.6)]
  COMPOSE --> AV[clamav]
  COMPOSE --> S3[(minio + bucket init)]
  COMPOSE --> MP[mailpit]
  DEV -->|make test| CORE[apps/core]
  DEV -->|make test| AI[apps/ai]
  DEV -->|make test| RT[apps/realtime]
```

```mermaid
sequenceDiagram
  participant D as Developer
  participant M as Makefile
  participant C as Compose
  D->>M: make up
  M->>C: up -d --wait --wait-timeout 180
  C-->>M: all services healthy (or exit 1)
  M-->>D: done
```

## 6. Implementation Steps
1. Create the folder tree from §3.1 and `.gitignore`.
2. Create root `pyproject.toml` with `[tool.ruff]` (line length 120, target py312, rules E, F, I, B, UP, S) and `[tool.mypy]` (strict = true, ignore_missing_imports = true).
3. `uv init --package` (or hand-write) `apps/core`, `apps/ai`, `apps/realtime` projects; add dev deps; generate `uv.lock` in each.
4. Add `tests/test_smoke.py` to each app.
5. Write `infra/docker-compose.yml` with the six services, healthchecks, volumes and `minio-init`.
6. Write `infra/.env.example`.
7. Write the `Makefile`.
8. Write the README section.
9. Run `make up`, `make ps`, `make test`, `make lint`, `make down`.

## 7. Test Plan (the Implementer must write and run these)

| ID | Scenario | Input | Expected result | Type |
|---|---|---|---|---|
| T01 | Stack boots | `make up` with `.env` copied from example | Exit 0; `make ps` shows 6 long-running services `healthy` and `minio-init` exited 0 | integration |
| T02 | Bucket exists | `mc ls` (or boto3 head_bucket) against MinIO | `crowdraise-dev` present | integration |
| T03 | Smoke suites | `make test` | 3 suites run, 3 passed, exit 0 | unit |
| T04 | Lint clean | `make lint` | Exit 0 | unit |
| T05 | Healthcheck failure fails `up` | Set an invalid Postgres image tag in a temp compose override | `make up` exits non-zero within the timeout | negative |
| T06 | No secrets committed | `git grep -nE "(PASSWORD|SECRET|KEY)=.+"` excluding `.env.example` placeholders | No matches | security |
| T07 | Env example complete | Script compares variables referenced in compose with `.env.example` | Every referenced variable is listed | edge |

T05 and T06 may be run manually; record the commands and output in the report.

## 8. Definition of Done
- [ ] All tests in Section 7 written and passing
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/plat-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report

Status: ✅ green (2026-12-02). Environment: macOS arm64, Docker 29.9.3, Compose v5.7.0, uv 0.13.7, Python 3.12.10.

### Files created/modified
- `.gitignore`: ignores `.env`/`infra/.env`, venvs, Python caches, `node_modules/`, `dist/`, coverage files, `.DS_Store`.
- `pyproject.toml` (root): shared ruff (line 120, py312, rules E F I B UP S; S101 allowed in tests) and mypy (strict, ignore_missing_imports) settings. Not a package.
- `apps/core/pyproject.toml`, `apps/ai/pyproject.toml`, `apps/realtime/pyproject.toml`: one uv project each, `requires-python = ">=3.12,<3.13"`, dev group `pytest`, `ruff`, `mypy`, `package = false`, pytest `pythonpath = ["."]`.
- `apps/*/uv.lock`: lock file per app.
- `apps/core/crowdraise/__init__.py`, `apps/ai/app/__init__.py`, `apps/realtime/app/__init__.py`: empty packages.
- `apps/*/tests/__init__.py`, `apps/*/tests/test_smoke.py`: one import smoke test per app (`test_plat_f01_t03_package_imports`).
- `packages/schemas/README.md`: states the folder holds versioned Core ↔ AI JSON Schemas.
- `infra/docker-compose.yml`: project `crowdraise`; `postgres`, `redis`, `chroma`, `clamav`, `minio`, `mailpit` with healthchecks; one-shot `minio-init`; named volumes `postgres-data`, `chroma-data`, `clamav-data`, `minio-data`.
- `infra/.env.example`: the 12 required variables, each with a comment and a local placeholder.
- `infra/scripts/check_env_example.py`: T07 checker (compose `${VAR}` references ⊆ `.env.example` assignments).
- `Makefile`: `up down logs ps test test-core test-ai test-rt lint fmt check-env` (POSIX sh).
- `README.md`: repository layout and "Getting started".

### Public interface as built (and deviations from Section 3/4)
- Make targets as listed. `make lint` = env-example check + per app `ruff check`, `ruff format --check`, `mypy` (root config) + ruff on `infra/scripts`.
- **Deviation 1, MinIO image:** the official `minio/minio` and `minio/mc` images no longer exist (removed from Docker Hub; Quay serves no tags; community edition archived Oct 2025). Decided with Abbas: use the community fork `pgsty/minio:RELEASE.2026-08-04T00-00-00Z` (dated tag, arm64 + amd64). It ships `mc`, so `minio-init` reuses the same image instead of a separate `minio/mc` image.
- **Deviation 2, ClamAV image:** `clamav/clamav-debian:1.4` instead of `clamav/clamav:stable`; the Alpine image has no arm64 build and would not run natively on Apple Silicon. Same clamd on 3310. Healthcheck `clamdscan --ping 1` with `start_period: 120s` (signature download on first boot; volume `clamav-data` keeps signatures).
- **Deviation 3, `make up` is two steps:** `docker compose up --wait` reports a failure whenever any container exits, including the one-shot `minio-init` with code 0. `make up` therefore runs `up -d --wait --wait-timeout 180` on the six long-running services, then `up --no-deps --exit-code-from minio-init minio-init`. Both steps must succeed; the 180 s timeout still makes `up` fail on an unhealthy service.
- Image pins: `postgres:17.6`, `redis:8.2`, `chromadb/chroma:0.6.3`, `clamav/clamav-debian:1.4`, `pgsty/minio:RELEASE.2026-08-04T00-00-00Z`, `axllent/mailpit:v1.27`. All have arm64 manifests (checked with `docker manifest inspect`).
- Chroma healthcheck uses the image's Python (no curl in the image): GET `/api/v2/heartbeat`, falling back to `/api/v1/heartbeat`. Mailpit uses `wget --spider /livez`.
- `apps/ai` and `apps/realtime` both use package name `app`; that is fine because each is its own uv project and test run.

### Tests and real results
| ID | Command | Result |
|---|---|---|
| T01 | `cp infra/.env.example infra/.env && make up`; `make ps` | exit 0 in 11 s (images cached); 6 services `healthy`, `minio-init` `Exited (0)` |
| T02 | `mc ls local/` + `mc anonymous get local/crowdraise-dev` (via a `run --rm` of the minio-init image) | `crowdraise-dev/` listed; access `private` |
| T03 | `make test` | 3 suites: `1 passed` ×3; exit 0 |
| T04 | `make lint` | `OK: all 4 referenced variables...`; ruff `All checks passed!` ×4; mypy `Success: no issues found in 3 source files` ×3; exit 0 |
| T05 | `make up COMPOSE="docker compose -f infra/docker-compose.yml -f <override with image postgres:17-does-not-exist> --env-file infra/.env"` | `failed to resolve reference ... not found`; make exit 2 after ~4 s |
| T06 | `git grep -nE "(PASSWORD\|SECRET\|KEY)=.+" -- ':!infra/.env.example'` | only match is prompt text in `docs/prompts/.../PLAT-F02...prompt.md:126` (a test description, not a secret); none in code or infra |
| T07 | `make check-env` (positive) and the script run on a copy of compose with `${UNDOCUMENTED_VAR:?}` (negative) | positive `OK`, exit 0; negative `Missing from infra/.env.example: UNDOCUMENTED_VAR`, exit 1 |

Full suite: `make test` → 3 passed, 0 failed, exit 0.

### Notes for the next engineer
- Add Python deps per app with `cd apps/<app> && uv add <pkg>` (dev: `uv add --dev`). Never share a venv between apps.
- New env vars: add to compose as `${VAR}` and to `infra/.env.example` with a comment; `make lint` fails otherwise.
- New long-running compose services must be added to `SERVICES` in the Makefile, or `make up` won't wait for them.
- Run mypy with the root config (`--config-file pyproject.toml`); the per-app pyprojects deliberately hold no ruff/mypy settings.
- On first boot ClamAV takes ~1–2 min to download signatures; later boots are seconds.

### Known limitations and follow-ups
- `pgsty/minio` is an unofficial fork; re-evaluate before any non-local use (production uses real S3 per §3).
- Transient Docker Hub pull errors ("authentication required") happened once during the first pull; a retry succeeded. CI (PLAT-F03) may want a registry mirror or retry.
- Prompt-file nit: §3 still says `minio/minio` and `clamav/clamav:stable`; later prompts that mention these images should follow this report.
