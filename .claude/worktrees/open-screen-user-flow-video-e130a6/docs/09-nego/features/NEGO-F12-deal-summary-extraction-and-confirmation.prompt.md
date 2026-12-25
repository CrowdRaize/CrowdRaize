# NEGO-F12: Deal summary extraction and confirmation

Module: NEGO (Assisted Chat Mode / Negotiation)   Order: 12 of 13   Size: M
Depends on: NEGO-F11, NEGO-F09   Unlocks: NEGO-F13, CNTR-F01, LEGAL-F01

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/nego-module.md` (assumptions NEGO-A1 …, rules, planned design) and the Implementation Reports of NEGO-F01 (status machine, `deals.on_reopen`), NEGO-F04 (hooks, validators), NEGO-F09, NEGO-F11 (required rules, formatting), PLAT-F14/F16/F20, PLAT-F06. Reuse what they built; do not duplicate it. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All NEGO tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
"Finalise deal": turn the confirmed terms (plus a flagged AI fill of missing optional fields from the chat) into a versioned, structured Deal Summary (§8.5.4) that both parties confirm. Show both platform fees with exact amounts. A change anywhere resets both confirmations; when both confirm the deal becomes `agreed` and hands off to CNTR (FR5.1.3–5.1.4, spec M5 item 8, module rules 10, 11).

## 2. Context From Earlier Work
- NEGO-F01: `deals.transition`, `deals.on_reopen` hook list, stub `deals.confirmed_summary`. NEGO-F04: `terms.register_change_hook`, `validate_value`, `allowed_keys`. NEGO-F09: structured-extraction pattern (`ai.structured`, `user=None`). NEGO-F11: `required.required_keys/missing_required`, `format_money`.
- PLAT-F20: `settings.get("platform_fee_investor_pct")`, `settings.get("platform_fee_founder_pct")` (`1.00` each). PLAT-F16: catalogue entries `deal.summary_ready`, `deal.summary_confirmed` (in_app, email, push). PLAT-F06 audit. PLAT-F14 task registry.
- If any of these is missing or named differently, adapt the call site and say so in your report; if something is missing entirely, stop and report.

## 3. Requirements
### Functional (FR5.1.3–5.1.4, §8.5.4, rules 10, 11)
1. **Model `DealSummary(BaseModel)`**: `deal` FK, `version` int (1, 2, … per deal), `status` ∈ draft|confirmed|superseded, `terms` jsonb (key → normalised value, §8.5.4 keys), `term_sources` jsonb (key → `confirmed_term` | `ai_extracted`), `unconfirmed_terms` jsonb (`[{key, state}]`), `conflicts` jsonb (`[{term_key, confirmed_value, extracted_value}]`), `fees` jsonb, `fee_rates` jsonb, `source_hash` text, `founder_confirmed_at`, `investor_confirmed_at`, `review_status` ∈ not_run|pending|complete|llm_unavailable (default `not_run`), `review_findings` jsonb list (default `[]`), `created_by_party`, `superseded_reason` ∈ new_version|terms_changed|changes_requested|reopened null, `changes_message` text null, `changes_requested_by` null. Unique `(deal, version)`; partial unique: one `draft` per deal.
2. **`POST /api/v1/deals/{id}/summary`** (no body; "Finalise deal"). Participant, deal `open` or `summary_pending` (else `409 illegal_transition`/`deal_locked`). Max 10 creations per deal per UTC day (`429 rate_limited`). In one transaction (deal row locked):
   1. `source_hash` = SHA-256 of the canonical JSON of the confirmed terms `{key: {value, version}}`. If a draft exists with the same hash → return it with `200` unchanged.
   2. Required check: every key from `required_keys(...)` must be a **confirmed** term. Otherwise `422 summary_invalid` with `details {missing_required: [...], unconfirmed_required: [...]}` (nothing is created).
   3. Build `terms` from all confirmed terms (`term_sources = confirmed_term`); list non-confirmed present terms in `unconfirmed_terms` (they are not part of the summary).
   4. **AI fill**: task `deal_summary_extract` (tier `chat`, `budget_class` `essential`, `advisory_scope` null, max 1,500 output tokens), prompt `deal_summary_extract` v1, schema `ai/deal_summary_extraction.v1` = `{fields: [{term_key, value, source_seq, evidence (≤200 chars)}]}`. Input data blocks: `deal_messages` (shared messages, newest first until 60,000 characters, hidden excluded), `confirmed_terms`, `wanted_keys` with value formats (every allowed key that is not an unconfirmed present term). `user=None`. For each field: validate with `validate_value` and the template filter (invalid or not allowed → dropped); if the key is **absent** from the confirmed terms and not required → add it to `terms` with `term_sources[key] = ai_extracted`; if the key is **confirmed** and the extracted value differs → add to `conflicts` (the confirmed value stays, the conflict is only reported); required keys are never AI-filled. AI failure → skip the fill (`ai_fill: "skipped"` in the response), do not fail.
   5. **Fees** (NEGO-A13): read the two rates from settings; store them in `fee_rates`. Rounding half-up with `Decimal` per payment and per release: `fees = {currency, investor_fee_pct, founder_fee_pct, payments: [{seq, due_date, amount_minor, investor_fee_minor, total_minor}], releases: [{seq, title, due_date, release_amount_minor, founder_fee_minor, net_minor}], totals: {investor_fee_minor, investor_total_payable_minor, founder_fee_minor, founder_net_total_minor}}`. `payments` come from `funding_phases`, or one row `{seq 1, due_date null, amount = investment_amount}` for `lump_sum`. `releases` come from `milestones` (per release: founder fee = round(release × founder pct / 100), net = release − fee). Σ founder fees + Σ net = Σ releases (A-19). If the data needed (amount, milestones) is missing the fee block is `null` (cannot happen after step 2).
   6. Supersede an existing draft (`superseded_reason = new_version`), insert version N+1 as `draft`, set `created_by_party`; if the deal was `open`, `deals.transition(deal, "summary_pending")`.
   7. Run the review hooks (F13 registers them; none yet → `review_status = not_run`): `summary.register_review_hooks(deterministic_fn, async_fn)`; the deterministic function runs here and stores `review_findings`; the async function is scheduled after commit and sets `review_status = pending` first.
   8. Audit `deal.summary_created {deal_id, version}`; `events.emit("deal.summary_ready", {deal_id, version})`; after commit `notify` both parties `deal.summary_ready` (dedupe `deal.summary_ready:{deal}:{version}:{user}`); publish `summary.updated` on the shared channel. Return `201` with the summary shape.
3. **Summary shape**: `{id, deal_id, version, status, terms, term_sources, unconfirmed_terms, conflicts, fees, founder_confirmed, investor_confirmed, my_confirmed, review_status, review_findings, ai_generated (true when any term is ai_extracted), ai_filled_keys, created_by_party, created_at}`. `GET /api/v1/deals/{id}/summary?version=` returns the latest (or the given) version, any status; `404 not_found` when none. Participant only.
4. **`POST /api/v1/deals/{id}/summary/{version}/confirm`** — the caller's party. Latest version and `draft` only, else `409 version_conflict` (details `current_version`). `review_status == pending` → `409 review_pending`. Any finding with `blocking == true` → `422 summary_invalid` with `details {findings: [...]}`. Set the caller's `*_confirmed_at` (idempotent). When both are set: `status = confirmed`, `deals.transition(deal, "agreed")`, audit `deal.summary_confirmed {deal_id, version}` and `deal.agreed`, `events.emit("deal.summary_confirmed", …)` and `events.emit("deal.agreed", {deal_id, summary_version})`, after commit `notify` both `deal.summary_confirmed`. A single confirmation only audits `deal.summary_party_confirmed {deal_id, version, party}` and publishes `summary.updated`. Response: the summary.
5. **`POST /api/v1/deals/{id}/summary/{version}/request-changes`** `{message}` (10–2,000 chars, OQ-FE-63) — latest draft only. Set `status = superseded`, `superseded_reason = changes_requested`, `changes_message`, `changes_requested_by`; `deals.transition(deal, "open")`; post a system message "<Founder|Investor> requested changes to the deal summary: <message>" (`meta {"kind": "changes_requested", "party"}`); audit `deal.summary_changes_requested`; publish `summary.updated` and `deal.updated`. Returns `200` with the superseded summary.
6. **Resets** (module rule 11): register a term change hook (F04) for `created|value_changed|removed` — if a `draft` summary exists: supersede it (`terms_changed`), `deals.transition(deal, "open")`, post the system message "The deal summary was withdrawn because a term changed. Finalise again when you are ready." and publish `summary.updated`. Terms `agreed|confirmed` kinds do not reset. Append to `deals.on_reopen` a handler that supersedes a `confirmed` summary with reason `reopened` (used by LEGAL request-changes).
7. **Python interface**: `deals.confirmed_summary(deal) -> DealSummary | None` (latest `confirmed` summary; replaces the F01 stub), `deals.summary_for(deal, version)`.

### Business and validation rules
- Confirmed term values always win over the AI fill; conflicts are shown, never silently resolved (§8.5.4).
- Required terms before a summary exists (rule 10); invariant and template-set problems are review findings that block confirmation (F13, NEGO-A5).
- Confirmation is bound to the summary version; a newer version supersedes the older and starts with both confirmations empty (rule 11).
- The investor's fee is added on top of each payment; the founder's fee is deducted from each release; both are exact, and rates come from settings until FUND stores them per contract.
- Summary terms and fees are shared data; positions and agent outputs never enter the summary or its AI prompt.

### Non-functional
- Creation p95 < 8 s with the real model (AI fill dominates); without the AI fill < 300 ms.

### Out of scope
- Findings content and the review agent (F13); contract creation (CNTR-F01).

## 4. Design
- **`source_hash` idempotency** stops a double click from creating versions and notifications.
- **Review as hooks** keeps F12 usable on its own; F13 only registers functions.
- **Confirm blocks on findings, creation blocks only on missing required terms** so the parties see what is wrong (NEGO-A5).
- **Fees computed once and stored** so the displayed amounts equal the contract snapshot later.

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant P as Party
  participant S as POST /summary
  participant X as AI fill (optional)
  participant R as review hooks (F13)
  participant Q as other party
  P->>S: Finalise deal
  S->>S: required terms confirmed?
  S->>X: extract missing optional fields
  S->>S: fees, version N+1, deal summary_pending
  S->>R: deterministic now, LLM later
  S-->>Q: deal.summary_ready
  P->>S: confirm vN
  Q->>S: confirm vN
  S->>S: both confirmed, deal agreed, deal.agreed
```

```mermaid
stateDiagram-v2
  [*] --> draft: create
  draft --> superseded: term changed / changes requested / new version
  draft --> confirmed: both confirm
  confirmed --> superseded: reopened (LEGAL)
```

## 6. Implementation Steps
1. Model, migration, `summary.py` (build, hash, fees, supersede, confirm).
2. AI fill: registry entry, schema, prompt file, call and validation.
3. Endpoints, serializers, OpenAPI examples (all error codes).
4. Hooks (term change, `on_reopen`), review-hook registry, events, notifications, audit, `deals.confirmed_summary`.
5. Run `make lint`, `make test`, `make test-ai`, manual checks; update architecture, progress and Section 9.

## 7. Done when
- [ ] Migration applies; `make lint`, `make test` and `make test-ai` pass (no new tests required).
- [ ] Manual check: with required terms unconfirmed, `POST /summary` → 422 `summary_invalid` listing `missing_required` and `unconfirmed_required`; confirm every required term (equity example) → 201, deal `summary_pending`, `deal.summary_ready` notification for both, a `summary.updated` WS event.
- [ ] Manual check: `POST /summary` again with no change → 200 same version; change any term → deal back to `open`, the draft is `superseded` (`terms_changed`) and a system message appears; Finalise again → version 2.
- [ ] Manual check (FakeLLM scripted): an extracted `vesting` is added with `term_sources.vesting = ai_extracted` and `ai_generated true`; a contradicting value for a confirmed term appears under `conflicts` and the confirmed value stays; an invalid or out-of-template extraction is dropped; an AI outage still creates the summary.
- [ ] Manual check: fees for an equity deal of $300,000.00 in three phases and two milestones at 1.00% / 1.00% show per-payment investor fees and per-release founder fees, Σ founder fees + Σ net = Σ releases; change the rates with `settings.set` and a new version uses them (older versions keep theirs).
- [ ] Manual check: founder confirms → `my_confirmed true`, deal still `summary_pending`, no `deal.agreed`; investor confirms → summary `confirmed`, deal `agreed`, events `deal.summary_confirmed` and `deal.agreed`, both notified; confirming an old version → 409 `version_conflict`; confirming twice → 200.
- [ ] Manual check: `request-changes` with a 5-char message → 400; valid → summary superseded, deal `open`, system message in chat; after `deals.reopen_for_changes` on an `agreed` deal the confirmed summary becomes `superseded` (`reopened`).
- [ ] `deals.confirmed_summary(deal)` returns the confirmed summary; the 11th creation in a day returns 429.

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/nego-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] `progress.md` updated
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report (left blank; the Implementer fills this in)
- Files created/modified (with one-line purpose each)
- Public interface as actually built (signatures/routes), including any deviations from Section 4 and why
- Commands run and real results (`make lint`, `make test` summary line, manual checks)
- Notes for the next engineer: how to call and extend this feature, pitfalls
- Known limitations and follow-ups
