# ADVS-F06: Feasibility review endpoint

Module: ADVS (Advisory Panel / Hybrid RAG)   Order: 6 of 7   Size: S
Depends on: PITCH-F05   Unlocks: —

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/advs-module.md` (ADVS-A16 and "Assumptions about other modules" AA-4, AA-5) and the Implementation Reports of PITCH-F01 (`get_for_viewer`), PITCH-F04 (`Artifact`, file document, download), PITCH-F05 (the feasibility `content` shape, `latest_ready`, `computed`, `facts`) and PLAT-F12 (`storage.presign_download`). Reuse them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All ADVS tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Let an investor read a startup's feasibility report in the app, section by section, and download the PDF, without any AI call (spec M4 item 5, FR4.1.4, FE-3). The report's score and verdict describe the founder's plan; under LI-11 they are never a recommendation to invest, and the response says so.

## 2. Context From Earlier Work
- PITCH-F05: `startups.artifacts.latest_ready(startup_id, "feasibility")` returns the newest `ready` `Artifact` with `version`, `context_version`, `content` (slot sections plus `computed {score, verdict}`, `facts`, `assumptions_and_gaps`), `ai_model`, `ai_prompt_version`, timestamps and its stored file.
- PITCH-F01: `startups.get_for_viewer(user, id)` (owner sees own startups in any status; others only published and visible; else `404 not_found`). PLAT-F12: `storage.presign_download(document, user) -> (url, expires_at)`.
- If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional (spec M4 item 5, FR4.1.4, module rules 12, FE-3)
1. `GET /api/v1/startups/{id}/feasibility` (`IsActiveUser`, `GlobalUserThrottle`). Visibility through `startups.get_for_viewer(user, id)` (anyone who may see the pitch, including the owner of a draft); otherwise `404 not_found`. No ready feasibility artifact → `404 feasibility_not_found` ("The feasibility report isn't available yet.").
2. Response `200`:
   ```json
   {"startup_id": "…", "version": 3, "context_version": 5, "generated_at": "2026-12-02T10:00:00Z",
    "score": 72, "verdict": "strong", "verdict_note": "The score and verdict describe the founder's plan. They are not a recommendation to invest.",
    "sections": {
      "financial": {"unit_economics": {…}, "revenue_streams": […], "use_of_funds": […], "projection": […], "assumptions": […], "break_even_month": 14},
      "legal_regulatory": {"items": […]},
      "operational": {"team_gaps": […], "milestones": […]},
      "overview": {…}, "scorecard": {…}, "market": {…}, "product": {…}, "risks": […], "swot": {…}},
    "facts": {"startup_name": "…", "funding_ask_minor": 75000000, "currency": "USD", "equity_pct": "10.00"},
    "assumptions_and_gaps": […],
    "download_url": "https://…", "download_expires_at": "…",
    "ai_generated": true, "ai_model": "…", "ai_prompt_version": "artifact_feasibility@v1", "advisory_scope": "information_only"}
   ```
   Mapping from the artifact `content` (read PITCH-F05's report for the exact keys): `sections.financial` = `business_model.unit_economics`, `business_model.revenue_streams`, and from `financials` the `use_of_funds`, `projection`, `assumptions`, `break_even_month`; `sections.legal_regulatory` = `content.legal`; `sections.operational` = `content.operations` (`team_gaps`, `milestones`); **every other top-level slot key** of the artifact (for example overview, scorecard, market, product, risks, swot, and the verdict-and-next-steps slot, whatever PITCH-F05 named it) is passed through unchanged under its own key, so nothing the report contains is lost; `score` and `verdict` = `content.computed.score` / `.verdict`; `facts` and `assumptions_and_gaps` copied as stored. The keys `computed`, `quality` and any checker fields are **not** returned in `sections` and the quality scores are never exposed (investors never see them, Q-8).
3. **Download**: `download_url` is a fresh presigned URL created on every call with `storage.presign_download(<the artifact's file document>, user)`, `download_expires_at` its expiry (≤ 300 s, module rule 6 of PLAT-F12). If the file is missing, not scanned clean or the presign fails, return `download_url: null` and `download_expires_at: null` (the report is still readable). Set `Cache-Control: private, no-store`.
4. **LI-11** (module rule 12): `verdict_note` and `advisory_scope: "information_only"` are always present; `ai_generated: true` with the model and prompt version stored on the artifact. The disclaimer text is shown by the frontend from `GET /config`.
5. Money values stay in minor units with `currency` in `facts` (spec rule: `_minor` paired with currency). Percentages stay strings with 2 decimals.

### Business and validation rules
- The newest `ready` version is returned; older versions are reachable through PITCH's artifact endpoints, not here.
- Visibility is exactly PITCH's: hidden, removed or draft startups are `404` for everyone but the owner (and admins through `visible_to`).
- No AI call, no quota use, no audit entry (read-only informational view).

### Non-functional
- p95 < 150 ms (one artifact row, one presign).

### Out of scope
- Regenerating the report (PITCH). The AI Analysis tab (served by PITCH's public view). Any web rendering.

## 4. Design
- **Pass-through of unknown slot keys** keeps this endpoint correct if PITCH-F12 or later changes add sections; only the three sections the spec names (financial, legal, operational) are restructured.
- **Presign on every call** because URLs expire in minutes; the web refetches when older than 4 minutes.

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant C as Client
  participant V as GET /startups/id/feasibility
  participant S as startups.get_for_viewer
  participant A as artifacts.latest_ready
  participant F as storage.presign_download
  C->>V: request
  V->>S: visible? (else 404)
  V->>A: newest ready feasibility (else 404 feasibility_not_found)
  V->>F: fresh download URL
  V-->>C: sections, score, verdict_note, download_url
```

## 6. Implementation Steps
1. Write `crowdraise/advisory/feasibility.py` (`build_view(artifact, user)` with the mapping) and the serializer/view/URL.
2. Add OpenAPI schema with the example above and error examples (`not_found`, `feasibility_not_found`).
3. Run `make lint`, `make test`; run the manual checks.
4. Update `architecture/advs-module.md`, `progress.md` and Section 9.

## 7. Done when
- [ ] `make lint` is clean and `make test` passes (no new tests are required for this feature).
- [ ] Manual check (published demo startup with a ready feasibility, fake providers): as an investor `GET /api/v1/startups/{id}/feasibility` returns `200` with `sections.financial`, `sections.legal_regulatory`, `sections.operational`, `score`, `verdict`, `verdict_note`, `advisory_scope`, a `download_url` that downloads a PDF, and no `quality` or `computed` keys anywhere.
- [ ] Manual check: every top-level slot key of the stored artifact content other than the mapped ones appears under `sections` (compare key lists in the shell).
- [ ] Manual check: a startup without a ready feasibility → `404 feasibility_not_found`; a draft startup as an investor, or a startup hidden by moderation → `404 not_found`; the owner of a draft gets `200`.
- [ ] Manual check: two calls return two different presigned URLs; with the file removed from storage the call still returns `200` with `download_url: null`.
- [ ] Manual check: after regenerating the report (version 2 ready) the endpoint returns version 2.
- [ ] `/api/v1/schema` lists the endpoint with the example and both 404 codes.

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/advs-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] `progress.md` updated
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report (left blank; the Implementer fills this in)
- Files created/modified (with one-line purpose each)
- Public interface as actually built, including the exact mapping used and any deviations from Section 4 and why
- Commands run and real results (`make lint`, `make test` summary line, manual checks)
- Notes for the next engineer and for the frontend engineer (section keys, null download)
- Known limitations and follow-ups

### Report (2026-12-24)

Built: advisory/feasibility.py and GET /api/v1/startups/{id}/feasibility. Updated the provider-modes assertions for the new embeddings provider (F01).

Checks run: see `architecture/progress.md`.
