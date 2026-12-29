# CrowdRaise web app

React 19 + Vite + TypeScript + Tailwind, built from the Stitch designs in `stitch_crowdraise_design_system_auth/`. It talks to the Core API at `/api/v1`. Implemented so far: **AUTH** (sign in, sign up, verify email, forgot and reset password, role selection, admin sign-in and MFA gate) **PLAT** (app shell, notification bell, notifications, preferences, error pages) **PITCH** (startups, AI pitch builder, documents, publish, pitch page) and **ONBD** (profile wizard, CV import, identity verification).

## Run it

```sh
cd apps/web
cp .env.example .env          # VITE_API_BASE_URL, default http://localhost:8000
npm run dev                   # http://127.0.0.1:5173  (Vite picks the next free port if 5173 is taken)
npm run typecheck
npm run lint
npm test                      # no backend needed (fetch is mocked)
npm run build
```

### Backend settings for local testing (config only, no code changes)

Set these in `infra/.env` and restart the Core API:

| Setting | Value | Why |
|---|---|---|
| `CORS_ALLOWED_ORIGINS` | the web origin, for example `http://localhost:5173` | the browser calls the API cross-origin with credentials |
| `AUTH_COOKIE_SECURE` | `false` | the `cr_refresh` cookie is `Secure` by default and is dropped over plain http |
| `FRONTEND_BASE_URL` | `http://localhost:5173` | emailed links (`/verify-email?token=`, `/reset-password?token=`) are built from it; the default is port 3000 |
| `EMAIL_FAKE_SMTP` | `true` | also relays emails to Mailpit, UI at http://localhost:8025, so you can open the links |
| `SUPPORT_EMAIL` | any address | shown in the "restricted account" banner (optional) |

Use `localhost` for both the app and the API (not `127.0.0.1` for one and `localhost` for the other): the refresh cookie is `SameSite=Strict`.

### Google and LinkedIn sign-in

The login and registration screens offer the providers listed by `GET /config`.
For real providers, set `VITE_GOOGLE_CLIENT_ID` and `VITE_LINKEDIN_CLIENT_ID` in
`apps/web/.env` before building. These public IDs must match the Core API's
`GOOGLE_CLIENT_ID` and `LINKEDIN_CLIENT_ID`. Keep client secrets in the backend
environment only. Rebuild the frontend after changing its environment.

Register the exact callback URLs with each provider and in the backend's
`AUTH_OAUTH_REDIRECT_URIS` allow-list:

- `http://localhost:5173/auth/callback/google`
- `http://localhost:5173/auth/callback/linkedin`

Use the deployed web origin for deployed builds. Google uses the `openid email
profile` scopes; LinkedIn uses `openid profile email` and requires its OpenID
Connect sign-in product. The callback exchanges the authorization code through
Core using PKCE and a nonce. New users confirm their name and terms before
choosing a role; existing users continue to their workspace or onboarding step.

For local testing without provider accounts, set `PROVIDER_OAUTH_GOOGLE=fake`
and `PROVIDER_OAUTH_LINKEDIN=fake` in `infra/.env` and restart Core. These modes
offer the in-app test provider screens without frontend client IDs. Admin login
continues to use password and MFA.

### Test accounts

- **Your own:** register at `/register`, open the link in Mailpit.
- **Demo data:** `make seed` creates `founder1@demo.crowdraise.app`, `investor1@demo.crowdraise.app`, `engineer1@demo.crowdraise.app` and `pending@demo.crowdraise.app` (investor, still onboarding). The password is the `SEED_PASSWORD` you set (the `test` profile uses `Test-Password-123!`).
- **Admin:** `cd apps/core && python manage.py createadmin --email admin@example.com --full-name "Test Admin" --password-stdin`. An admin with 2FA enrolled gets the code step; enrollment has no screen yet (see Known gaps).

## Routes to test

Signed-out routes redirect signed-in users to where their `next_step` points. Everything under "Signed in" sends signed-out users to `/login?next=...`.

### AUTH

| Route | What to do | Expect |
|---|---|---|
| `/login` | Wrong password | "Email or password is incorrect." |
| | Unverified account | Warning with a "Resend verification email" link |
| | Suspended account | "Restricted account" banner, with the support email if `SUPPORT_EMAIL` is set |
| | Repeated wrong passwords | "Account locked" message with the wait time (423) |
| | Valid sign-in | Lands on `/app` (or `/choose-role` if the role is not chosen yet) |
| | Reload the page after signing in | Still signed in (session restored from the cookie) |
| `/register` | Submit empty / mismatched passwords / short password / terms unticked | Inline errors, nothing sent |
| | A common password such as `password1234` | Server reason shown under Password |
| | Valid details | Goes to `/verify-email?email=...&sent=1`; an email arrives in Mailpit |
| `/verify-email` | Open without a token | "Check your inbox", resend button with a 60 s cooldown |
| `/verify-email?token=<from email>` | Open the emailed link | "Email verified" with a sign-in button |
| | Open the same link again | "This link did not work" with a resend form |
| `/choose-role` | Sign in as a freshly verified account | Founder / Investor / Engineer cards; no Admin |
| | Continue | Role is saved, then you are sent to the next step (`/app` until onboarding screens exist) |
| `/forgot-password` | Enter any email | Neutral "if an account exists" message, same for unknown emails |
| `/reset-password?token=<from email>` | Set a new 12+ character password | "Password changed", old password stops working |
| | Reuse the link / open without a token | "This reset link did not work" |
| `/admin/login` | Sign in as an admin with 2FA | Goes to `/admin/mfa` |
| `/admin/mfa` | Open directly | Redirects to `/admin/login` (no pending challenge) |
| | Enter the authenticator code (or a recovery code) | Lands on `/app` |
| | Wrong code | Error with attempts left; after 5 minutes the challenge expires and you start over |

### PLAT (signed in)

| Route | What to do | Expect |
|---|---|---|
| `/app` | Open as founder / investor / engineer / admin | Shell with that role's navigation, bell, account menu |
| | Footer | The exact `texts.ai_info_disclaimer` from `GET /config` |
| | When the month's AI budget level is `degrade_1`, `degrade_2` or `essential_only` (shown in `GET /config` `features.ai_budget_level`) | Amber "AI features are limited / paused ... until <date>" banner |
| | Browser dev tools: go offline | "You're offline" banner; it clears when back online |
| Bell (top bar) | Click it | Popover with the 10 latest notifications, "Mark all as read", "View all notifications" |
| | Open a notification | Marked read, then follows its `path` |
| | More than 99 unread | Badge shows `99+` |
| `/notifications` | Switch All / Unread, click Load more | Filters with `?unread=true`; paging uses the cursor |
| | Mark all as read | Unread highlights and the badge clear |
| `/notifications/preferences` | Toggle a channel, save | "Preferences saved"; only changed rows are sent |
| | Look at required items (for example Form D reminder) | Locked on, cannot be changed |
| Account menu | Sign out | Cookie cleared, back on `/login` |
| `/deals`, `/contracts`, `/milestones`, `/startups` | Open from the nav | "Not built yet" page for the right roles |
| `/discover`, `/funding` | Open as a founder | 403 page (investor only) |
| `/admin/alerts` | Open as a founder | 403 page (admin only) |
| `/forbidden` | Open directly | 403 page |
| `/anything-else` | Open any unknown path | 404 page |
| `/__crash` | Dev only | 500 page (error boundary) |
| Stop the backend, then load `/app` | | "We couldn't load CrowdRaise settings" with Try again |

### PITCH (founder unless noted)

The AI steps need the backend AI provider configured (`PROVIDER_AI`); without it the builder shows "The AI assistant is unavailable". Document generation also needs the worker running (`make worker`).

| Route | What to do | Expect |
|---|---|---|
| `/startups` | Open as a founder with no startups | "No startups yet" and a create button |
| | Open as investor / engineer | 403 page |
| `/startups/new` | Submit empty | Inline errors, nothing sent |
| | Fill name, industry, stage | Startup created, lands on `/startups/<id>/pitch` |
| `/startups/<id>` | Open | Redirects to pitch, documents or preview depending on the startup's `next_action` |
| `/startups/<id>/pitch` | Answer step 1 | AI reply appears; follow-up questions until the step is sufficient, then the next step unlocks |
| | Stop the AI provider and send | "The AI assistant is unavailable"; your text stays in the box |
| | After 2 follow-ups on one step | "Skip this step" appears (not before) |
| | Click a completed step, "Edit answer" | Text steps re-extract; Funding ask and Equity are numeric forms (USD, %), sent as integer cents |
| | Finish all 9 steps | "Pitch complete" with a link to documents |
| `/startups/<id>/documents` | Open with an unfinished pitch | "Finish your pitch first", generate disabled |
| | "Generate all documents" | Four cards go Queued, Generating, Ready; the page refreshes itself every 3 s |
| | Download | New tab with a short-lived signed link |
| | Edit the pitch afterwards | Cards show "Out of date" until regenerated |
| | Publish without issuer details | Lists what is missing (for example the issuer details) |
| | Publish when complete | Status Published, "Published profile is live" bar with a copy link |
| `/startups/<id>/details` | Edit basics | Saved; a second tab saving first gives "changed somewhere else" |
| | Issuer: entity, state, EIN | Saved; EIN is shown masked and never prefilled |
| | Draft startup | "Delete this draft" with a confirm step |
| `/startups/<id>/view` | Open | Pitch page with a "Preview" banner; tabs: Overview, Pitch deck, Round terms, Documents |
| `/pitch/<id>` | Open a published startup as an investor | Same page without the banner; an unpublished one gives "Not found" |

### MENT (founder; `/admin/kb` for an admin with the `monitoring` permission)

Answers need the AI service. The knowledge base also needs the worker, and `make seed-kb` loads its starter documents.

| Route | What to do | Expect |
|---|---|---|
| `/mentor` | Open with several startups / one startup / none | A list to choose from / that startup's mentor / a link to create a startup |
| `/mentor/<id>` | Ask a question (Enter sends, Shift+Enter adds a line) | The answer appears with the AI label, one to five steps with a checkbox each, and its sources |
| | Tick a step, then untick it | The item moves between Open and Done in the side panel |
| | Dismiss an item in the panel, then reopen it | It moves to Dismissed (its step cannot be ticked meanwhile) and back |
| | Ask the same question again | Its steps say "Already on your list"; no duplicate items |
| | Reload, or sign in on another device | The same conversation and items |
| | Stop the AI service and ask | "The AI assistant is unavailable"; your question stays in the box |
| | Someone else's startup id | "Not found"; an investor gets the 403 page |
| `/admin/kb` | Add a PDF, .docx, .md or .txt file | Uploaded, scanned, then "Indexing" and "In use" (the list refreshes itself) |
| | Remove a document | Asks for a reason, which is kept in the audit log |

### ONBD (new accounts)

Sign up, verify the email, choose a role, and you land here. The screen shown always follows the backend's `next_step` from `/auth/me`. Identity images need file storage (S3 or MinIO, with CORS allowing the web origin: `make s3-cors`) and the virus scanner running; CV reading needs the AI provider and the worker.

| Route | What to do | Expect |
|---|---|---|
| `/onboarding` | Open while signed in and not yet active | Redirects to the screen for your current step |
| | Open as an active user | Redirects to `/app` |
| `/onboarding/basics` | Submit empty | Inline errors, nothing sent |
| | Choose United States | State list appears |
| | Choose another country | Amber "US residents only for now" note; you can still continue |
| | Date of birth under 18 | "You must be at least 18" under the field |
| | Valid details | Saved, then the Background step opens |
| `/onboarding/background` | Founder / engineer | Headline, about, skills (comma separated), links; founders also get education |
| | Investor | About you and investor type only |
| | Founder or investor: upload a CV (PDF or DOCX) | Scan, then AI suggestions with current vs suggested values; tick what to keep, "Use selected" fills the form. Engineers see no CV box |
| `/onboarding/history` (founder) | Nothing chosen, submit | Asks you to choose |
| | "No, this is my first" | Saves an empty list (the backend treats this differently from unanswered) |
| | "Yes" and add startups | Name, role, years, outcome |
| `/onboarding/preferences` (investor) | Pick industries, stages, cheque sizes in USD, risk | Sent as integer cents; a maximum below the minimum is rejected |
| `/onboarding/identity` | Choose ID type, add front, back and selfie (JPG or PNG, 8 MB) | Each file uploads straight to storage, then shows "Uploading and scanning" and "Ready" |
| | Add a PDF or oversized file | Refused before upload |
| | A file the scanner blocks | Error on that file only |
| | Submit | Moves to the status page |
| `/onboarding/status` | Right after submitting | "We are reviewing your documents"; refreshes itself |
| | Reviewer asks for more | Shows their message and a link that asks only for the requested files |
| | Reviewer rejects | Shows the reason and "Submit new documents" |
| | Approved | "You are verified", then your dashboard |

The last required profile step moves your account to "pending verification" on its own. Use the admin verification endpoints (or the backend) to approve a case while testing.

## Known gaps

- Admin MFA enrollment, recovery-code display, admin invite acceptance (`/admin/accept-invite`) and social sign-in have no Stitch screens yet.
- Notifications refresh by polling (every minute and on focus). The realtime gateway is not wired.
- The AI onboarding interview, investor accreditation, the optional portfolio history and the admin verification queue have no screens yet.
- Dashboards, investor discovery, deals, contracts and milestones are not built; their nav items show a placeholder. Investors reach a pitch only through `/pitch/<id>` until Discover exists.
- Pitch replies arrive as one response (no token streaming). Data-room file uploads, Form D recording and the context-version history have no screens yet.
- Not tested against a live backend or real AI output; step answers are rendered generically from their structured JSON.
- `package-lock.json` predates the new dependencies; run `npm install` to refresh it.
- Terms of Service and Privacy Policy links are placeholders.

## Design previews (development only)

Isolated development previews; mock data only. No backend, authentication, APIs, remote fonts, or external assets are used. The five screen files never import one another. `shared.tsx` contains only presentation primitives and chrome; `fixtures.ts` owns mock content.

## Source references and assumptions

The requested `docs/prompts/platform`, `docs/frontend-spec/modules/01-plat.md`, `00-foundation/02-design-system.md`, and F-03 navigation specification are absent from this checkout. There was also no existing frontend or shared component library. These previews follow the screen requirements supplied in chat and the actual platform documentation in `docs/01-plat`, especially the frontend contract delta. Typography/color/spacing tokens and role navigation are provisional, not a claim of compliance with missing source files. Tokens are centralized at the beginning of `styles.css`; navigation lives in `fixtures.ts`.

## Run

Use the declared React/React DOM and development tooling from `package.json`. No additional UI, icon, routing, or state libraries are used. If dependencies are not already available locally, install the declared dependencies using your package manager, then run:

```sh
npm run dev
npm run lint
npm run typecheck
```

During this session, an ignored local `node_modules` symlink reuses dependencies already installed on this machine. It is not committed and is not needed on another machine after normal dependency setup. No other project's files were modified.

The development server opens at `http://127.0.0.1:5173/preview/plat`.

## Routes

- `/preview/plat` — development gallery, links and role/state/viewport controls
- `/preview/plat/app-shell`
- `/preview/plat/notification-bell`
- `/preview/plat/notifications`
- `/preview/plat/notification-preferences`
- `/preview/plat/error-pages`

Every screen supports `role=founder|investor|engineer`, `state=default|loading|empty|error|offline`, `unreadCount=120`, and `aiBudgetPaused=true` query parameters as well as optional component props. The gallery width control uses a real iframe viewport (360/768/1280), so media queries respond to the selected width. Standalone routes are unaffected by the gallery.

Notifications also accepts `tab=unread`. Error pages accepts `variant=404|403|500|unavailable|offline`. Settings has preview-only Profile/Security tabs. Navigation outside these five screens is explicitly represented as a mock interaction. Retry and reload are simulated without network calls. Preference changes live in component state and reset on navigation/reload.

Production builds render no gallery or screen previews (`import.meta.env.DEV` gate). Error examples and unread counts are deterministic. All timestamps are ISO strings, relative to the fixed fixture time.

## Verification in this session

- ESLint and TypeScript checks passed; Vite production build passed.
- Browser checks covered all five screens at 360, 768 and 1280 pixels with no horizontal page overflow.
- Exercised six loading skeletons; All/Unread empty states; mark-all-read; 99+ badge cap; popover close; mandatory locked switches; editable switches and mock save; mobile drawer Escape/focus return; 64px desktop sidebar; three roles; five error variants; gallery controls and iframe state.
- Visually inspected desktop notifications, mobile preferences, mobile shell, gallery, bell popover and error screen screenshots. No automated accessibility certification is implied.
