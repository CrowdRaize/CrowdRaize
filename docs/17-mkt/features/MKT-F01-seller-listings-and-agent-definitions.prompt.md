# MKT-F01: Seller listings and agent definitions

Module: MKT (Agentic Marketplace)   Order: 1 of 11   Size: M
Depends on: ONBD-F07, PLAT-F12, PLAT-F14   Unlocks: MKT-F02

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/mkt-module.md` (MKT-A1 to A5) and the Implementation Reports of ONBD-F07 (verified engineers), PLAT-F12 (files) and PLAT-F14 (gateway). Reuse them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All MKT tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Let a verified engineer describe an AI agent for sale: what it takes in, what it returns, what it costs, and how it is delivered (a downloadable package or a hosted run) (FR12.1.1, UIFR9.4, module rules 1 to 3).

## 2. Context From Earlier Work
Exists as built:
- `IsActiveUser`, `HasRole(Role.ENGINEER)`, `@idempotent()`, `CursorPagination`, `audit.record`, `DomainError`.
- `files.services.require_clean`, `register_access_rule`; file kind `agent_package` (50 MB, zip/json) is declared; images use kind `other`.
- `jsonschema` is already a Core dependency.

Not built yet: no `crowdraise.marketplace` app.

If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional
1. Create the app `crowdraise.marketplace` (label `marketplace`) and register it.
2. Models `AgentListing`, `HostedAgentDefinition`, `AgentPackage` as in `module.md` §6, plus **`AgentListingVersion`** (MKT-A2): an immutable snapshot (`listing`, `version`, `content` JSON, `package_document`, `sha256`, `price_minor`, `per_run_fee_minor`, `currency`, `published_at`, unique on `listing, version`). `AgentListing.published_version` points to the one buyers see.
3. Endpoints under `/marketplace/seller/listings`: list, create, detail, `PATCH`, `DELETE` (drafts that were never published), `POST {id}/submit`, `POST {id}/unpublish`.
4. `schema_subset.validate(schema)` checks `inputs_schema` and `outputs_schema`: JSON Schema draft 2020-12, one flat object, 1 to 20 properties, types `string|number|integer|boolean` or `enum`, optional `title`, `description`, `default`, `required`, `minLength`, `maxLength`, `minimum`, `maximum`. Everything else (`$ref`, `pattern`, nesting, arrays) is refused with the path of the problem.
5. Hosted definition: `tools` from `{web_search, content_generation, social_post_draft, email_draft}`; `model` from `{standard, fast}` (MKT-A3); `system_prompt` 20 to 8,000 characters; `max_tokens_per_run` 256 to 8,000.
6. Submit checks completeness, moves to `pending_review` and stores the edited content on the listing. Nothing changes for buyers until approval.

### Business and validation rules
- Statuses: `draft → pending_review → published | rejected`; `rejected → pending_review`; `published → unpublished → pending_review`; `suspended` only by an Admin (F02).
- Editing a published listing keeps `published_version` on sale. The edit becomes the next version after approval.
- Title 5 to 80 characters, description up to 5,000, up to 5 samples. Money is integer minor units, `USD`. Price is 0 or between `MKT_MIN_PRICE_MINOR` (500) and 1,000,000; the per-run fee is 0 or 10 to 100,000; portable listings have no per-run fee.
- A `suspended` or `pending_review` listing cannot be edited: 409 `listing_locked`.
- Only the seller sees the hosted `system_prompt` and the package. Another engineer gets 404.
- The package must be clean and owned by the seller. Store its sha256.

### Non-functional
- Never log prompts, samples or descriptions. The list runs in a constant number of queries.

### Out of scope
- Review decisions (F02), browsing (F03), running anything (F07).

## 4. Design
- **Snapshots instead of a version counter alone.** A buyer must keep what they bought, and an unapproved edit must never go live.
- **A small schema subset.** The frontend builds the run form from it, and the runner validates against it; both need it simple.

## 5. Architecture Diagrams
```mermaid
stateDiagram-v2
  [*] --> draft
  draft --> pending_review: submit
  pending_review --> published: approve
  pending_review --> rejected: reject
  rejected --> pending_review: submit again
  published --> pending_review: edit and submit (old version stays on sale)
  published --> unpublished: seller
  unpublished --> pending_review: submit
  published --> suspended: admin
```

## 6. Implementation Steps
1. Create the app, models, constraints and migration.
2. Write `schema_subset.py`, then serializers and the state functions.
3. Write views, the file access rule and settings (`MKT_MIN_PRICE_MINOR`).
4. Run the checks; update the architecture file, `progress.md` and Section 9.

## 7. Done when
- [ ] `make lint` is clean. The full suite is green with fakes forced (your `infra/.env` may select real providers): `PROVIDER_EMAIL=fake PROVIDER_PUSH=fake PROVIDER_LLM=fake PROVIDER_OAUTH_GOOGLE=fake PROVIDER_OAUTH_LINKEDIN=fake make test`.
- [ ] `python manage.py makemigrations --check` reports no changes.
- [ ] Manual check: an engineer creates a hosted listing, submits it → `pending_review`; a founder gets 403.
- [ ] A schema with a nested object, `$ref` or 21 properties → 400 naming the path.
- [ ] Editing a published listing leaves `published_version` unchanged (shell).
- [ ] Another engineer's `GET` → 404.
- [ ] `/api/v1/schema` lists the seven `marketplace_seller_listing_*` operations.

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/mkt-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] `progress.md` updated
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report (left blank; the Implementer fills this in)
- Files created/modified (with one-line purpose each)
- Public interface as actually built (signatures/routes), including any deviations from Section 4 and why
- Commands run and real results (`make lint`, `make test` summary line, manual checks)
- Notes for the next engineer: how to call and extend this feature, pitfalls
- Known limitations and follow-ups
