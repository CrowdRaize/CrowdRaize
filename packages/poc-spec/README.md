# poc-spec (`poc_spec.v1`)

Canonical JSON Schema, structural validator, safety checker, and JSONLogic allow-list for CrowdRaise PoC specs.

- **Canonical schema:** `poc_spec/schema/poc_spec.v1.json` (JSON Schema Draft 2020-12).
- **AI service copy:** `packages/schemas/poc/poc_spec.v1.json` (byte-identical copy kept in sync via `scripts/sync_poc_schema.py`).
- **Fixtures:** `poc_spec/fixtures/valid/*.json`, `poc_spec/fixtures/invalid/*.json`, and `poc_spec/fixtures/expected.json`.

## Frontend engineer note

The frontend engineer (`apps/poc-web`) validates PoC specs in TypeScript against the **same** schema file (`poc_spec/schema/poc_spec.v1.json`) and fixture set (`poc_spec/fixtures/`), ensuring Core, the AI service, the runtime, and the web renderer agree on `poc_spec.v1`.
