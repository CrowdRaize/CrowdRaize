# ADMN-F02: Platform settings and admin management API

Module: ADMN (Admin Panel & Dispute Resolution)   Order: 2 of 15   Size: S
Depends on: ADMN-F01, PLAT-F20   Unlocks: ADMN-F19

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/admn-module.md` (ADMN-A5) and the Implementation Reports of PLAT-F20 (`settings_service`) and AUTH-F10 (`/admin/admins`). Reuse them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All ADMN tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Let a Super Admin read and change the platform switches and limits, with a reason, and never switch on held payments without the required approvals (FR14.1.2, §1.3, §1.4, module rule 12).

## 2. Context From Earlier Work
- `settings_service.set_many(changes, *, actor, reason)` already validates types, enforces the launch gate (`stripe_approval_ref` and `counsel_opinion_ref`, 422 `launch_gate_not_met`), audits before and after, and emits `settings.changed`. **Do not write a second validator.**
- `platform.settings` registry with each key's type and default.
- `GET /admin/admins` and the other admin account endpoints exist (AUTH-F10).
- `IsSuperAdmin`, notification type `settings.changed`.
- If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional
1. `GET /admin/settings` → `{settings: [{key, value, default, type, group, description, updated_at, updated_by, needs_confirmation}]}`, grouped as `switches`, `fees`, `disputes`, `money`, `ai`, `approvals`.
2. `PUT /admin/settings {changes: {key: value}, reason, confirm?}` with `Idempotency-Key`, through `set_many`. All changes or none.
3. Switches (`HELD_PAYMENTS_ENABLED`, `LEGAL_DRAFTING_MODE`, `CHARGING_ENABLED`, `UPGRADE_TIER_ENABLED`) need `confirm` equal to the key name; otherwise 400 `confirmation_required`.
4. `GET /admin/settings/history?key=&cursor=` from the audit log.
5. Check that `GET /admin/admins` gives the screen what it needs (name, email, areas, 2FA state, status, last login). Add missing fields to the AUTH serializer; do not create a new endpoint.

### Business and validation rules
- Super Admin only, for reading too. The reason is 10 to 2,000 characters.
- Unknown key, wrong type or value outside its range → 400 with the key.
- The rate at which a fee was charged is stored on each payment already; a change affects only later payments. Say so in the endpoint description.
- `settings.changed` goes to every Super Admin with keys and names, without secret values. The registry holds no secrets.

### Non-functional
- A changed value is visible to all processes within the settings cache time; state that time in the report.

### Out of scope
- Creating or changing Admins (AUTH). New settings.

## 4. Design
- **Thin endpoints over existing services.** The launch gate must exist in exactly one place.

## 5. Architecture Diagrams
```mermaid
sequenceDiagram
  participant S as Super Admin
  participant A as adminpanel
  participant P as settings_service
  S->>A: PUT settings, reason, confirm
  A->>P: set_many
  P->>P: validate, launch gate, audit
  P-->>S: settings.changed
```

## 6. Implementation Steps
1. Add group and description data to the registry if missing.
2. Write the views and history.
3. Run the checks and update the documents.

## 7. Done when
- [ ] `make lint` is clean. The full suite is green with fakes forced (your `infra/.env` may select real providers): `PROVIDER_EMAIL=fake PROVIDER_PUSH=fake PROVIDER_LLM=fake PROVIDER_OAUTH_GOOGLE=fake PROVIDER_OAUTH_LINKEDIN=fake make test`.
- [ ] `python manage.py makemigrations --check` reports no changes.
- [ ] Manual check: switching on `HELD_PAYMENTS_ENABLED` without both references → 422 `launch_gate_not_met`; with them → 200.
- [ ] Two changes where one is invalid → nothing changed.
- [ ] A switch without `confirm` → 400; an Admin who is not Super Admin → 403.
- [ ] The history shows old value, new value, actor and reason.
- [ ] `/api/v1/schema` lists `admin_settings_get`, `admin_settings_update`, `admin_settings_history`.

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/admn-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] `progress.md` updated
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report (left blank; the Implementer fills this in)
- Files created/modified (with one-line purpose each)
- Public interface as actually built (signatures/routes), including any deviations from Section 4 and why
- Commands run and real results (`make lint`, `make test` summary line, manual checks)
- Notes for the next engineer: how to call and extend this feature, pitfalls
- Known limitations and follow-ups
