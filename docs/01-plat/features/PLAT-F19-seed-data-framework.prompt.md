# PLAT-F19: Seed data framework

Module: PLAT (Platform Foundation)   Order: 17 of 19   Size: S
Depends on: PLAT-F04, PLAT-F06   Unlocks: —

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/plat-module.md` and the Implementation Report of PLAT-F04 (and PLAT-F06, because the admin command writes an audit entry). Reuse `User`/`UserManager` and `audit.record`. Do not duplicate them. Do not implement anything outside this file's scope.

## 1. Goal
Developers, the FYP demo and the frontend engineer need realistic data without clicking through every flow. This feature adds one `seed` command that later modules extend with their own seeders, and a `createadmin` command so the first admin can be created on a fresh deployment (A-18; there is no public admin sign-up).

## 2. Context From Earlier Work
- PLAT-F04: `accounts.User` (fields only), `UserManager.create_user`, roles and statuses.
- PLAT-F06: `audit.record(actor=None, action, target_type, target_id, data)`.
- Admin roles, `is_super_admin` and 2FA do not exist yet (AUTH-F10/F11). `createadmin` creates a `role=admin`, `status=active` user now; AUTH-F10 extends the same command to set the Super Admin flag and require TOTP enrolment.

## 3. Requirements

### Functional (spec §8 M0, A-18)
1. Registry `crowdraise/platform/seed.py`: `seed.register(name: str, fn: Callable[[SeedContext], None], depends: list[str] = [], profiles: set[str] = {"demo","test"})`. `SeedContext` gives `profile`, a deterministic `random.Random(seed=20261202)`, `get_or_create_user(email, role, status="active", full_name="...")`, and `ref(name)` / `set_ref(name, obj)` to share created objects between seeders.
   Seeders are discovered from each app's `seeds.py` at startup. Unknown dependency or a cycle → `CommandError` listing the problem.
2. `python manage.py seed --profile demo|test [--only name1,name2]`: runs seeders in dependency order (topological, ties by name), each in its own transaction; prints `seeded <name> (created X, existing Y)`. Idempotent: running twice creates nothing new (seeders must use get-or-create on natural keys; the context helpers do).
3. Built-in seeder `platform.users` (profiles demo, test): creates these users with password from env `SEED_PASSWORD` (required for `demo`; for `test` a fixed value `Test-Password-123!`):

   | email | role | status | full_name |
   |---|---|---|---|
   | founder1@demo.crowdraise.app | founder | active | Demo Founder One |
   | founder2@demo.crowdraise.app | founder | active | Demo Founder Two |
   | investor1@demo.crowdraise.app | investor | active | Demo Investor One |
   | investor2@demo.crowdraise.app | investor | active | Demo Investor Two |
   | engineer1@demo.crowdraise.app | engineer | active | Demo Engineer |
   | pending@demo.crowdraise.app | investor | pending_onboarding | Demo Pending |

   All demo data is fictional; the domain `demo.crowdraise.app` is reserved for seeds.
4. `python manage.py createadmin --email <email> [--super] [--full-name <name>]`: prompts for a password twice (or reads `--password-stdin`), refuses passwords shorter than 12 characters, creates `role=admin`, `status=active`, `is_staff=True`, email verified now. Existing email → `CommandError("A user with this email already exists.")`. Records audit `admin.created` with `{"user_id", "super": bool, "via": "createadmin"}` (no email in audit data). `--super` is stored now in a temporary field-free way: the command passes it to a hook `seed.admin_created_hooks` (list of callables `fn(user, super: bool)`), empty in PLAT; AUTH-F10 registers the hook that sets `is_super_admin`.
5. Production guard: `seed` refuses to run when `DJANGO_DEBUG=false` and `ALLOW_SEED` env is not `true` (`CommandError("Seeding is disabled in this environment.")`). `createadmin` is allowed everywhere.
6. `make seed` target → `seed --profile demo`.

### Business and validation rules
- Seeds are idempotent (running twice changes nothing).
- Later modules register seeders via `seed.register(name, fn, depends=[...])`.
- No real personal data in seeds.

### Non-functional
- Full demo seed (PLAT only) runs in under 5 s.

### Out of scope
- Business seed data (each later module adds its seeders). Admin roles and 2FA (AUTH-F10/F11).

## 4. Design
- **Registry with dependency order** lets modules build on each other's seeds (startups need founders, deals need startups). Rejected: Django fixtures (brittle with UUIDs and computed fields, not idempotent across schema changes).
- **Deterministic randomness** so demo data is the same on every machine (useful for the frontend engineer's screenshots and tests).

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant D as Developer
  participant C as seed command
  participant R as seed registry
  participant S as seeders (per app)
  D->>C: manage.py seed --profile demo
  C->>R: discover + topological order
  loop each seeder
    C->>S: fn(ctx) in a transaction
    S-->>C: created / existing counts
  end
  C-->>D: summary
```

```mermaid
flowchart LR
  F04[PLAT-F04 User ✅] --> SEED[seed registry + command]
  SEED --> PU[platform.users seeder]
  CA[createadmin] --> F06[PLAT-F06 audit ✅]
  CA -.hook.-> AUTH10[AUTH-F10 super admin flag]
  MODS[later modules' seeds.py] -.register.-> SEED
```

## 6. Implementation Steps
1. Implement `seed.py` (registry, context, discovery, topological sort, cycle detection).
2. Implement the `seed` management command with profile, `--only`, guard and summary.
3. Implement the `platform.users` seeder.
4. Implement `createadmin` with password rules, audit and the hook list.
5. Add `SEED_PASSWORD`, `ALLOW_SEED` to `.env.example`; `make seed`.
6. Write tests; run `make test-core`, `make lint`.

## 7. Test Plan (the Implementer must write and run these)

| ID | Scenario | Input | Expected result | Type |
|---|---|---|---|---|
| T01 | Seed creates users | `seed --profile test` | 6 users with the table's roles/statuses | integration |
| T02 | Idempotent | Run twice | Second run creates 0; counts unchanged | integration |
| T03 | Dependency order | Test seeders A depends on B | B runs before A | unit |
| T04 | Cycle | A↔B | `CommandError` naming both | negative |
| T05 | Unknown dependency | A depends on Z | `CommandError` | negative |
| T06 | --only | `--only platform.users` | Only that seeder runs | unit |
| T07 | Production guard | `DJANGO_DEBUG=false`, no `ALLOW_SEED` | `CommandError("Seeding is disabled in this environment.")` | security |
| T08 | Demo needs password | `--profile demo` without `SEED_PASSWORD` | `CommandError` naming `SEED_PASSWORD` | negative |
| T09 | createadmin | `--email a@x.com --password-stdin` with a 14-char password | Admin user active, `is_staff`, audit `admin.created` without email in data | integration |
| T10 | Short password | 8 chars | `CommandError` | negative |
| T11 | Duplicate admin | Existing email | `CommandError("A user with this email already exists.")` | negative |
| T12 | Super hook | Register a test hook; `--super` | Hook called with `super=True` | unit |
| T13 | Deterministic random | Two contexts | Same sequence from `ctx.random` | unit |
| T14 | Regression | Earlier PLAT tests | All pass | integration |

## 8. Definition of Done
- [ ] All tests in Section 7 written and passing
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/plat-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report

**Files created/modified**
- Core `crowdraise/platform/seed.py`: registry (`register`, `registered`, `clear`, `discover`, `ordered`), `SeedContext`, `admin_created_hooks`, and the `platform.users` seeder function.
- `platform/seeds.py`: registers `platform.users` (discovered like every app's `seeds.py`).
- `platform/management/commands/seed.py` and `createadmin.py`.
- `platform/tests/test_seed.py` (21 tests).
- `config/settings.py` (`ALLOW_SEED`), `Makefile` (`make seed`), `infra/.env.example` (`SEED_PASSWORD`, `ALLOW_SEED`).

**Public interface as built**
- `seed.register(name, fn, depends=None, profiles=None)`; `fn(ctx: SeedContext)`. `SeedContext` has `profile`, `random` (`Random(20261202)`), `password`, `get_or_create_user(email, role, status="active", full_name="")`, `ref(name)`, `set_ref(name, obj)`, and `created`/`existing` counters.
- `manage.py seed --profile demo|test [--only a,b]`; prints `seeded <name> (created X, existing Y)`. Each seeder runs in its own transaction.
- `manage.py createadmin --email E [--super] [--full-name N] [--password-stdin]`; prompts twice without `--password-stdin`.
- `seed.admin_created_hooks`: list of `fn(user, super)`, called inside the creating transaction before the audit entry.

**Tests (real results)**
- `make test`: Core 356 passed (21 new), AI 64 passed (18 live deselected), realtime 29 passed. `make lint` clean. `make security`: no findings.
- Speed (T-NF): the PLAT seed runs in well under 5 s (asserted in a test).

**Deviations and notes**
- The guard reads a new Django setting `ALLOW_SEED` (env, default false) and allows seeding when `DEBUG` is on or `ALLOW_SEED` is true. The spec names only the env variable; the setting is how the tests change it.
- `--only` runs just the named seeders and does not pull in their dependencies; a seeder that needs an earlier seeder's `ref` fails with a clear error when that one was left out.
- Dependency and cycle checks cover all registered seeders, even ones outside the chosen profile or `--only` list.
- Seeded users get `email_verified_at` set (except `pending_email`); existing users are never changed.
- `make seed` sets `ALLOW_SEED=true` for the run and needs `SEED_PASSWORD` in `infra/.env`. I did not run `make seed` against the local database; the command is exercised through the test database.
- A hook that raises rolls back the whole admin creation (tested).

**Known limitations**
- `--super` does nothing until AUTH-F10 registers its hook; the flag is still recorded in the audit entry.
- Seeders cannot be undone; there is no reset command.
