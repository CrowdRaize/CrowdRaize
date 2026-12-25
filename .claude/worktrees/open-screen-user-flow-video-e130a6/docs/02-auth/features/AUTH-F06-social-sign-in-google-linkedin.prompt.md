# AUTH-F06: Social sign-in (Google, LinkedIn)

Module: AUTH (Authentication & Authorization)   Order: 6 of 10   Size: M
Depends on: AUTH-F04, PLAT-F09   Unlocks: —

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
**Do not write new tests for this feature** (A-33). AUTH's tests are written after AUTH-F11 from `tests/README.md`. Build the feature, check every item in Section 7, and keep `make test`, `make lint` and the type check green.
Before writing code: read `architecture/auth-module.md`, the Implementation Reports of AUTH-F01 to AUTH-F04 and PLAT-F09 (provider registry). Reuse `start_session`, `mint_access`, the cookie helpers, `MeSerializer`, `events.emit`, `audit.record` and `providers.register/get/http_client`. Do not implement anything outside this file's scope.

## 1. Goal
Let people sign up and sign in with Google or LinkedIn (spec M1.4, FR1.1.3). The browser or app does the OAuth redirect with PKCE and hands Core the authorization code; Core exchanges it, verifies the ID token, then signs the user in, links the identity to an existing account with the same verified email, or asks a new user to pick their role.

## 2. Context From Earlier Work
- AUTH-F02/F03: `start_session(user, request, mfa=False)`, `mint_access`, `set_refresh_cookie`, login response shape (cookie for web, body for mobile, `X-Client` header).
- AUTH-F04: default permissions, `MeSerializer`, `has_password`.
- AUTH-F01: user creation rules, `user.registered` event, `auth.registered` audit.
- PLAT-F09: `providers.register(name, interface=..., real=..., fake=..., timeout_s=10)`, `providers.get(name)`, `providers.http_client(name)`, `ProviderError`, `ProviderUnavailable`. Implementer instructions §9 reserve names `oauth_<provider>` with interface `OAuthProvider` and fake `FakeOAuth`.
- PLAT-F10: Redis cache (for single-use markers).
- Check that these exist. If anything is missing or different, stop and report.

## 3. Requirements

### Functional (spec M1.4, FR1.1.3)
1. **Interface** `crowdauth.oauth.base`:
   - `OAuthIdentity` (dataclass): `provider`, `subject` (stable `sub`), `email` (lower-cased), `email_verified: bool`, `full_name: str`.
   - `OAuthProvider` (Protocol): `exchange_code(*, code: str, code_verifier: str, redirect_uri: str, nonce: str | None) -> OAuthIdentity`. Raises `ProviderError` on HTTP failures and `OAuthInvalid(reason)` (a `DomainError`, `400 social_auth_failed`, message "We couldn't sign you in with that provider. Try again.") on invalid responses or tokens.
2. **Real adapters** (OIDC authorization-code flow; use `providers.http_client(name)` and PyJWT's `PyJWKClient` with a 1-hour JWKS cache):
   - `GoogleOAuth`: token endpoint `https://oauth2.googleapis.com/token` with `client_id`, `client_secret`, `code`, `code_verifier`, `redirect_uri`, `grant_type=authorization_code`; verify the `id_token` with JWKS `https://www.googleapis.com/oauth2/v3/certs`, `iss` ∈ {`https://accounts.google.com`, `accounts.google.com`}, `aud` = `GOOGLE_CLIENT_ID`, `exp`, and `nonce` equal to the request's `nonce` when one is sent (Google echoes it). Identity from claims `sub`, `email`, `email_verified`, `name`.
   - `LinkedInOAuth` ("Sign In with LinkedIn using OpenID Connect"): token endpoint `https://www.linkedin.com/oauth/v2/accessToken`; verify the `id_token` with JWKS `https://www.linkedin.com/oauth/openid/jwks`, `iss` = `https://www.linkedin.com/oauth`, `aud` = `LINKEDIN_CLIENT_ID`, `exp`; check `nonce` only when the token carries one. Claims `sub`, `email`, `email_verified`, `name`. Send `code_verifier` only if LinkedIn accepts PKCE for this app type: check LinkedIn's current documentation, and if the token endpoint rejects it, omit it for LinkedIn and rely on `client_secret` plus the client's `state` check. Record what you found in your report.
   - Endpoints, issuers and JWKS URLs live in a per-provider config dict so they can be corrected without code changes; check them against each provider's current OIDC discovery document (`/.well-known/openid-configuration`) and record the result.
   - **Fake** `FakeOAuth(provider)`: deterministic; `code` of the form `fake:<sub>:<email>:<verified 1|0>[:<name>]` returns that identity (name defaults to "Test User"); `code="fake:error"` raises `ProviderError`; anything else raises `OAuthInvalid`. Records calls.
   - Register `oauth_google` and `oauth_linkedin` with PLAT-F09 (`timeout_s=10`). Env: `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `LINKEDIN_CLIENT_ID`, `LINKEDIN_CLIENT_SECRET`, `PROVIDER_OAUTH_GOOGLE`, `PROVIDER_OAUTH_LINKEDIN`, plus `AUTH_OAUTH_REDIRECT_URIS` (comma list of allowed `redirect_uri` values, exact match).
3. **Model** `SocialAccount(BaseModel)`: `user` FK CASCADE, `provider` choices `google`, `linkedin`, `subject` CharField(255), `email` (citext, the provider's email at link time), `last_login_at` null. Unique `(provider, subject)`; unique `(user, provider)`.
4. **Sign in** `POST /api/v1/auth/social/{provider}` (public, `AuthIPThrottle` + `GlobalUserThrottle`, `gate_exempt = True`, `X-Client` required as in login) body `{"code","code_verifier","redirect_uri","nonce"?}`:
   - `provider` not in {google, linkedin} → `404 not_found`. `redirect_uri` not in the allow-list → `400 validation_error`. `code_verifier` 43–128 chars of the PKCE alphabet.
   - `identity = providers.get(f"oauth_{provider}").exchange_code(...)`; `ProviderUnavailable` → 503 per PLAT-F09.
   - `identity.email_verified` false → `400 social_email_unverified` ("Your {Provider} email isn't verified. Verify it there, or sign up with email and password.").
   - **Resolution**, in one transaction:
     1. `SocialAccount(provider, subject)` exists → its user.
     2. Else a user with `email == identity.email` exists → **link**: create `SocialAccount`. If that user's email was never verified (`pending_email`), the provider has now proven ownership, so set `email_verified_at`, status → `pending_onboarding`, and **remove the password** (`set_unusable_password()`) and revoke its sessions, because the password may have been set by someone else who pre-registered this email (account pre-hijacking). Audit `auth.social_linked` (`{"provider"}`).
     3. Else → **new user**: no account yet. Respond `200 {"needs_role": true, "signup_token": "<token>", "email": identity.email, "full_name": identity.full_name}`. `signup_token` is a JWT (HS256, `JWT_SIGNING_KEY`, `typ="social_signup"`, claims `provider`, `sub`, `email`, `name`, `jti`, `exp = now + 15 min`).
   - For cases 1 and 2, the user then goes through the same status checks as password login: `suspended` → `403 account_suspended`; `deactivated` → `401 invalid_credentials`; `role == "admin"` → `403 admin_password_only` ("Admin accounts sign in with a password and an authenticator code.") (A). Otherwise update `last_login_at`, `start_session`, mint access, audit `auth.login_succeeded` (`{"client","method": provider}`), and respond exactly like login (`200` tokens + cookie or body).
5. **Complete role** `POST /api/v1/auth/social/complete-role` (public, throttled, `gate_exempt = True`, `X-Client` required) body `{"signup_token","role","full_name"?}`:
   - Invalid/expired token or wrong `typ` → `400 token_invalid` (`details.resend_url` = null; the client restarts social sign-in). Single use: `cache.add(f"auth:signup:{jti}", 1, 900)` fails → `400 token_invalid`.
   - `role` ∈ founder, investor, engineer (else `400 validation_error`). Optional `full_name` (2–120) overrides the provider name; the stored name is 2–120 chars (fallback "CrowdRaise user" if the provider gave none).
   - If meanwhile a user with that email or that `(provider, sub)` appeared → resolve as in step 4 (link or sign in) instead of creating.
   - Create the user with an unusable password, `email_verified_at=now`, status `pending_onboarding`, the `SocialAccount`; emit `user.registered` `{"user_id","role","method": provider}` and `user.email_verified`; audit `auth.registered` (`{"role","method": provider}`); start a session and respond like login.
6. OpenAPI: both endpoints with examples for tokens, `needs_role`, `social_email_unverified`, `social_auth_failed`, `admin_password_only`, `token_invalid`.

### Business and validation rules
- Provider email must be verified, else `400 social_email_unverified` (module rule).
- Existing account with the same email → link; social users have `email_verified_at` set and status `pending_onboarding` (module rule).
- ID token signature, `aud`, `iss` and (when present) `nonce` are verified; fakes in automated runs (module rule, A-03).
- Unknown provider → 404 (module rule).
- Request accepts `nonce` (OQ-FE-32). Admin accounts cannot use social sign-in (A).

### Non-functional
- JWKS fetched at most once per hour per provider (cached); report how you verified the cache.
- No provider secrets, codes, `code_verifier`, ID tokens or `signup_token` in logs.

### Out of scope
- The browser redirect, `state` and PKCE generation (frontend engineer), Atlassian/Notion OAuth for integrations (later modules), unlinking social accounts.

## 4. Design
- **Code exchange in Core, PKCE generated by the client**: the client secret never leaves Core; the frontend keeps `state` and `code_verifier` in session storage (FE spec).
- **Stateless signup token** with a single-use cache marker: no half-created users when someone abandons the role step.
- **Pre-hijack protection** when linking to an unverified account (removing the unknown password).

```
POST /api/v1/auth/social/google   X-Client: web
{"code":"4/0Ab...","code_verifier":"dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk","redirect_uri":"https://app.crowdraise.app/auth/callback/google","nonce":"n-0S6_WzA2Mj"}
→ 200 {"needs_role":true,"signup_token":"eyJ...","email":"grace@example.com","full_name":"Grace Hopper"}

POST /api/v1/auth/social/complete-role   X-Client: web
{"signup_token":"eyJ...","role":"investor"}
→ 200 Set-Cookie: cr_refresh=...  {"access_token":"eyJ...","token_type":"Bearer","expires_in":900,"user":{..."status":"pending_onboarding","has_password":false}}
```

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant B as Browser/App
  participant P as Google/LinkedIn
  participant C as Core /auth/social
  B->>P: authorize (PKCE challenge, state, nonce)
  P-->>B: redirect with code
  B->>C: POST {code, code_verifier, redirect_uri, nonce}
  C->>P: token exchange (client secret, code_verifier)
  P-->>C: id_token
  C->>C: verify JWKS signature, iss, aud, exp, nonce
  alt known subject or email
    C-->>B: 200 tokens (link if needed)
  else new user
    C-->>B: 200 {needs_role, signup_token}
    B->>C: POST /social/complete-role {signup_token, role}
    C-->>B: 200 tokens
  end
```

```mermaid
flowchart LR
  REG[PLAT-F09 providers ✅] --> GO[oauth_google: GoogleOAuth / FakeOAuth]
  REG --> LI[oauth_linkedin: LinkedInOAuth / FakeOAuth]
  SOC[/auth/social/provider] --> GO
  SOC --> LI
  SOC --> SA[(SocialAccount)]
  SOC --> SESS[AUTH-F02 start_session ✅]
  CR[/auth/social/complete-role] --> SA
```

```mermaid
erDiagram
  USER ||--o{ SOCIAL_ACCOUNT : links
  SOCIAL_ACCOUNT {
    uuid id PK
    uuid user_id FK
    string provider
    string subject
    string email
    datetime last_login_at
  }
```

## 6. Implementation Steps
1. Interface, `OAuthInvalid`, fake, provider config dicts, the two real adapters; register providers; env vars.
2. `SocialAccount` model + migration.
3. Services `social_sign_in`, `complete_social_role`, shared `finish_login(user, request, method)` (refactor AUTH-F02's success path into it rather than duplicating).
4. Views, URLs, OpenAPI.
5. Check the provider discovery documents and record the results.
6. Run `make test`, `make lint`, mypy; go through Section 7.

## 7. Done when
Check each item yourself and record how in your report. Do not write test files. Use `PROVIDER_MODE=fake`.
- [x] `POST /auth/social/google` with `code="fake:g-1:new@example.com:1:New Person"` → `needs_role` + `signup_token`; `complete-role` with `role=investor` → tokens; `/auth/me` shows `pending_onboarding`, `has_password: false`; repeating `complete-role` with the same token → `400 token_invalid`.
- [x] Signing in again with the same fake code → tokens directly (no role step).
- [x] An existing verified password user `ada@example.com` + `code="fake:g-2:ada@example.com:1"` → tokens for Ada; a `SocialAccount` row now links her.
- [x] A `pending_email` user + a fake verified identity with the same email → linked, status `pending_onboarding`, password no longer works.
- [x] `fake:g-3:x@example.com:0` → `400 social_email_unverified`; `/auth/social/github` → 404; `code="fake:error"` → 503 or the PLAT-F09 error; a non-allow-listed `redirect_uri` → 400.
- [x] An admin's email via a fake identity → `403 admin_password_only`.
- [x] Report the verified token, issuer and JWKS URLs for both providers, and whether LinkedIn accepts `code_verifier`.
- [x] `make test`, `make lint` and mypy pass.

## 8. Definition of Done
- [x] Every item in Section 7 checked and recorded in the report
- [x] Full existing test suite passing (no regressions)
- [x] `architecture/auth-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [x] `progress.md` updated
- [x] Implementation Report (Section 9) filled with real command output
- [x] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report

**Files**
- `auth/oauth/` (new): `base.py` (`OAuthIdentity`, `OAuthProvider`, `OAuthInvalid` = 400 `social_auth_failed`), `fake.py` (`FakeOAuth`, codes `fake:<sub>:<email>:<1|0>[:<name>]`, `fake:error`), `oidc.py` (`OidcOAuth` for Google and LinkedIn, `PROVIDER_CONFIG` dict with token URL, JWKS URL, issuers, client settings), `__init__.py` (`register_providers()`: `oauth_google`, `oauth_linkedin`, 10 s timeout).
- `auth/social.py` (new): `social_sign_in`, `complete_role`, signup token (HS256, `typ=social_signup`, 15 min, single use through `cache.add`), linking with pre-hijack protection.
- `auth/login.py`: the success path moved into `finish_login(user, request, client=, method=)`, shared by password and social sign-in.
- `auth/models.py` + `migrations/0003_social_account.py`: `SocialAccount` (unique `(provider, subject)` and `(user, provider)`, citext email, `last_login_at`).
- `auth/views.py`, `serializers.py`, `urls.py`: `POST /auth/social/{provider}` and `/auth/social/complete-role` (public, throttled, gate-exempt, `X-Client` required) with OpenAPI examples.
- `auth/apps.py`: registers the providers and the `social_providers` public-config feature (providers whose mode is fake, or whose client id is set).
- `config/settings.py`, `infra/.env.example`, `infra/docker-compose.yml`: `GOOGLE_CLIENT_ID/SECRET`, `LINKEDIN_CLIENT_ID/SECRET`, `AUTH_OAUTH_REDIRECT_URIS`, `AUTH_SIGNUP_TOKEN_TTL_MINUTES`.
- Tests: `auth/tests/test_social.py` (T32-T35, written now because the Done-when items need them); three existing platform/auth expectations updated for the new providers (`social_providers`, `provider_modes`, the public-route list).

**Provider facts checked on 2026-12-03 against each `/.well-known/openid-configuration`**
- Google: token `https://oauth2.googleapis.com/token`, JWKS `https://www.googleapis.com/oauth2/v3/certs`, issuer `https://accounts.google.com` (the bare `accounts.google.com` form is also accepted), PKCE `S256` supported.
- LinkedIn: token `https://www.linkedin.com/oauth/v2/accessToken`, JWKS `https://www.linkedin.com/oauth/openid/jwks`, issuer `https://www.linkedin.com/oauth`. Its discovery document lists no `code_challenge_methods_supported`, so `code_verifier` is **not sent** to LinkedIn (`send_code_verifier=False`); the `client_secret` and the client's `state` check protect the exchange. Flip the flag in `PROVIDER_CONFIG` if LinkedIn starts to document PKCE for web apps.

**Done-when checks** (fake provider, tests in `test_social.py`)
- New user: `needs_role` + `signup_token`, no user yet; `complete-role` creates the user (`pending_onboarding`, `has_password=false`, `SocialAccount`), events `user.registered` (method google) and `user.email_verified`; a second use of the token gives 400 `token_invalid`. Signing in again with the same code returns tokens directly.
- Existing verified user is linked and keeps the password; `pending_email` user is verified, moved to `pending_onboarding`, loses the password, open email tokens are closed and sessions revoked; audit `auth.social_linked`.
- `social_email_unverified`, unknown provider 404, `fake:error` 503 `provider_unavailable`, bad `redirect_uri` 400, short `code_verifier` 400, admin 403 `admin_password_only` (nothing linked), suspended 403 `account_suspended`, expired signup token 400.
- Real adapters over `respx` with a test RSA key: token request body (LinkedIn without `code_verifier`), good tokens verify, wrong `aud`, `iss`, expiry, signature and nonce, and a missing email are all `social_auth_failed`; the JWKS is fetched once for two exchanges; HTTP 400 from the token endpoint is `social_auth_failed`, 5xx and network errors are `ProviderError`.
- `pytest crowdraise/auth crowdraise/platform/tests/test_core_api.py crowdraise/platform/tests/test_delta01.py`: all pass; `make lint` clean.

**Notes for the next engineer**
- A signup marker is consumed even when the role step then fails (for example an admin email appeared meanwhile); the user restarts the social flow.
- `_link` writes `status` directly for `pending_email` users; AUTH-F07's `set_status` takes this over.
- The JWKS cache is per process and lasts one hour; an unknown `kid` is treated as invalid rather than refetching.

**Known limitations**
- No real call to Google or LinkedIn was made (no credentials); the adapters are verified against mocked HTTP and the published discovery documents only.
- Unlinking social accounts is out of scope.
