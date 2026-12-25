# Live handoff test: pitch → project context → documents + PoC → public link

Date: 2026-12-16. Local Docker stack (`infra/docker-compose.yml`), real LLM (`PROVIDER_LLM=real`).
Test startup: "ShelfLife", a fictional expiry tracker for independent pharmacies. The founder's nine
answers and the driver are in `scripts/e2e_handoff.py` (pitch → wait for the automatic handoff → download →
publish); `scripts/finish_docs.py` regenerates failed documents. Both read `SEED_PASSWORD` from the environment.
Run: `SEED_PASSWORD=… FOUNDER_EMAIL=founder2@demo.crowdraise.app python scripts/e2e_handoff.py <out_dir>`.

**Use `run5/`.** Runs 2–4 are kept as evidence of the bugs found on the way; their documents were built from
an almost empty project context and should not be shown to anyone.

## What happens when a founder finishes the pitch (now automatic)

```
founder answers 9 pitch steps ──► ProjectContext v1 (pitch.completed event)
                                     ├─► documents: feasibility ─► deck (PPTX), proposal (PDF), summary (PDF)
                                     └─► PoC: spec generation ─► 9 checks (incl. AI fit check) ─► draft
founder publishes PoC ──► snapshot pushed to poc-runtime ──► public link https://<POC_BASE_URL>/<poc_id>
```

Before this work the documents did not start by themselves; only the PoC did. `pitch.completed` now
starts both (`startups/events.py` → `artifacts.service.auto_generate_on_pitch_completed`,
switch `PITCH_AUTO_GENERATE_DOCUMENTS`, default on).

## run5 result (OpenAI provider, all fixes deployed)

| Item | Result |
|---|---|
| Pitch | 9/9 steps completed from the founder's own answers, **0 forced**, 0 rejected answers |
| Project context | problem evidence, $149/store/month pricing, 45/25/15/10/5 use of funds, SAM with basis all captured |
| Handoff | pitch completed 17:51:11 UTC → feasibility + PoC jobs started with no manual call |
| PoC | `tzgrhvrusw`, template `saas_dashboard`, AI fit check **4/5**, published 17:53:32, `http://localhost:8030/tzgrhvrusw` → 200 |
| Feasibility | 9-page PDF, score **56/100 "viable"**, quality review passed (3.75/5) |
| Pitch deck | 13-slide PPTX with speaker notes, 3 tables, 2 charts; quality review **flagged** (2.50/5, grounding 2) |
| Proposal | 7-page PDF; quality review flagged (3.00/5) |
| One-page summary | 1-page PDF; quality review flagged (3.10/5) |

Honest caveats on run5:
- The first automatic document attempt failed (feasibility `slot_validation_failed`); documents were then
  regenerated with `POST /startups/{id}/generate` after the template-rules and renderer fixes below.
  The auto-handoff itself fired correctly (also seen in run2 and run4).
- "Flagged" means the platform's own reviewer found weak grounding in some sections (market, financials).
  Flagged documents can still be published after the founder confirms; they are never hidden.
- **The deck's last slide links to `https://poc.crowdraise.app/tzgrhvrusw`**, the PoC's public URL. That domain
  does not resolve yet, so nobody outside this machine can open the link until `POC_BASE_URL` points at a real
  domain (see below).
- Why the deck was flagged: the feasibility model described the founder's SAM ($34M) and price ($149/store/month)
  in its notes but left the numbers empty, so slides 5–6 show "Not provided" / "Data gap". Fix 13 below now copies
  founder-given numbers by code; it is unit-tested but was **not** re-run live (both demo founders had used their
  daily AI quota by then).
- Provider: `infra/.env` was switched from Groq to OpenAI at 21:44 local time, outside this test. Runs 3–5
  used OpenAI. Groq (the SRS provider) hit rate limits on parallel jobs in run2.

## How the scores are produced (what we can defend)

**Feasibility report** (`startups/artifacts/feasibility.py`, prompt `apps/ai/prompts/artifact_feasibility/v1.md`):
- Six dimensions, each scored 0–100 by the model **with a written rationale**: market, solution,
  business model, financials, legal and regulatory, team and operations.
- The overall score is computed by code, not the model: the plain average of the six, rounded.
- Verdict by code: ≥70 strong, 45–69 viable, <45 weak.
- Anything the founder did not give is a **data gap**, shown as "Data gap: …" — never filled in. Every
  model estimate is labelled "Estimate" and listed under assumptions (at least 3 required).
- Code checks before anything is stored: placeholder text, use of funds must add to 100%, facts copied
  from the pitch must match exactly, template word/row limits.

**Quality review of every document** (`startups/quality.py`), a second AI pass scoring 1–5:
grounding 30%, specificity 20%, consistency 15%, completeness 15%, investor usefulness 10%,
clarity 10%. Pass needs weighted ≥3.5, every dimension ≥3 and grounding ≥4; otherwise "flagged".

What to say if challenged: the six dimension scores are AI judgements, but each has a visible
rationale, the arithmetic and verdict are deterministic, and the system is built to expose missing
data rather than invent it (run3 with an empty context scored 34 "weak" with gaps listed, not a made-up story).

## Bugs found by the live runs and fixed (all uncommitted)

| # | Bug | Effect | Fix |
|---|---|---|---|
| 1 | Pitch model only told field *names*, not shapes | every structured answer rejected; steps could only be force-completed → empty context | step JSON Schema + example passed to `pitch_turn`; one retry with failing paths; no "complete" reply when it isn't |
| 2 | Document templates' word/row limits never sent to the model | feasibility failed slot validation; everything waiting on it failed | `template_rules` data block; 3 attempts instead of 2 |
| 3 | Document calls used the gateway default budget (8000 in+out) | proposal JSON cut off (`LengthFinishReasonError`) | explicit `token_budget` 32000 for documents and quality checks |
| 4 | PoC fit check, AI chat edits and upgrade codegen used wrong schema ids / prompt versions | all three always failed against a real model (fake LLM hid it) | `ai/…` schema ids, `v1` prompts, test that every id resolves to a file. Fit check verified live (scored 2/5 then 4/5); chat edits and upgrade codegen not run live |
| 5 | PoC template = first keyword match | "healthtech" pharmacy SaaS got the patient-appointment template (fit 2/5) | most keyword hits wins; inventory keywords |
| 6 | Deck crashed on a blank projection / null value | deck failed | blank values shown as "Not provided" / "Data gap" |
| 7 | Feasibility PDF crashed on a null unit-economics value | feasibility failed | same |
| 8 | Deck table rows were one line tall | a long competitor note failed the whole deck | rows wrap, font shrinks to 10 pt, fail only if the table hits the footer |
| 9 | Feasibility failure left deck/proposal/summary queued forever | "generation in progress" blocked retries | dependents marked failed |
| 10 | AI rate-limit / outage failed jobs permanently | one 429 lost a document or PoC | jobs retry (30 s, 120 s) on `ai_unavailable` |
| 11 | Forced pitch step with a wrongly shaped draft | 500 on the final step | draft salvaged field by field |
| 12 | Published PoC whose snapshot push failed stayed 404 | dead public link | periodic retry sweep (`poc.retry_pending_snapshots`, every 10 min) |
| 13 | Founder numbers left null by the feasibility model | SAM and price shown as missing although the founder gave them | copied from the project context by code (like the facts and use of funds) |

Tests (run the `make test-core` way, on a separate database): core **1,496 passed, 1 failed**; the failure is
`poc/tests/test_quotas.py::test_poc_t51_concurrency_at_19_of_20`, an advisory-lock deadlock that only happens
inside the full suite (the file passes 3/3 on its own; neither it nor the quota code was changed). AI service:
115 passed. Each fix has a regression test.

## Public PoC links for people outside the platform

- Publishing a version writes a snapshot and makes the PoC readable at `POC_BASE_URL/<poc_id>` with no login.
  Every page shows a "Demo — not a real product" banner. The link stops working on unpublish, takedown
  or expiry (90 days).
- Locally it works at `http://localhost:8030/<poc_id>`. `POC_BASE_URL` is `https://poc.crowdraise.app`,
  which does not resolve yet, so the URL the app shows cannot be opened outside this machine.
- To make it really shareable: point a real HTTPS subdomain (e.g. `poc.<your-domain>`) at the
  `poc-runtime` service and set `POC_BASE_URL` to it. For a one-off demo, an HTTPS tunnel to port 8030
  works (the runtime's cookie is `Secure; SameSite=None`, so plain HTTP will not do). Nothing has been
  exposed publicly during this test.

## Daily AI quota (worth knowing before a demo)

Each founder has `AI_DAILY_TOKEN_QUOTA=200000` tokens a day. Measured on founder2 today: pitch plus the first
automatic attempt about 85k, three failed feasibility attempts about 26k, one successful set of four documents
with their quality reviews about 90k, ending at 200,307. A clean pitch plus one document set fits in a day; a
failed cycle leaves no room to regenerate until midnight UTC. Run4's documents failed with `ai_quota_exceeded`
for this reason. The retries added here (pitch answer retry, 3 template attempts) make a failure cost more but
make one far less likely. The quota was not changed.

## Prompt edited in place

`apps/ai/prompts/pitch_turn/v1.md` gained the step schema and example (fix 1) without a version bump, so old and
new transcripts both record `ai_prompt_version: v1`. No prompt-versioning rule exists in the repo docs; if you
want one, move the change to `v2.md` and point `startups/pitch.py` at it.

## Deployment state

The running `core`, `worker`, `beat` and `ai` containers were hot-patched with `docker cp` (about 15 files). Recreating them
drops the fixes until the images are rebuilt (`make up-app`). Nothing is committed.
