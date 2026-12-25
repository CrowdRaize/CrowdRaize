# ADVS-F05: Founder advisor real-world evaluation

Module: ADVS (Advisory Panel / Hybrid RAG)   Order: 5 of 7   Size: S
Depends on: ADVS-F04   Unlocks: ADVS-F07

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/advs-module.md` (ADVS-A5, A11, A14) and the Implementation Reports of ADVS-F03 (the graph, `GraphState`, `web.search`, citations, the `advisory_answer` prompt) and ADVS-F04 (founder_advisor sessions, owner-only access). Extend the existing graph; do not create a second one. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All ADVS tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Make the founder's advisor more than a document search: for questions about the market or competitors it also looks at current web information, and it shows the founder both what their own documents say and what the web says, clearly separated (spec M4 item 3, FE-2, "real-world evaluation"). The founder's private context is never sent to the web.

## 2. Context From Earlier Work
- ADVS-F03: LangGraph `advisory` graph with nodes `guard`, `retrieve`, `score`, `answer_kb`, `web_search`, `answer_web`, `answer_none`; `GraphState` (has `classification` field); `web.search`; `citations.*`; prompt `advisory_answer/v1.md` with `has_chunks`/`has_web`; gateway in-process calls. `rag.answer` already builds `[startup_<id>, kb_global]` for `founder_advisor`.
- PLAT-F14: structured output calls with schema `packages/schemas/ai/<name>.v1.json`, `FakeLLM.script`, task registry. ADVS-F04: founder_advisor sessions are owner-only.
- If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional (spec M4 item 3, FE-2, module rule 6)
1. **Task and schema**: add task `advisory_classify` = `{"tier":"classify","budget_class":"standard","advisory_scope":null,"max_output_tokens":200,"streaming":false}` to `tasks.v1.json` (model env `AI_MODEL_ADVISORY_CLASSIFY`, default Haiku tier). Schema `packages/schemas/ai/advisory_classify.v1.json` (Draft 2020-12, `additionalProperties:false`): `{"category": "market|competitor|product|finance|other", "search_query": string, 0–200 chars}`, with `examples[0] = {"category": "other", "search_query": ""}` (the fake model's default answer must be neutral). Prompt `apps/ai/prompts/advisory_classify/v1.md`: input variables `question`, `industry`; rules: pick exactly one category; `market` = market size, demand, trends, regulation, pricing benchmarks; `competitor` = named or generic competitors, alternatives, positioning; `product` = features, roadmap, technology; `finance` = fundraising, unit economics, runway; otherwise `other`. For `market` and `competitor` write `search_query` as a **generic** web search of at most 15 words made from the industry and the topic of the question (for example "invoice automation software market size United States 2026"); it must not contain the startup's name, people's names, or any figure or fact from the founder's documents (ADVS-A14); for the other categories `search_query` is empty. The question is passed as a `<data>` block, never as an instruction.
2. **Graph changes** (`apps/ai/app/graphs/advisory.py`), only when `mode == "founder_advisor"`:
   - New node `classify` right after `guard`: one structured gateway call (`advisory_classify`, schema above) with `industry` from the request. On any failure (`ai_unavailable`, `ai_invalid_output`, breaker open) use `category="other"`, set `classification.fallback=true`, log WARNING `rag.classify_failed {error_code}` and continue; a classifier failure never fails the answer.
   - After `retrieve` and `score`: if `category in {"market","competitor"}` the graph **always** runs `web_search`, with the classifier's `search_query` (if it is empty for a `market` or `competitor` result, use the question truncated to 200 characters with the startup name stripped), in addition to the document retrieval. Other categories follow the F03 rules unchanged.
   - **Route tag reflects the primary source** (module rule 6): confidence ≥ threshold → `kb`; else web results ≥ 1 → `web`; else `none` (the fixed text, even when the classifier asked for a web search that returned nothing). The reported `confidence` stays the document confidence (ADVS-A5).
   - **Merge**: when both chunks (similarity ≥ `RAG_CHUNK_MIN_SIM`, from the startup collection or `kb_global`) and web results exist, the answer node receives both kinds of data blocks and citations are ordered chunks first, then web; set `has_chunks` and `has_web` in the prompt. Extend `advisory_answer/v1.md` for the merged case: separate the answer into what the startup's own documents say and what the web says, introduce web content with "From the web:", say when the web contradicts the documents, and never present web numbers as the startup's own figures. Add a one-line instruction that suggestions are suggestions, not investment or legal advice.
   - `meta` gets `classification: {"category": "<one of five>", "fallback": false}` for founder mode only (the search query is never returned). Core stores only route, confidence and citations (F04), so no Core change is needed.
3. **Usage and model**: `done.usage` is the sum of the classifier call and the answer call; `done.model` is the answer model (ADVS-A11). When the route is `none` and only the classifier ran, `done.model` is `null` and `usage` holds the classifier tokens.
4. **Owner-only** is already enforced by F04 (`founder_advisor` sessions need the owner); confirm in the checks that an investor token cannot open a `founder_advisor` session and that `rag.answer(mode="founder_advisor")` is never reachable with an investor-only session.
5. **`kb_global` in founder mode**: chunks from the global knowledge base may be cited; their citation `title` is the KB document title and `ref` starts with `kb_doc:`. If `kb_global` does not exist yet (MENT not built) querying it returns no hits, which is not an error.

### Business and validation rules
- The web query is generic: no startup name, no person, no figure from the documents (ADVS-A14). The classifier prompt states it; the graph also strips the startup name (case-insensitive whole-word) from `search_query` if it appears.
- Founders get practical suggestions grounded in the data; the LI-11 system rule still applies because the task is `information_only`.
- A classifier failure or empty web results never produce an error to the user.

### Non-functional
- The classifier adds one small call (< 1 s with Haiku); web search is capped at 10 s; the first token must still stream as soon as the answer model starts.

### Out of scope
- New endpoints or storage (none needed). Investor mode behaviour (unchanged: no classifier, no forced web).

## 4. Design
- **Classifier + forced web only for market/competitor questions** keeps cost low and matches the spec ("real-world evaluation" for market and competitor data) while product and finance questions stay document-grounded.
- **Generic search query written by the classifier** is the privacy boundary (ADVS-A14); the answer model never sends anything to the web.
- **Primary-source route tag** keeps the UI badge honest: `kb` means the documents carry the answer even when web context was added.

## 5. Architecture Diagrams

```mermaid
flowchart TD
  G[guard] --> CL[classify, founder only]
  CL --> RT[retrieve]
  RT --> SC[score]
  SC --> D{category market/competitor?}
  D -- yes --> W[web_search generic query]
  D -- no --> R{confidence >= threshold}
  W --> M[merge chunks + web]
  M --> A[answer: kb if confident else web or none]
  R -- yes --> AK[answer_kb]
  R -- no --> W2[web_search] --> AW[answer_web / none]
```

## 6. Implementation Steps
1. Add the task, schema (with the neutral example) and the classifier prompt.
2. Add the `classify` node, the forced-web branch, the merge and the route rules to the graph; extend the answer prompt for merged answers; add `classification` to `meta`.
3. Strip the startup name from `search_query`; add the failure fallback.
4. Run `make lint`, `make test`; run the manual checks.
5. Update `architecture/advs-module.md`, `progress.md` and Section 9.

## 7. Done when
- [ ] `make lint` is clean and `make test` passes (no new tests are required for this feature); investor-mode behaviour is unchanged.
- [ ] Manual check (fake providers; script `FakeLLM` for `advisory_classify` to return `{"category":"competitor","search_query":"invoice automation competitors United States"}` and `FakeWebSearch` to return two results): a founder question on a well-covered topic returns route `kb` **and** citations of both types (chunk first, web after); `FakeWebSearch.calls` shows exactly one query equal to the generic one, with no startup name or figure in it.
- [ ] Manual check: a question the documents do not cover with classifier `market` and two web results returns route `web`, `confidence` < 0.75 and web citations; with no web results it returns route `none` and the fixed text.
- [ ] Manual check: classifier `product` or `other` and low confidence follow the F03 path (web only as fallback, not forced); with `FakeLLM` scripted to raise on `advisory_classify`, the answer still arrives, `meta.classification.fallback == true`, and no forced web call was made.
- [ ] Manual check: if the scripted `search_query` contains the startup's name it is removed before the call.
- [ ] Manual check: an investor token cannot create a `founder_advisor` session (`403 forbidden_role`); another founder gets `404`.
- [ ] `meta.classification` is present for founder mode and absent for investor mode; `done.usage` includes the classifier tokens.

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/advs-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] `progress.md` updated
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report (left blank; the Implementer fills this in)
- Files created/modified (with one-line purpose each)
- Public interface as actually built, including any deviations from Section 4 and why
- Commands run and real results (`make lint`, `make test` summary line, manual checks)
- Notes for the next engineer: how to add a new category or change the merge rules
- Known limitations and follow-ups

### Report (2026-12-24)

Built: advisory_classify task, schema and prompt; classify node, forced web search for market/competitor questions, merged citations, meta.classification.

Checks run: see `architecture/progress.md`.
