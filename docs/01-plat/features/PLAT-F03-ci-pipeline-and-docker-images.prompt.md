# PLAT-F03: CI pipeline and Docker images

Module: PLAT (Platform Foundation)   Order: 3 of 19   Size: M
Depends on: PLAT-F02   Unlocks: —

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/plat-module.md` and the Implementation Reports of PLAT-F01 and PLAT-F02. Reuse their Makefile targets and settings. Do not duplicate them. Do not implement anything outside this file's scope.

## 1. Goal
Every push and pull request runs lint, type checks and the backend test suites against real Postgres 17 and Redis 8, plus dependency and code security scans, and builds a Docker image per backend service. A red step blocks the merge. From here on, every feature's tests run in CI.

The frontend engineer adds the `apps/web` jobs to this workflow themselves (A-31). Leave a clearly commented place for them; do not write web jobs.

## 2. Context From Earlier Work
- PLAT-F01: `Makefile` (`test-core`, `test-ai`, `test-rt`, `lint`), uv projects per app, `infra/.env.example`.
- PLAT-F02: Django settings read from env (`DJANGO_SECRET_KEY`, `DATABASE_URL`, `REDIS_URL`), health endpoints `/health/live`, `/health/ready`.
- Verify `make test-core` passes locally. If not, stop and report.

## 3. Requirements

### Functional (spec §8 M0, §10)
1. `.github/workflows/ci.yml`, triggered on `push` to any branch and `pull_request`. `concurrency` group per ref with `cancel-in-progress: true`.
2. Jobs (all on `ubuntu-24.04`, Python 3.12 via `astral-sh/setup-uv` with cache):
   - `lint`: `ruff check`, `ruff format --check`, `mypy` for `apps/core`, `apps/ai`, `apps/realtime`.
   - `test-core`: services `postgres:17` (env `POSTGRES_DB=crowdraise_test`, user/password `crowdraise`) and `redis:8`, both with health options; runs `uv run pytest -q --maxfail=1 --cov=crowdraise --cov-report=xml` in `apps/core`. Env: `DJANGO_SECRET_KEY` = a random value generated in the job (`openssl rand -hex 32`), `DATABASE_URL`, `REDIS_URL`, `PROVIDER_MODE=fake`.
   - `test-ai`: `uv run pytest -q` in `apps/ai` (no external services).
   - `test-rt`: service `redis:8`; `uv run pytest -q` in `apps/realtime`.
   - `security`: `uv run pip-audit` per app (fail on any known vulnerability with a fix available), `uv run bandit -r` on each app's source with `-ll` (medium and above fail), and `gitleaks` (`gitleaks/gitleaks-action`) on the diff.
   - `docker`: needs `lint`; builds `apps/core/Dockerfile`, `apps/ai/Dockerfile`, `apps/realtime/Dockerfile` with Buildx (no push), and runs a container smoke test for Core: start the image with the Compose-less env (`DATABASE_URL` pointing at a job service Postgres) and `curl -f /health/live`.
3. Dockerfiles (multi-stage, `python:3.12-slim`): build stage installs with `uv sync --frozen --no-dev`; runtime stage copies the venv and source, runs as a non-root user `app` (uid 10001), sets `PYTHONDONTWRITEBYTECODE=1`, `PYTHONUNBUFFERED=1`, exposes 8000, has a `HEALTHCHECK` calling `/health/live`. Core's command: `gunicorn config.wsgi -b 0.0.0.0:8000 -w ${WEB_CONCURRENCY:-3}` (add `gunicorn` to Core deps). AI and gateway commands: `uvicorn app.main:app --host 0.0.0.0 --port 8000` (the `app.main` modules appear in PLAT-F13/F15; until then, create a minimal `app/main.py` exposing `GET /health/live` so the image builds and the smoke test can pass).
4. `.dockerignore` per app excluding tests, caches, `.venv`, `.env`.
5. Add Core/AI/gateway containers to `infra/docker-compose.yml` under a Compose profile `app` (so `make up` still starts only infrastructure; `make up-app` starts everything). Add `up-app` to the Makefile.
6. In `ci.yml`, a commented block `# --- web jobs: owned by the frontend engineer (A-31) ---` at the end of `jobs:`.

### Business and validation rules
- Postgres and Redis run as CI service containers; **no SQLite anywhere** (including test settings).
- The pipeline fails if any step fails. No `continue-on-error`.
- No secrets are stored in the workflow; the only secret-like value is generated per run.

### Non-functional
- Total CI wall time under 10 minutes for the current code base (jobs run in parallel).
- Images under 400 MB each (report actual sizes).

### Out of scope
- Deployment, image push to a registry, web and mobile jobs.

## 4. Design
- **GitHub Actions** because the repository is on GitHub (spec Appendix A). Rejected: one monolithic job (slow, hides which layer failed).
- **Coverage** uploaded as a workflow artifact (`coverage.xml`); no external coverage service.
- **Smoke test in CI** proves the runtime image starts with env only (spec "boot from environment variables only").

## 5. Architecture Diagrams

```mermaid
flowchart LR
  PUSH[push / PR] --> LINT[lint]
  PUSH --> TC[test-core<br/>Postgres 17 + Redis 8]
  PUSH --> TA[test-ai]
  PUSH --> TR[test-rt<br/>Redis 8]
  PUSH --> SEC[security<br/>pip-audit, bandit, gitleaks]
  LINT --> DK[docker build x3<br/>+ core smoke]
  WEB[web jobs<br/>frontend engineer] -.later.-> PUSH
```

```mermaid
sequenceDiagram
  participant GH as GitHub Actions
  participant PG as postgres:17 service
  participant J as test-core job
  GH->>PG: start, wait healthy
  GH->>J: checkout, setup-uv, uv sync
  J->>PG: pytest (migrations + tests)
  J-->>GH: pass/fail + coverage.xml artifact
```

## 6. Implementation Steps
1. Add `gunicorn`, `pytest-cov`, `pip-audit`, `bandit` to the right dependency groups; `uv lock` each app.
2. Create minimal `apps/ai/app/main.py` and `apps/realtime/app/main.py` with `/health/live` if they do not exist yet, with a smoke test each.
3. Write the three Dockerfiles and `.dockerignore` files; build them locally.
4. Add the `app` profile services to Compose and `make up-app`.
5. Write `.github/workflows/ci.yml` with the six jobs.
6. Validate the workflow locally with `act` if available, otherwise push a branch and read the run; record the run URL or the local output in the report.

## 7. Test Plan (the Implementer must write and run these)

| ID | Scenario | Input | Expected result | Type |
|---|---|---|---|---|
| T01 | Images build | `docker build` each Dockerfile | 3 images built; sizes recorded | integration |
| T02 | Non-root | `docker run --rm <core> id -u` | `10001` | security |
| T03 | Core boots from env only | Run Core image with `DJANGO_SECRET_KEY`, `DATABASE_URL`, `REDIS_URL` | `/health/live` 200 within 20 s | integration |
| T04 | Core fails without secret | Run Core image without `DJANGO_SECRET_KEY` | Container exits non-zero; log names the variable | negative |
| T05 | CI green | Push branch | All six jobs pass | integration |
| T06 | CI red on failing test | Temporary commit with `assert False` in a smoke test (reverted after) | `test-core` fails and the workflow is red | negative |
| T07 | No SQLite | `git grep -n sqlite -- apps/` | No matches | edge |
| T08 | Secret scan | gitleaks job on the branch | Passes; a temporary fake AWS key in a scratch commit is detected (reverted) | security |
| T09 | `make up-app` | Run locally | Core, AI, gateway containers healthy alongside infrastructure | integration |

T06 and T08 use throwaway commits on a scratch branch; describe them in the report and confirm they were reverted.

## 8. Definition of Done
- [ ] All tests in Section 7 written and passing
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/plat-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report

Status: ✅ green (2026-12-02). Repository: `CrowdRaise/CrowdRaise_v2` (private, org-owned), branch `main`.
Green run: https://github.com/CrowdRaise/CrowdRaise_v2/actions/runs/46847097891

### Files created/modified
- `.github/workflows/ci.yml`: push (all branches) + pull_request; per-ref concurrency with cancel-in-progress; `permissions: contents: read`; jobs `lint`, `test-core`, `test-ai`, `test-rt`, `security`, `docker`; comment block for the web jobs (A-31).
- `apps/core/Dockerfile`, `apps/ai/Dockerfile`, `apps/realtime/Dockerfile`: multi-stage `python:3.12-slim`; build stage `uv sync --frozen --no-dev --no-install-project` (uv 0.13.7 image); runtime copies `/app/.venv` + source, user `app` uid/gid 10001, source root-owned (read-only for the app user), `PYTHONDONTWRITEBYTECODE=1`, `PYTHONUNBUFFERED=1`, `EXPOSE 8000`, `HEALTHCHECK` on `/health/live` with Python urllib (slim has no curl). Core: `sh -c "exec gunicorn config.wsgi -b 0.0.0.0:8000 -w ${WEB_CONCURRENCY:-3}"`; AI/gateway: `uvicorn app.main:app --host 0.0.0.0 --port 8000`.
- `apps/{core,ai,realtime}/.dockerignore`: excludes tests, caches, `.venv`, `.env*`, coverage files.
- `apps/ai/app/main.py`, `apps/realtime/app/main.py`: placeholder FastAPI apps with `GET /health/live` (docs/OpenAPI routes off); `tests/test_health.py` each.
- `apps/core/pyproject.toml` (+lock): `gunicorn`; dev `pytest-cov`, `pip-audit`, `bandit`.
- `apps/ai/pyproject.toml`, `apps/realtime/pyproject.toml` (+locks): `fastapi>=0.165,<0.166`, `uvicorn[standard]`; dev `httpx2`, `pytest-cov`, `pip-audit`, `bandit`.
- `infra/docker-compose.yml`: profile `app` with `core` (:8000, env from `infra/.env`, DB/Redis by service name), `ai` (no host port), `realtime` (:8002).
- `infra/scripts/audit_fixable.py`: reads `pip-audit --format json`; exits 1 on any vulnerability with a fix, warns on unfixable ones, dedupes repeated advisories.
- `Makefile`: `up-app` (infra + app profile, `--build --wait`), `security` (audit gate + `bandit -ll` per app); `down`/`logs`/`ps` include the app profile.
- `docs/prompts/02-implementer-instructions.md`, `01-module-map.md`, `modules/01-plat/module.md`, `PLAT-F13` prompt: FastAPI 0.115 → 0.165 (see deviation 1).

### Public interface as built
- `make up` still starts infrastructure only; `make up-app` adds Core (http://localhost:8000), AI (internal only) and the gateway (http://localhost:8002).
- `make security` = the CI security checks except gitleaks.
- Images: `crowdraise-core`, `crowdraise-ai`, `crowdraise-realtime` (tag `:dev` from Compose, `:ci` in CI; nothing is pushed).

### Deviations (with reasons)
1. **FastAPI 0.165 instead of 0.115** (decided with Abbas). FastAPI 0.115 requires `starlette<0.47`; starlette below 1.3.1 has 7 advisories with fixes (PYSEC-2026-1941/1942/161/2280/2281/248/249), so the required pip-audit gate could not pass. Stack table and the F13 prompt updated. Starlette 1.10 deprecates `httpx` for its TestClient, so dev dependency is `httpx2`.
2. **gitleaks CLI instead of `gitleaks/gitleaks-action`** (decided with Abbas). The action needs a registered license key (`GITLEAKS_LICENSE` secret) on organization repositories. The job installs gitleaks 8.30.1 from the official release, checks its SHA-256, and runs `gitleaks git --log-opts=<range> --redact --exit-code 1`: push → `before..sha`, PR → `base..head`, new branch → its whole history.
3. **"Fail on a vulnerability with a fix available"** is implemented by `infra/scripts/audit_fixable.py` (pip-audit has no such flag); unfixable advisories are printed as warnings.
4. `astral-sh/setup-uv` pinned to `v10.4.1`: astral publishes no floating `v10` tag (the first run failed in "Set up job" on every job because of it). Other actions use their major tags (`checkout@v7`, `upload-artifact@v7`, `setup-buildx-action@v4`, `build-push-action@v7`).
5. The `lint` job copies `infra/.env.example` to `infra/.env` (placeholders only), because Core's mypy loads Django settings through the django-stubs plugin. `test-core` gets env vars directly, with `DJANGO_SECRET_KEY` from `openssl rand -hex 32`, masked.
6. Extra checks in the `docker` job beyond the spec: image size gate (<400 MB), uid 10001 for all three images, and "Core refuses to start without DJANGO_SECRET_KEY". `DOCKER_BUILD_RECORD_UPLOAD=false` so `coverage-core` is the only artifact.
7. App source in the images is root-owned, so the `app` user cannot change code at run time.

### Tests and real results
| ID | How | Result |
|---|---|---|
| T01 | `docker build` ×3 locally and in CI | built; CI sizes `crowdraise-core: 183 MB`, `crowdraise-ai: 160 MB`, `crowdraise-realtime: 160 MB` (Docker Desktop on arm64 reports 315/260/260 MB because it counts differently; both under 400) |
| T02 | `docker run --rm <image> id -u` | `10001` for core, ai and realtime (local and CI) |
| T03 | Core image with only `DJANGO_SECRET_KEY`, `DATABASE_URL`, `REDIS_URL` | local: `/health/live` 200 after ~1 s, `/health/ready` both ok, Docker health `healthy`, JSON access log; CI: `up after ~1 s` |
| T04 | Core image without `DJANGO_SECRET_KEY` | exit code 1; log `ImproperlyConfigured: The DJANGO_SECRET_KEY environment variable is required and must not be empty.` (local and CI step) |
| T05 | push `main` | run 46847097891: lint, test-core (`29 passed`), test-ai (`2 passed`), test-rt (`2 passed`), security (`OK: no fixable vulnerabilities` ×3, bandit clean, gitleaks `no leaks found`), docker all **success**; wall time 2 min 45 s (09:03:00 → 09:05:45) |
| T06 | scratch branch `ci-scratch-f03`, commit adding `assert False` to Core's smoke test | run 46847673965: `FAILED tests/test_smoke.py::test_plat_f03_t06_scratch_failure - assert False`, test-core failure, workflow red |
| T07 | `git grep -n -i sqlite -- apps/` (+ grep of untracked files) | no matches |
| T08 | same scratch branch, commit adding a randomly generated, never-issued `AKIA…` id in `scratch-leak.txt` | run 46847673965: `RuleID: aws-access-token`, `File: scratch-leak.txt`, `leaks found: 1`, security failure. Also detected locally with `ghcr.io/gitleaks/gitleaks:v8.30.1` |
| T09 | `make up-app` | exit 0; core, ai, realtime and all infrastructure `healthy`, minio-init `Exited (0)`; `GET :8000/api/v1/config` 200, `GET :8002/health/live` 200 |

Scratch cleanup: both scratch commits reverted on the branch (run 46848049724 green again), then `ci-scratch-f03` deleted on GitHub and locally; `git ls-remote --heads origin` shows only `main`.

Local: `make test` → Core `29 passed`, AI `2 passed`, realtime `2 passed`; `make lint` exit 0; `make security` exit 0. Negative checks of the gates: synthetic pip-audit report with a fixable advisory → exit 1; bandit on a scratch `subprocess.call(..., shell=True)` file → exit 1.

### Notes for the next engineer
- Every new Python dependency is audited on each push. If an advisory has no fix yet it only warns; if a fix exists, upgrade.
- New app containers go in the Compose `app` profile and in `APP_SERVICES` in the Makefile.
- The AI service has no host port; PLAT-F13 adds the opt-in `AI_PUBLISH_PORT`.
- The `docker` job's smoke test uses `--network host` to reach the job's Postgres service on localhost.
- Coverage: artifact `coverage-core` (`coverage.xml`) on each run; no external service.

### Known limitations and follow-ups
- The scratch commits (including the fake key) were deleted from branches but can remain reachable on GitHub by SHA until GitHub garbage-collects them. The key is random and was never issued, so there is no exposure.
- Branch protection ("a red step blocks the merge") must be enabled by a repo admin in GitHub settings (require the six checks on `main`); not done here because it changes repository settings.
- `gunicorn` writes its own startup lines as plain text; application and access logs are JSON.
- `make lint`/`make test-core` need `infra/.env`; CI creates it from the example for lint only.
