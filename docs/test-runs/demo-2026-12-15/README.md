# Founder/investor demo audit — December 15, 2026

**Verdict: the project starts, but the running Docker deployment does not complete the founder/investor journey.**
Automated tests pass while several container integration paths fail. This report records the failures without
patching code, approving identity cases internally, changing contract states, or simulating a successful signing flow.

## Environment and scope

- Checked-out source: `main`, commit `c7daf8c3b6b2d63169e8a61e79b18e09f668ca24`.
- Exercised the running Docker web app at `http://localhost:5173`, Core at `8000`, realtime at `8002`, PoC runtime
  at `8030`, Mailpit and MinIO. All service health checks were green; beat was running.
- The running web image contains changes absent from this checkout. The current Compose definition has **no web
  service**, and `make setup`, `make doctor`, `make seed-app`, the web Dockerfile and prior team-setup guide are absent
  from the checkout. Existing images, dependencies and volumes therefore do not establish fresh-clone reproducibility.
- External providers are fake except Google and LinkedIn OAuth, which are configured as real but were not signed
  into during this audit. No live payments or external email delivery were attempted.
- Used a disposable new account, the provided demo seed accounts, a new audit startup, a new demo deal, existing
  published pitches/contracts, and synthetic PNGs plainly labelled as test images. Re-seeding reused the existing
  demo users without changing their passwords. The test identity case was left in human review.
- No application source was changed. Audit evidence is the only addition to the checkout.

## What actually works

| Functionality | Observed result | Practical limit |
|---|---|---|
| Service startup/readiness | Web, Core, realtime, PoC runtime and Mailpit answered; Core/PoC readiness passed | Health checks do not cover the broken user flows below. |
| Register, email verification, password login, role selection | Fresh browser account registered, received a Mailpit verification link, verified, signed in and selected Founder | Local email capture; real inbox delivery remains unverified. |
| Session handling | Seeded Founder/Investor API login and browser session refresh worked | Admin MFA enrollment and real social login were not exercised. |
| Onboarding profile | Basics, background and startup history saved and completed | New user remains gated until identity approval. |
| File upload | Three presigned PNG uploads to MinIO returned 204; upload completion and asynchronous scans succeeded | Malware scanner is fake. Browser upload CORS preflight allowed the app origin. |
| Identity submission | Synthetic case submitted and reached `needs_review`; status screen displays review pending | Correctly requires a person. No internal approval bypass performed; admin review UI remains missing. |
| Founder and Investor dashboards | Both APIs returned 200; Founder dashboard rendered | Live updates reconnect unsuccessfully; see realtime defect. |
| Discovery and preferences | Matching feed/preferences APIs passed; Investor discovery rendered four existing startups | Matching works over existing demo data. |
| Startup creation | Created a disposable draft startup successfully | Its pitch cannot advance in this Docker image. |
| Existing document downloads | Feasibility PDF, pitch deck, proposal and summary download URLs and files returned 200 | These are pre-existing artifacts. New generation was not demonstrated because the new pitch is blocked. |
| Published pitch access | Authenticated Investor can read the published pitch | Anonymous requests return 401 **by design**, per PITCH-F08; this is not counted as a defect. |
| Deal creation and HTTP chat | A seeded second investor created a new deal; sending a message and reading it as Founder worked | HTTP persistence works; realtime delivery does not. |
| Manual term negotiation | Both parties proposed/confirmed all nine required equity terms; summary creation returned 201 | Summary confirmation is blocked by the failed worker review. |
| PoC runtime API | A genuinely published PoC returned its spec, sandbox state and entity data; visitor reset returned 204 | The browser renderer is absent. A first probe against a draft correctly returned 404. |
| Existing contracts/funding | Contract detail/history, held payments, phases, fees, milestones, statements and payout reads returned 200 | Reads of previously completed/terminated demo contracts; not a new signing-to-payment run. |
| Funding screen | Investor funding page displayed the existing completed and terminated contracts | No new bank payment was made. |
| Notifications | API and existing UI notifications available; verification mail reached Mailpit through the worker | External email and Firebase push remain unverified/fake. |
| Workspace connections | Correctly scoped connection-list and progress APIs returned 200 | Live Jira/Notion authorization/sync and integrations UI were not demonstrated. |

## Actual failures and missing functionality

### 1. New pitch stops immediately: HTTP 500

`POST /api/v1/startups/{id}/pitch` failed on the first Problem answer. Reproduced through both the API and browser;
the browser displays “Something went wrong on our side. Try again.”

Core log:

```text
FileNotFoundError: /app/schemas/pitch/step.problem.v1.json
```

Root cause: [Core Dockerfile](../../../apps/core/Dockerfile) copies only `ai/tasks.v1.json` from the shared schemas
context (line 36). Runtime pitch code reads other files under `/app/schemas`.

Evidence: [pitch error screenshot](01-pitch-error.png).

### 2. Final deal review never completes, blocking a new contract

The newly created deal accepted the required terms and produced a summary. After polling for 35 seconds,
`review_status` remained `pending`. Both confirmation requests returned `409 review_pending`. The UI still displayed
“The final review is running” several minutes later.

Worker log identifies the same image-packaging issue:

```text
FileNotFoundError: /app/schemas/ai/deal_review_findings.v1.json
```

The exception leaves the summary pending. The audit stopped there rather than manually creating a contract or
changing its state. [Review schema read](../../../apps/core/crowdraise/deals/review.py), line 217.

Evidence: [summary and realtime screenshot](03-summary-and-realtime-blocked.png).

### 3. Live WebSocket delivery fails

The gateway accepted the socket, then closed it with **1013 / try again later**. Core's authorization request returned
400; its log says:

```text
Invalid HTTP_HOST header: 'core:8000'. You may need to add 'core' to ALLOWED_HOSTS.
```

The browser repeatedly shows “Reconnecting”. The Docker network hostname is missing from the configured Django
allowed hosts. See [Compose core environment](../../../infra/docker-compose.yml), line 11. HTTP chat itself works.

### 4. Published PoC browser page returns 503

The published spec and sandbox API work, but `GET /{poc_id}` returns **503**, with “PoC web app not built”.
`apps/poc-web` is absent from the checkout and no built renderer is supplied to the runtime.
See [frontend fallback](../../../apps/poc-runtime/app/main.py), line 673.

### 5. Milestones UI is a placeholder

Both Founder Milestones and Investor Milestone reviews route to the same screen saying:

> This area is not built yet. It arrives with its own module.

The backend milestone/statement reads work and their automated tests pass; submitting evidence, approving it and
managing payouts cannot currently be completed through this screen.

Other missing screens include admin identity/accreditation review and workspace integrations. Legal drafting,
approval, briefing and signing UI/API are absent with the unimplemented LEGAL module. No signing route was used
or treated as successful during this audit.

### 6. Fresh frontend dependency installation fails

Copied the checked-in `package.json` and lockfile into a new temporary directory and ran
`npm ci --dry-run --ignore-scripts --no-audit --no-fund`. It returned exit code 1 / `ERESOLVE`:
`@vitejs/plugin-react@4.7.0` excludes Vite 8, while the project declares Vite 8.3.4.

The existing installed dependencies can build and pass tests. This does **not** mean a partner can install them
from the checked-in manifests. The running web container also has no corresponding web service in current Compose.

## Where the demo journeys stopped

1. **Brand-new Founder:** browser registration → Mailpit verification → sign in → choose Founder → profile APIs →
   presigned uploads → scan → identity submission → **human review required**. Screenshot:
   [review gate](02-identity-review.png). No auto-approval or database change bypassed this gate.
2. **Active seeded Founder:** create startup → open pitch → first answer → **500 due to missing packaged schema**.
3. **Existing published pitch + seeded Investor:** discover/read pitch → create deal → HTTP message → two-party term
   confirmation → create summary → **worker schema failure; final confirmations blocked**.
4. **Existing published demo:** spec/data/sandbox/reset succeed → browser renderer → **503**.

Existing completed contracts were inspected separately. Their historical completed/funded states are not evidence
that the current deployment completed signing, bank funding, cooling-off and payouts in this run.

## Real-service readiness

| Service | Effective mode | What's left |
|---|---|---|
| Email | Fake + Mailpit | Resend credentials, verified sender/domain, real delivery tests. |
| AI | Fake | Anthropic credentials, valid account models/pricing and live task checks, after packaging is fixed. |
| Google / LinkedIn | Real configured | Complete actual OAuth login/callback verification. Not classified as failed without that test. |
| Payments / payouts | Fake | Real payment adapter is not implemented. Passing ledger/payment tests exercise the fake. |
| Identity / accreditation | Fake | Real verification adapters and usable approval/accreditation screens are missing. |
| E-signatures | Not registered | LEGAL module, approved-template workflow, provider integration and verified completion webhooks. |
| Jira / Notion | Fake | OAuth/UI setup and live read-only sync verification. |
| Push | Fake | Firebase credentials and working client/device delivery integration. |
| PoC runtime invalidation | Fake | Wire/test the actual local runtime client so publish/unpublish invalidates caches. Not exercised here. |
| ClamAV scanning | Fake selected | ClamAV container is healthy, but uploads in this run used the fake scanner. |

## Regression results from this run

| Command | Fresh result |
|---|---|
| `make test` — Core | 1,469 passed in 372.12 s |
| `make test` — AI | 85 passed, 18 deselected |
| `make test` — Realtime | 44 passed |
| `make test` — PoC runtime | 14 passed |
| `cd apps/web && npm run typecheck` | Passed using existing installed dependencies |
| `cd apps/web && npm run build` | Passed using existing installed dependencies |
| `cd apps/web && npm test` | 187 passed across 11 files |
| Clean-manifest install dry run | Failed, peer dependency conflict |

**1,799 automated tests passed; real-provider tests were not run.** Browser registration/login, Founder dashboard,
pitch error, pending identity, deal room, Investor discovery/funding and Milestones placeholder were inspected.
Founder dashboard had no horizontal page overflow at 1440×900, 1366×768, 768×1024 and 390×844. This is not a
full responsive or accessibility certification of every page. Expected anonymous refresh 401s and the actual
WebSocket/500 failures appeared in browser diagnostics.

During the backend suite, test-generated messages filled the shared Mailpit inbox. After the suite finished, a fresh
verification resend was received and used successfully. Isolate test mail from the demo inbox in future runs.

## Fix order for the founder/investor release

1. **P0: Package all required shared schemas/templates in Core and worker images.** Verify a new pitch and fresh
   summary review inside Docker, and record a failed review as failed rather than leaving it pending indefinitely.
2. **P0: Fix internal service addressing/allowed hosts.** Re-test authenticated WebSockets and live cross-party
   delivery; keep host validation scoped to actual service/public names.
3. **P0: Restore a reproducible checked-in build/start path.** Resolve the frontend peer conflict; include the web
   service, migration/template initialization and configuration instructions; test against an empty database and
   fresh volumes on Linux. Current running images cannot substitute for these source changes.
4. **P1: Implement and deploy the generic PoC browser renderer.** Check preview/live links, sandbox actions, images,
   reset and cache invalidation on the actual demo origin.
5. **P1: Implement LEGAL and signature completion.** Approved templates, numeric checks, per-party approvals,
   provider signing, signed-file retention, verified webhooks and transition to funding. No direct state shortcuts.
6. **P1: Complete milestone and admin approval/accreditation screens.** The backend must be reachable through the
   normal user/admin workflow, including MFA enrollment/provisioning as required.
7. **P2: Enable available real services one at a time.** Email and AI first, then OAuth verification; payment and
   identity providers require implementation as well as credentials. Verify the complete signed-contract → funding
   → milestone → release journey using provider test environments before any real money operations.

## Evidence and repeatability

- [API/status observations](api-results.json) — 135 entries, including repeated term checks and observations.
  Some entries are metadata rather than pass/fail assertions; do not interpret their count as feature coverage.
- [Effective provider modes](provider-modes.json).
- [Investor discovery screenshot](04-investor-discovery.png).
- [Milestones placeholder screenshot](05-milestones-placeholder.png).

The database retains the disposable test account, test uploads/case, draft audit startup and demo negotiation for
inspection. The demo identity case still needs review and the new summary is still pending. No real funds were
moved, no identity approval was bypassed, and no contract dates or states were changed to manufacture a successful run.
