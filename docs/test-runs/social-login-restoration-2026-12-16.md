# Social login restoration — December 16, 2026

Restored the Google and LinkedIn frontend flow selectively from checkpoint
`b35d8c7`, preserving current application routes and backend code. Restored the
reference screen's 5/12 navy brand panel, 7/12 pale form panel, centered 500px
card, provider marks, stacked outline buttons, and email divider.

## Verification

- `npm run typecheck`: passed.
- `npm run build`: passed; existing large-bundle advisory remains.
- Full frontend suite: 221 tests passed, including 19 social-auth tests and
  real-provider redirect coverage for both Google and LinkedIn.
- Backend `crowdraise/auth/tests/test_social.py`: 23 passed with fake provider
  settings; covers backend social authentication and adapter behavior.
- Independent code review: no blocking findings.
- Fresh production build served at `http://localhost:5173`, asset
  `/assets/index-B_o2Y3dp.js`, inspected in headless Chrome because the app-browser
  control connection timed out.
- Login inspected at 1440×900, 1366×768, 768×1024 and 390×844. No horizontal
  overflow; both provider buttons visible and vertically stacked. Desktop panel
  proportions match the reference. Screenshots visually inspected at desktop
  and mobile sizes.
- Keyboard focus outline: `2px solid rgb(40, 120, 208)` on the social controls.
- Registration exposes both providers; admin login exposes neither.
- Invalid callback state produces the expected expired/invalid-link message.
- Clicking Google reached its real `accounts.google.com` sign-in page, which
  identifies CrowdRaise. Clicking LinkedIn reached its real `www.linkedin.com`
  login page. No provider credentials entered and no consent submitted.
- No uncaught browser exceptions. Signed-out session bootstrap receives the
  existing expected HTTP 401 from `/api/v1/auth/token/refresh`.

## Limits

A complete real-account OAuth callback and resulting session were not exercised:
that requires signing in to Google or LinkedIn. Automated tests exercise callback
validation, PKCE/state/nonce generation, successful test-provider sign-in,
first-time account confirmation, return routing, cancellation, and errors.
No API keys, OAuth secrets, or local environment files are committed.
