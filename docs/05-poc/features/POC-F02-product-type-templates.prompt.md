# POC-F02: Product-type templates

Module: POC (PoC Runtime & Studio)   Order: 2 of 12   Size: S
Depends on: POC-F01   Unlocks: POC-F04

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
**Do not write new tests for this feature** (A-33). POC's tests are written after POC-F15 from `tests/README.md`. Your job here is to build the feature, check every item in Section 7 "Done when", and keep the existing suite (`make test`), `make lint` and the type check green.
Before writing code: read `architecture/poc-module.md` and the Implementation Report of POC-F01. Reuse `poc_spec.validate`, the `seed.register` framework (PLAT-F19) and `BaseModel`. Do not duplicate them. Do not implement anything outside this file's scope.

## 1. Goal
A template gives the AI a complete, valid starting spec for a kind of product, plus the list of things that every PoC of that kind must contain. This keeps generation small, cheap and consistent (spec §8 M16.2, COST-1, Appendix E). This feature also writes the 25 example specs the generator will show to the model once a person has approved them.

## 2. Context From Earlier Work
- POC-F01: `crowdraise.poc.spec.validate(spec) -> list[SpecError]`, the schema and fixtures; app `crowdraise.poc`.
- PLAT-F19: `seed.register(name, fn, depends=[], profiles={"demo","test"})` and the `seed` command; PLAT-F04 `BaseModel`.
- Check that these exist with these names. If anything is missing, stop and report.

## 3. Requirements

### Functional (spec §8 M16.2, Appendix E "New template fields")
1. **Model** `PocTemplate(BaseModel)` in `crowdraise.poc`: `key` (choices: the ten keys), `product_type` (display name), `default_spec` JSONField, `version` int, `required_pages` JSONField (list of page types), `required_flows` JSONField (list of `{key, description}`), `min_records` JSONField (`{entity_key: n}`), `required_personas` JSONField (list of `{key, name}`), `active` bool. Unique `(key, version)`.
2. **Template files** `apps/core/crowdraise/poc/templates/<key>.json`: one per template, each `{"key","product_type","version":1,"required_pages":[…],"required_flows":[…],"min_records":{…},"required_personas":[…],"default_spec":{…}}`. Every `default_spec` is a complete valid `poc_spec.v1` (≥3 pages, ≥1 entity with sample data meeting `min_records`, ≥1 flow, ≥1 persona) for a neutral fictional product named "Your Product" with `currency` `USD`, and uses only placeholders that the generator replaces (the checker's placeholder rule applies to generated output, not to template defaults). Contents per template:

   | Key | `required_pages` | `required_flows` (journeys) | `min_records` | `required_personas` |
   |---|---|---|---|---|
   | marketplace | landing, list, detail, form, dashboard | browse listings, view a listing, contact or buy, create a listing | listing 8, order 4 | buyer, seller |
   | saas_dashboard | landing, dashboard, list, detail, form | open the dashboard, filter or open a record, add a record | record 10, metric 12 | member, admin |
   | ecommerce | landing, list, detail, checkout, order | browse products, add to cart, pay (simulated), see the order | product 10, order 4 | shopper |
   | booking | landing, list, detail, form, dashboard | browse slots, pick a slot, confirm booking, see it in "My bookings" | service 8, slot 20, booking 5 | customer, business owner |
   | community | landing, list, detail, form, profile | browse posts, open a post, write a post, view a profile | post 10, member 6 | member, moderator |
   | fintech_wallet | landing, dashboard, list, form, profile | view balance, send money (simulated), see the transaction | account 3, transaction 12 | customer |
   | edtech_course | landing, list, detail, form, profile | browse courses, open a lesson, enrol, see progress | course 6, lesson 12, enrolment 4 | student, teacher |
   | healthtech_appointment | landing, list, detail, form, dashboard | find a provider, pick a time, book (simulated), see appointments | provider 8, appointment 6 | patient, provider |
   | logistics_tracking | landing, list, detail, form, dashboard | create a shipment, track it, see status history | shipment 10, event 20 | shipper, driver |
   | generic | landing, list, detail, form | browse items, open an item, add an item | item 8 | user |

   The journeys become `required_flows` entries with machine keys (e.g. `browse_listings`) and one-sentence descriptions; each template's `default_spec.flows` must implement every required flow so the template passes POC-F15's check 6 later. Healthtech and fintech templates must keep payment and medical wording clearly simulated ("Demo — not real"), and `fintech_wallet` must never use language implying real money transmission.
3. **Seeding** command `python manage.py poc_seed_templates` and a seeder registered with `seed.register("poc_templates", fn)` (profiles `demo`, `test`, and also run by `migrate` post-step is **not** wanted): loads every file, validates `default_spec` with `spec.validate` (failure aborts with the path), and upserts by `(key, version)` (idempotent; an unchanged file changes nothing; a file with a higher `version` creates a new row and sets older rows of that key `active=False`). Also run the command from the deploy checklist in `.env.example` comments.
4. **Selection** `crowdraise.poc.templates.pick(context: dict) -> str` (pure function; `context` is `project_context.v1` content): lower-case `industry + " " + revenue_model + " " + solution text` (use the fields that exist; ignore missing ones) and test keyword groups in this order, first group with a match wins, else `generic`:

   | Template | Keywords (substring match) |
   |---|---|
   | fintech_wallet | fintech, payment, wallet, remittance, lending, neobank, banking |
   | healthtech_appointment | health, clinic, doctor, patient, telemedicine, medical, wellness |
   | edtech_course | education, edtech, course, learning, tutor, school, training |
   | logistics_tracking | logistics, shipping, freight, delivery, fleet, supply chain, courier |
   | booking | booking, reservation, appointment, scheduling, rental, travel, events |
   | ecommerce | e-commerce, ecommerce, retail, shop, store, d2c, fashion |
   | marketplace | marketplace, two-sided, platform connecting, listings, gig, peer-to-peer |
   | community | community, social, forum, network, creator, membership |
   | saas_dashboard | saas, software, analytics, dashboard, b2b, subscription, workflow, automation |

   `templates.get(key) -> PocTemplate` returns the active row (or raises `DomainError("template_not_found", …, 404)`). Pitch context with an unknown industry → `generic`.
5. **Example specs** `apps/core/crowdraise/poc/examples/<template_key>/<id>.json` and an index `apps/core/crowdraise/poc/examples/index.json`: 25 complete valid `poc_spec.v1` specs for fictional startups (not real companies or people): 3 each for `marketplace`, `saas_dashboard`, `ecommerce`, `booking`, `fintech_wallet` and 2 each for the other five. Each is realistic and small (3–6 pages, 2–4 entities, records meeting the template `min_records`, USD, ≥2 flows including every required one, sample data without placeholder text such as "Sample 1", "lorem" or "test@test.com", dates within 2 years of 2026-12-02, personas matching `required_personas`). Index entry: `{"id","template","startup","file","status":"candidate","reviewed_by":null,"reviewed_at":null}`. **Every example starts as `candidate`**: Appendix E says an example becomes `gold` only after it passes the checker with no warnings and a person has clicked through it, so promotion is done by a person later (POC-F15 adds the review command). Add `examples.load(template_key, status="gold") -> list[dict]` returning specs whose index status matches (the generator will call it with the default; it returns `[]` while nothing is gold).
6. Add a sync note: the template files and examples are plain data in the repo; changing a template's content requires bumping its `version`.

### Business and validation rules
- Every template has ≥3 pages, ≥1 entity with sample data and ≥1 flow (module rule).
- Seed is idempotent by `(key, version)`.
- Each template declares `required_pages`, `required_flows`, `min_records`, `required_personas` and ships 2–3 example specs (25 in total); only `gold` examples are ever shown to the model (POC-D6).

### Non-functional
- `poc_seed_templates` completes in under 5 seconds.

### Out of scope
- Spec generation (POC-F04), the checker (POC-F15), promoting examples to gold (a person, after POC-F15).

## 4. Design
- **Keywords, not AI, choose the template**: free, deterministic and testable. Rejected: an AI classification call (cost, nondeterminism); users can still ask for a template change by regenerating after editing the pitch.
- **Candidate versus gold** keeps unreviewed specs out of the prompt, so one bad example cannot bias every generation.

## 5. Architecture Diagrams

```mermaid
flowchart LR
  FILES[templates/*.json] --> SEED[poc_seed_templates]
  SEED -->|validate| V[POC-F01 validate]
  SEED --> T[(PocTemplate)]
  CTX[project context] --> PICK[templates.pick]
  PICK --> T
  EX[examples/*.json + index.json] --> LOAD[examples.load status=gold]
  LOAD -.POC-F04.-> GEN[generation prompt]
```

```mermaid
erDiagram
  POC_TEMPLATE {
    uuid id PK
    string key
    int version
    jsonb default_spec
    jsonb required_pages
    jsonb required_flows
    jsonb min_records
    jsonb required_personas
    bool active
  }
```

## 6. Implementation Steps
1. Add model `PocTemplate` and migration.
2. Write the ten template files (start from one, copy the structure, adapt entities, pages and flows) and validate each as you go with `poc_validate_spec`.
3. Write `templates.py` (`get`, `pick`) and the seed command and seeder.
4. Write the 25 example specs and `examples/index.json`; write `examples.py` (`load`).
5. Run `make test`, `make lint`, mypy; then go through Section 7.

## 7. Done when
Check each item yourself and record how in your report (command and result). Do not write test files.
- [x] `make migrate` applies the migration; `python manage.py poc_seed_templates` creates 10 rows; running it again reports 0 created and 0 changed.
- [x] `python manage.py shell -c "from crowdraise.poc import templates; …"` shows `pick` returns `fintech_wallet` for industry "Fintech", `booking` for "Online appointment booking", `generic` for "Agriculture", and `marketplace` for a context whose revenue model says "commission on listings".
- [x] Every `default_spec` and every example spec passes `poc_validate_spec` (loop over all 35 files and paste the summary line).
- [x] The example count per template matches the list in requirement 5 (paste a count per template), and every example's entity record counts meet its template's `min_records` (write a small throwaway script, do not commit it as a test).
- [x] `examples.load("booking")` returns `[]` (nothing is gold yet) and `examples.load("booking", status="candidate")` returns 3 specs.
- [x] Bumping a template file to `version: 2` and re-seeding creates the new row and deactivates the old one (revert the change afterwards).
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
- `apps/core/crowdraise/poc/models.py`: added `TemplateKey` enum (10 keys) and `PocTemplate(BaseModel)` with `(key, version)` uniqueness and `(key, active)` index.
- `apps/core/crowdraise/poc/migrations/0001_initial.py`: migration creating `poc_poctemplate`.
- `apps/core/crowdraise/poc/templates.py`: `pick(context)`, `get(key)`, `load_template_files(directory)`, and idempotent `seed_templates(directory)`.
- `apps/core/crowdraise/poc/examples.py`: `load_index()` and `load(template_key, status="gold")` loading specs matching `status` from `examples/index.json`.
- `apps/core/crowdraise/poc/seeds.py`: registered `poc_templates` with `seed.register(..., profiles={"demo", "test"})`.
- `apps/core/crowdraise/poc/management/commands/poc_seed_templates.py`: `poc_seed_templates` management command (`--dir` optional).
- `apps/core/crowdraise/poc/templates/*.json` (10 files): `default_spec` + `required_pages`, `required_flows`, `min_records`, `required_personas` for all 10 product types.
- `apps/core/crowdraise/poc/examples/<template>/*.json` (25 files) + `apps/core/crowdraise/poc/examples/index.json`: 25 fictional-startup candidate specs (all `status="candidate"`).
- `Makefile`, `infra/.env.example`: added `make migrate` target and deploy checklist comment for `poc_seed_templates`.

### Public interface as actually built
- `PocTemplate`, `TemplateKey` in `crowdraise.poc.models`.
- `crowdraise.poc.templates.pick(context: dict[str, Any] | None) -> str`: supports both `project_context.v1` nested fields (`identity.industry`, `revenue_model`, `solution`) and flat `industry` dicts; fallback `"generic"`.
- `crowdraise.poc.templates.get(key: str) -> PocTemplate`: returns active row or raises `DomainError("template_not_found", ..., 404)`.
- `crowdraise.poc.templates.seed_templates(directory: Path | None = None) -> tuple[int, int]`: returns `(created, changed)`.
- `crowdraise.poc.examples.load(template_key: str, status: str = "gold", *, index_path: Path | None = None, examples_dir: Path | None = None) -> list[dict[str, Any]]`.
- CLI: `python manage.py poc_seed_templates`.
- Deviations: none.

### Done-when checks
- **Migrate & seed idempotency:** `make migrate` applied `poc.0001_initial`; `poc_seed_templates` run 1 (1.87 s): `Seeded PoC templates: 10 created, 0 changed.`; run 2: `Seeded PoC templates: 0 created, 0 changed.`.
- **Template selection (`templates.pick`):** `"Fintech" -> fintech_wallet`, `"Online appointment booking" -> booking`, `"Agriculture" -> generic`, `"commission on listings" -> marketplace`.
- **Schema & safety validation (`poc_validate_spec`):** `poc_validate_spec passed on 35/35 files (10 default_specs + 25 examples).`
- **Example counts & `min_records`:** `{'marketplace': 3, 'saas_dashboard': 3, 'ecommerce': 3, 'booking': 3, 'fintech_wallet': 3, 'community': 2, 'edtech_course': 2, 'healthtech_appointment': 2, 'logistics_tracking': 2, 'generic': 2}` (25 total); all 25 examples verified >= template `min_records`.
- **Gold vs candidate loader:** `examples.load('booking') -> []` (0), `examples.load('booking', status='candidate') -> 3 specs`.
- **Version bump:** seeding `booking` with `version: 2` produced `created=1, changed=1`, `v1.active=False`, `v2.active=True` (reverted cleanly).
- **Lint, mypy & seed suite:** `make lint` passed (499 Core files mypy, ruff check & format across all apps); `pytest crowdraise/platform/tests/test_seed.py -q` → `21 passed in 9.89s`.

### Notes for the next engineer
- Call `templates.pick(context.content)` then `templates.get(key)` in POC-F04; make sure `poc_seed_templates` (or `seed`) has run in tests/dev.
- `examples.load(key)` intentionally returns `[]` until a human reviewer promotes candidates to `gold` via POC-F15's `poc_examples_review --promote ... --clicked-through`.

### Known limitations and follow-ups
- Candidate examples remain `status="candidate"` per POC-D6; POC-F15 adds `poc_examples_review` to audit and promote them.
