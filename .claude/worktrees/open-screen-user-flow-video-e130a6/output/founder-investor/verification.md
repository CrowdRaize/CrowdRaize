# CrowdRaise founder–investor demo

The 50-second MP4 uses two isolated Chrome sessions against the local Django API, PostgreSQL and realtime gateway. Each deal gets unique synthetic actors and a unique SolarLedger startup. The alternate-offer cut comes from a second deal.

## Verification on December 17, 2026

| Check | Result |
| --- | --- |
| Headed Playwright suite | 3 passed. Registration through the identity-verification checkpoint, publication through contract revisions, and an alternate investor offer. |
| Frontend Vitest suite | 232 passed across 16 files. React reported some test warnings. |
| Django deals suite | 46 passed, including the existing full API workflow and four added offer checks. |
| Frontend build and lint | Passed. Vite reported a large-chunk warning. |

The founder created the startup through the UI and published a prepared pitch. The investor found its listing in the marketplace and sent $500 against a $50,000 ask offering 10%. The founder received $500 for 0.1%. A separate investor customized equity to 0.125%. The founder received that exact percentage and the published pitch still offered 10%.

Both parties sent deal-specific messages and read the counterparty's message after refresh. Both confirmed, opened the same contract, and saw the parties and agreed investment. The generated clauses included quarterly revenue reports from chat. The founder added a reporting clause in v2 and the investor removed it in v3. The founder verified the removal after reload. Logged-out requests for offers, messages and the draft were denied. The deal scenarios reported zero uncaught page exceptions or monitored API failures after login.

The service calculates from integer cents using Decimal, rounds equity half-up to four decimal places and clamps it between 0.0001% and 100%. The API strips trailing zeros. The browser previews with JavaScript numbers and toFixed(4). The three example checks produced 0.1%, 5% and 10%. Existing rules allow investments above the ask within supported monetary limits. Validation tests covered zero, negative and fractional cents at the service boundary, repeated acceptance, duplicate pending offers and premature finalization.

## Findings and scope

- In the local running stack, mutual confirmation created the contract workspace with agreed terms. The workspace initially displayed “No contract draft has been generated yet.” Clicking **Generate contract draft** produced v1. The existing Django regression using test storage produced v1 automatically. Automatic draft creation in the running stack remains unresolved. No production logic was changed.
- The registration scenario used a real sign-up and a short-lived verification token issued for that synthetic account in the local container. It saved profile basics, background and startup history, and reached identity verification. Government ID, camera liveness and reviewer approval were outside the recording. The funding scenarios began with seeded active users.
- After UI startup creation, a local fixture prepared pitch completion, financial terms and four document records. The demo covers publication. AI pitch interviewing, document generation and downloadable document contents were outside this test.
- Contract screenshots were captured at 1440×900, 1366×768, 768×1024 and 390×844. The navigation drawer overlapped content in the tablet and phone resize captures. This run did not verify every route at those sizes.
- Initial fixture inspection found a missing feasibility overview that caused the public pitch endpoint to return 500. Correcting the synthetic artifact shape fixed that setup failure.

## Reproduce locally

Use the project's local Compose stack with its development settings, database migrations, local web origin on port 5173, API on 8000 and realtime gateway on 8002. The fixture targets Docker Desktop's desktop-linux context and crowdraise-core-1 container. Test passwords are generated per run. No additional account credentials are required. The fixture leaves uniquely named test data in the local development database.

From apps/web, with the project's Node version and Chrome installed:

```sh
npm ci
npx playwright install ffmpeg
npm run typecheck
npm run lint
npm test
npm run build
npm run test:e2e:headed -- --output=test-results/checked
npm run test:e2e:report
```

From apps/core:

```sh
uv run --env-file ../../infra/.env env PROVIDER_LLM=fake AI_LLM_PROVIDER=anthropic AI_MODEL_DEGRADED_CHAT=claude-haiku-5-5 PROVIDER_OAUTH_GOOGLE=fake PROVIDER_OAUTH_LINKEDIN=fake pytest -q crowdraise/deals/tests
```

From the repository root, with Python, Pillow, NumPy, Arial on macOS and an H.264-capable ffmpeg:

```sh
python3 apps/web/e2e/render_demo.py apps/web/test-results/checked output/founder-investor --ffmpeg /path/to/ffmpeg
```

## Evidence

- [HTML report](../../apps/web/playwright-report/index.html)
- [Founder and investor browser recordings, chapter frames and viewport screenshots](../../apps/web/test-results/checked/deal-video-Publish-to-shared-contract/)
- [Modified offer](../../apps/web/test-results/checked/deal-video-Modified-investor-offer/)
- [Registration](../../apps/web/test-results/checked/signup-Founder-registration-role-and-onboarding-profile/)
- Failed deal runs retain trace-0.zip and trace-1.zip in their case directory. The successful run has no failure traces. Browser evidence stays local; the edited MP4 omits sign-in and verification tokens.

## Recording script for Supademo or Screen Studio

Use separate founder and investor profiles and synthetic data. Each chapter below occupies five seconds in the MP4.

| Time | Actor | Action and visible outcome |
| --- | --- | --- |
| 0:00 | New founder | After email verification, select Founder and continue to onboarding. |
| 0:05 | Active founder | Open Your startups, create SolarLedger, enter the tagline, Fintech and MVP, then start the pitch. |
| 0:10 | Founder | With the prepared pitch, open Documents and click Publish startup. Wait for “Your startup is live.” |
| 0:15 | Investor | Find SolarLedger under Discover startups. Frame the listing's $50,000 ask and 10% equity. |
| 0:20 | Investor | Open the pitch, click Send Offer, enter 500 and show 0.1% auto-calculated. Submit. |
| 0:25 | Alternate deal | Enable Customize equity, enter 0.125 and submit. Switch to its founder and show the pending offer. |
| 0:30 | Original founder | Return to the original $500 / 0.1% deal. Show Accept offer, Counter offer and Reject offer. Accept. |
| 0:35 | Both | Ask for quarterly reports as the investor, reply as the founder, then refresh the conversation. |
| 0:40 | Both | Click Confirm & Finalize Deal from both profiles. Open Contract Draft and click Generate contract draft if offered. |
| 0:45 | Both | Show draft v1, the parties, investment and equity. For an extended take, edit clauses, save a revision and refresh the other profile. |
