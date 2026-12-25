# AUTH: Accounts, sign-in, sessions and admin access

Everything about who a user is and whether they may do something: registration and email verification, password and social sign-in, short-lived access tokens with rotating refresh tokens, the account status machine, the "access gate" that keeps unfinished accounts out of product endpoints, and the admin role with permission areas and mandatory two-factor (TOTP).

> **Where the code lives.** `apps/core/crowdraise/auth/` (the Django app, label `crowdauth`) and `apps/core/crowdraise/accounts/` (the `User` model and `status.py`, the only place a status is changed). The WebSocket token check for AUTH-F08 lives in `apps/realtime/app/` (`user_token.py`, `close_codes.py`, `ws.py`). This README sits in `docs/02-auth/` beside the prompts, `progress.md`, `architecture/auth-module.md` and `tests/README.md`.

> **How this was written.** From the code on disk plus `progress.md` and the architecture note. Test counts are quoted from `progress.md` and were **not re-run**. Items I could not confirm are marked *(unverified)*. The web screens (AUTH-F09, F12) are the frontend engineer's and are out of scope.

## Table of contents

1. [Overview](#1-overview)
2. [Project status: what works today](#2-project-status-what-works-today)
3. [System architecture](#3-system-architecture)
4. [Request lifecycles and state machines](#4-request-lifecycles-and-state-machines)
5. [Concept guide](#5-concept-guide)
6. [Endpoint reference](#6-endpoint-reference)
7. [Configuration, running and testing](#7-configuration-running-and-testing)
8. [Known gaps and things to check](#8-known-gaps-and-things-to-check)

---

## 1. Overview

AUTH gives every other module five things:

1. **Who is calling.** `JWTAuthentication` is the default DRF authentication class. It reads the bearer access token and loads the user from the database; roles and status are never trusted from the token.
2. **May they proceed.** `IsActiveUser` (the default permission) lets only `active` users through, except on a short allow-list of paths (`/auth/`, `/onboarding/`, `/files/`, `/notifications/`, `/mobile/`, `/jobs/`) or views marked `gate_exempt = True`. Others get `403 account_not_active` with the user's `status` and a `next_step` hint. Role and admin helpers: `HasRole(*roles)`, `IsAdmin`, `HasAdminPermission(area)`, `IsSuperAdmin`, `RequiresMfa`.
3. **No id probing.** `get_object_for_user(...)` returns 404 for both "missing" and "someone else's". Shared objects (deals) use a module-level `for_participant` that raises the same 404.
4. **One door for status changes.** `accounts.status.set_status(user, new, actor=, reason=)` validates the transition table, audits, emits `user.status_changed`, ends sessions on suspend or deactivate, publishes a WebSocket update and runs registered hooks.
5. **Extension points** so AUTH needs no knowledge of later modules: `register_next_step_resolver`, `register_me_extension`, `register_status_hook`, `register_deactivation_hook`, `register_deactivation_guard`.

## 2. Project status: what works today

Source: `docs/02-auth/progress.md` (all rows done) and code on disk.

| ID | Feature | Status | Notes |
|---|---|---|---|
| F01 | Local registration and email verification | Built | Same 202 answer whether or not the email exists |
| F02 | Password login, lockout, access tokens | Built | 5 wrong passwords in 15 min lock for 15 min (defaults) |
| F03 | Refresh rotation, reuse detection, sessions | Built | Token families, `GET/DELETE /auth/sessions` |
| F04 | Authentication class, permissions, access gate | Built | Also `/auth/me` and the `next_step` hook |
| F05 | Password reset and change | Built | Reset always answers 202; change returns a fresh access token |
| F06 | Social sign-in (Google, LinkedIn) | Built | OIDC code + PKCE; adapters in `auth/oauth/` (`oidc.py`, `fake.py`) |
| F07 | Account status machine, suspension, deactivation | Built | Deactivation anonymises and runs module hooks |
| F08 | Real-time gateway JWT validation | Built | Gateway verifies tokens and asks Core about `tv` |
| F09 | Web auth screens and route guards | Frontend engineer | Not tracked here |
| F10 | Admin and Super Admin roles and permissions | Built | Ten permission areas; invites by email |
| F11 | Admin TOTP 2FA and admin sessions | Built | Recovery codes, 12 h admin sessions |
| F12 | Web Admin Panel shell | Frontend engineer | Not tracked here |
| Tests | `tests/README.md` (AUTH-T01 to T60) | Done per `progress.md` | 269 tests reported, plus 10 pipeline checks. Not re-run |

Test files on disk: `auth/tests/test_{access,admins,auth_pipeline,login,mfa,passwords,registration,rt_authorize,sessions,social,status}.py`, plus `accounts/tests/test_user_model.py`.

## 3. System architecture

### 3.1 High-level architecture

```mermaid
flowchart TB
  subgraph Callers["Callers"]
    WEBC["Web client<br/>refresh token in httpOnly cookie cr_refresh"]
    MOB["Mobile client<br/>refresh token in body, X-Client mobile"]
    ADM["Admin Panel<br/>web only"]
    GWY["Realtime gateway<br/>service JWT"]
    OTH["Other modules<br/>permissions, set_status, hooks"]
  end

  subgraph AuthApp["crowdraise.auth (label crowdauth)"]
    direction TB
    V["views.py, mfa_views.py, admin_views.py<br/>thin DRF views"]
    REG["registration.py<br/>register, verify, resend"]
    LOGIN["login.py<br/>lockout, MfaChallenge, finish_login"]
    SESS["sessions.py<br/>start, rotate, reuse detection,<br/>revoke family / all"]
    JWT["jwt.py<br/>mint_access, decode_access"]
    CRED["credentials.py<br/>reset, change"]
    SOC["social.py + oauth/<br/>sign in, link, complete-role"]
    DEA["deactivation.py<br/>suspend, reactivate, deactivate"]
    MFA["mfa.py + enrollment.py<br/>TOTP, recovery codes, challenge"]
    ADMS["admins.py<br/>AdminProfile, invites"]
    PERM["permissions.py + authentication.py<br/>JWTAuthentication, IsActiveUser,<br/>HasRole, HasAdminPermission, RequiresMfa"]
    HOOK["next_step.py, me.py<br/>resolver and extension registries"]
  end

  subgraph Acc["crowdraise.accounts"]
    USER[("User")]
    STAT["status.py<br/>set_status + hooks"]
  end

  subgraph PLAT["PLAT services"]
    AUD["audit.record"]
    EVT["events.emit"]
    NOT["notify + email"]
    THR["AuthIPThrottle"]
    CRY["EncryptedTextField<br/>(TOTP secret)"]
    RT["rt.publish + authorizers"]
    PRV["providers: oauth_google, oauth_linkedin"]
  end

  PG[("Postgres")]
  RD[("Redis cache<br/>mfa challenge, signup token, rate counters")]

  WEBC --> V
  MOB --> V
  ADM --> V
  OTH --> PERM
  OTH --> STAT
  GWY -->|"/internal/rt/authorize {user_id, channel, tv}"| RT
  V --> REG & LOGIN & SESS & CRED & SOC & DEA & MFA & ADMS
  LOGIN --> SESS --> JWT
  LOGIN --> MFA
  SOC --> LOGIN
  SOC --> PRV
  REG --> STAT
  DEA --> STAT
  STAT --> USER
  STAT --> SESS
  REG & LOGIN & SESS & CRED & DEA & MFA & ADMS --> AUD
  REG & SESS & STAT & DEA --> EVT
  REG & SESS & CRED & MFA --> NOT
  V --> THR
  MFA --> CRY
  MFA --> RD
  STAT --> RT
  SESS --> PG
  PERM --> HOOK
```

### 3.2 Data model

```mermaid
erDiagram
  USER ||--o{ EMAIL_TOKEN : receives
  USER ||--o{ REFRESH_TOKEN : holds
  REFRESH_TOKEN ||--o| REFRESH_TOKEN : replaced_by
  USER ||--o{ SOCIAL_ACCOUNT : links
  USER ||--o| ADMIN_PROFILE : "is admin"
  USER {
    uuid id PK
    citext email UK "lower-cased"
    string role "founder, investor, engineer, admin, unassigned"
    string status "7 states"
    string status_before_suspension
    int token_version "bumped to revoke all access tokens"
    smallint failed_login_count
    timestamptz locked_until
    char2 country
    timestamptz deleted_at
  }
  EMAIL_TOKEN {
    uuid id PK
    string purpose "verify_email, reset_password, admin_invite"
    string token_hash UK "raw token never stored"
    timestamptz expires_at
    timestamptz used_at
  }
  REFRESH_TOKEN {
    uuid id PK
    uuid family_id "one per sign-in"
    uuid jti UK
    string token_hash UK "SHA-256"
    bool mfa "session passed the second factor"
    timestamptz family_started_at
    timestamptz expires_at
    timestamptz revoked_at
    string revoked_reason "rotated, reuse_detected, logout, status_changed ..."
  }
  SOCIAL_ACCOUNT {
    uuid id PK
    string provider "google, linkedin"
    string subject
    citext email
  }
  ADMIN_PROFILE {
    uuid id PK
    bool is_super_admin
    array permissions "subset of 10 areas"
    text totp_secret "encrypted"
    timestamptz totp_confirmed_at
    json recovery_codes "hashed"
    smallint failed_2fa_count
    bigint last_totp_step "replay guard"
    timestamptz locked_until
    timestamptz deactivated_at
  }
```

Role values confirmed in `accounts/models.py`: `founder`, `investor`, `engineer`, `admin`, plus `unassigned` (signed up but has not yet chosen a role; ONBD's first step sets it). Admin permission areas (`auth/models.py`): `kyc, moderation, accounts, disputes, contracts, payouts, marketplace, poc, monitoring, audit`.

## 4. Request lifecycles and state machines

### 4.1 Registration and email verification

```mermaid
sequenceDiagram
  autonumber
  participant U as User
  participant API as POST /auth/register
  participant R as registration.py
  participant DB as Postgres
  participant M as Email (notify provider)

  U->>API: email, password, full_name, role
  API->>R: register()
  R->>R: validate password (length, common-password list, not the email)
  R->>R: one Argon2 hash on every path
  alt new email
    R->>DB: INSERT User (status pending_email) + EmailToken (hash only)
    R->>M: verification link (raw token, after commit)
    R->>DB: audit auth.registered, outbox user.registered
  else email exists
    R->>R: pending_email -> maybe resend; otherwise notify owner "already registered"
  end
  API-->>U: 202 same message in both cases
  U->>API: POST /auth/verify-email {token}
  API->>R: verify_email
  R->>DB: consume token (single use, 24 h default TTL)
  R->>DB: set_status pending_email -> pending_onboarding
  R->>DB: audit auth.email_verified, outbox user.email_verified
  API-->>U: 200
```

Resend is limited (`AUTH_RESEND_PER_HOUR`, default 3). Throttled per IP by `AuthIPThrottle`.

### 4.2 Password sign-in, with the admin second factor

```mermaid
sequenceDiagram
  autonumber
  participant C as Client
  participant L as login.py
  participant DB as Postgres
  participant S as sessions.py
  participant MF as mfa.py (Redis challenge)

  C->>L: POST /auth/login {email, password} + X-Client web|mobile
  L->>DB: SELECT user FOR UPDATE
  alt unknown email / no usable password
    L->>L: burn one password verification (equal timing)
    L-->>C: 401 invalid_credentials
  else locked_until in the future
    L-->>C: 423 account_locked {retry_after_s}
  else wrong password
    L->>DB: failed_login_count++ (committed), lock at threshold
    L-->>C: 401 invalid_credentials
  else deactivated / admin deactivated
    L-->>C: 401 invalid_credentials (recorded as failure)
  else pending_email
    L-->>C: 403 email_unverified {resend_url}
  else suspended
    L-->>C: 403 account_suspended
  else password ok
    L->>DB: reset failure counters
    alt not an admin
      L->>S: start_session -> new refresh family
      L-->>C: 200 access token + user (+ refresh in cookie or body)
    else admin on mobile
      L-->>C: web-only error
    else admin, 2FA enrolled
      L->>MF: create challenge (5 min)
      L-->>C: mfa_token (no tokens yet)
      C->>L: POST /auth/login/mfa {mfa_token, code}
      L->>MF: TOTP (+-1 step, replay-guarded) or one recovery code
      alt wrong code
        L-->>C: 401 invalid code; 5 wrong in 15 min lock 15 min and notify Super Admins
      else ok
        L->>MF: consume challenge
        L->>S: start_session(mfa=True)
        L-->>C: 200 tokens
      end
    else admin, not enrolled
      L->>S: start_session(mfa=False) restricted session
      L-->>C: 200 (only enrol endpoints work)
    end
  end
```

Constants confirmed in code: access token TTL 900 s, refresh 14 days sliding, admin session end 12 h after sign-in, lockout 5 attempts / 15 min window / 15 min lock, MFA challenge 300 s, 10 recovery codes, TOTP 6 digits / 30 s.

### 4.3 Refresh rotation and reuse detection

```mermaid
sequenceDiagram
  autonumber
  participant C as Client
  participant S as sessions.rotate
  participant DB as RefreshToken rows
  participant EV as audit + events + notify

  C->>S: POST /auth/token/refresh (cookie or body)
  S->>DB: SELECT by SHA-256(token) FOR UPDATE
  alt not found or expired
    S-->>C: 401 invalid_refresh_token
  else row already revoked
    alt revoked_reason = rotated  (an old token was replayed)
      S->>DB: revoke the whole family
      S->>EV: audit + outbox auth.refresh_reuse_detected + notify "someone used an old token"
      S-->>C: 401 refresh_reuse_detected
    else revoked on purpose (logout etc.)
      S-->>C: 401 invalid_refresh_token (not a theft signal)
    end
  else live
    alt user suspended or deactivated
      S->>DB: revoke family (status_changed)
      S-->>C: 401
    else admin past 12 h, or admin on mobile
      S-->>C: 401 / web-only
    else ok
      S->>DB: create successor (same family, same mfa flag), mark old rotated
      S-->>C: new access token + new refresh token
    end
  end
```

### 4.4 Account status machine

Transition table from `accounts/status.py`. `suspended` may also return to the status the user had before suspension (`status_before_suspension`).

```mermaid
stateDiagram-v2
  [*] --> pending_email: register
  pending_email --> pending_onboarding: email verified
  pending_email --> deactivated
  pending_onboarding --> pending_verification: ONBD steps done
  pending_onboarding --> suspended
  pending_onboarding --> deactivated
  pending_verification --> active: KYC approved
  pending_verification --> rejected: KYC rejected
  pending_verification --> pending_onboarding
  pending_verification --> suspended
  pending_verification --> deactivated
  rejected --> pending_verification: resubmit documents
  rejected --> suspended
  rejected --> deactivated
  active --> suspended: admin
  active --> deactivated: self
  suspended --> active: admin reactivate (back to prior status)
  suspended --> deactivated
  deactivated --> [*]
```

On `suspended` or `deactivated`, `set_status` revokes all sessions (`sessions.revoke_all`, which also bumps `token_version`) and publishes `user.status_changed` on the user's WebSocket channel. A reason (max 1000 chars) is mandatory when an admin makes the change.

### 4.5 Social sign-in

```mermaid
sequenceDiagram
  autonumber
  participant C as Client
  participant SO as social.py
  participant P as oauth_google / oauth_linkedin
  participant DB as Postgres

  C->>SO: POST /auth/social/{provider} {code, code_verifier, redirect_uri, nonce}
  SO->>SO: redirect_uri must be in AUTH_OAUTH_REDIRECT_URIS
  SO->>P: exchange code (PKCE)
  P-->>SO: identity (subject, email, email_verified, name)
  alt email not verified by provider
    SO-->>C: 400 social_email_unverified
  else known subject, or known email
    SO->>DB: link if needed. If the local account was never email-verified: mark verified,<br/>REMOVE its password (pre-hijacking guard), revoke sessions
    SO-->>C: login tokens (admins are refused)
  else brand-new person
    SO-->>C: NeedsRole {signup_token (15 min), email, name}
    C->>SO: POST /auth/social/complete-role {signup_token, role}
    SO->>SO: token is one-use (cache.add on jti)
    SO->>DB: create User (unusable password), straight to pending_onboarding, SocialAccount
    SO-->>C: login tokens
  end
```

### 4.6 Self-deactivation

```mermaid
flowchart TD
  A["POST /auth/deactivate"] --> B{"role is admin?"}
  B -->|yes| X1["403 forbidden_role"]
  B -->|no| C{"locked?"}
  C -->|yes| X2["423 account_locked"]
  C -->|no| D{"has a usable password?"}
  D -->|yes| E{"password correct?"}
  E -->|no| X3["400 field error + lockout counter"]
  D -->|no, social-only| F{"typed confirm word and recent session?"}
  F -->|no| X4["400 confirm / reauth_required"]
  E -->|yes| G
  F -->|yes| G{"any module guard blocks it?"}
  G -->|yes| X5["409 deactivation_blocked {reason}"]
  G -->|no| H["set_status deactivated, anonymise user, run deactivation hooks, audit, emit user.deactivated"]
```

No module has registered a `deactivation_guard` yet (money modules are not built), so the 409 path is currently only reachable from tests *(unverified; I did not search every module)*.

## 5. Concept guide

**Access vs refresh tokens.** The access token is a 15-minute HS256 JWT with claims `sub, jti, tv, fam, typ, iat, exp`. `tv` is the user's `token_version`; bumping it (logout-all, password change, suspension) invalidates every outstanding access token and is what the gateway's authorize call checks. `fam` ties the token to a refresh family. The refresh token is an opaque random string; only its SHA-256 is stored.

**Token family.** One sign-in = one family. Each refresh creates a successor and marks the old row `rotated`. Seeing a `rotated` token again means two parties hold it, so the family is revoked and the owner is notified.

**Where the refresh token goes.** Web: `httpOnly` cookie `cr_refresh` (`AUTH_COOKIE_SECURE` default true). Mobile: in the JSON body. The client declares itself with `X-Client: web|mobile` on login.

**`next_step`.** `/auth/me` and the `403 account_not_active` response tell the client where to send a not-yet-active user. AUTH answers `verify_email` and `suspended`; ONBD registers a resolver for the onboarding states (`choose_role`, a wizard step, `identity`, `await_verification`).

**Admin model.** An admin is a `User` with role `admin` plus an `AdminProfile`. `ADMIN_BASE_PERMISSIONS = (IsActiveUser, IsAdmin, RequiresMfa)`; add `HasAdminPermission("kyc")` etc. per endpoint. `RequiresMfa` checks the database on every request that the refresh family is live and passed 2FA, so revoking a session removes admin access at once. At least one active Super Admin must always exist. Admin accounts are created by invite (`/admin/admins`, `/auth/admin-invite/accept`) or the `createadmin` command, never by public sign-up.

**No account enumeration.** Registration and password reset answer identically for known and unknown emails and spend the same hashing time; login burns a verification for unknown emails.

**Pre-hijacking guard.** Linking a social identity to an email that was registered but never verified deletes that account's password.

**What AUTH writes to the audit log.** Registration, verification, login success and failures, refresh reuse, password reset and change, social link, status changes, suspension, deactivation, admin changes, 2FA events (never secrets or codes).

## 6. Endpoint reference

All under `/api/v1/` (from `auth/urls.py`).

| Method and path | Purpose |
|---|---|
| `POST /auth/register`, `/auth/verify-email`, `/auth/verify-email/resend` | Sign up and verify |
| `POST /auth/login`, `/auth/login/mfa` | Sign in; admin second step |
| `POST /auth/token/refresh`, `/auth/logout`, `/auth/logout-all` | Session lifecycle |
| `GET /auth/me`, `GET /auth/sessions`, `DELETE /auth/sessions/{family_id}` | Who am I, device list |
| `POST /auth/password/reset`, `/auth/password/reset/confirm`, `/auth/password/change` | Password flows |
| `POST /auth/social/{provider}`, `/auth/social/complete-role` | Social sign-in |
| `POST /auth/deactivate` | Self deactivation |
| `POST /auth/mfa/enroll`, `/auth/mfa/enroll/confirm`, `/auth/mfa/recovery-codes` | Admin 2FA setup |
| `POST /admin/users/{id}/suspend`, `/admin/users/{id}/reactivate` | Admin account actions |
| `GET/POST /admin/admins`, `/admin/admins/{id}` (+ `/deactivate`, `/resend-invite`), `POST /auth/admin-invite/accept` | Admin management |

Internal: `POST /internal/rt/authorize` (PLAT, used by the gateway, answers `token_revoked` when `tv` is stale).

## 7. Configuration, running and testing

Settings (`config/settings.py`, env overridable): `JWT_SIGNING_KEY` (required, at least 32 bytes), `AUTH_ACCESS_TTL_SECONDS=900`, `AUTH_REFRESH_TTL_DAYS=14`, `AUTH_ADMIN_SESSION_HOURS=12`, `AUTH_LOCKOUT_THRESHOLD=5`, `AUTH_LOCKOUT_WINDOW_MINUTES=15`, `AUTH_LOCKOUT_MINUTES=15`, `AUTH_VERIFY_EMAIL_TTL_HOURS=24`, `AUTH_RESEND_PER_HOUR=3`, `AUTH_RESET_TTL_MINUTES=60`, `AUTH_RESET_PER_HOUR=3`, `AUTH_COOKIE_SECURE`, `AUTH_OAUTH_REDIRECT_URIS`, `AUTH_SIGNUP_TOKEN_TTL_MINUTES=15`, `THROTTLE_AUTH_IP=10/min`.

Beat: `crowdauth.purge_refresh_tokens` daily at 04:00 UTC.

```sh
make up && make test-core        # whole Core suite
cd apps/core && uv run pytest crowdraise/auth crowdraise/accounts
```

The full test catalogue (AUTH-T01 to T60) is in `docs/02-auth/tests/README.md`.

## 8. Known gaps and things to check

- **Social providers:** `oauth/oidc.py` implements the real exchange and `oauth/fake.py` the test double. Whether the real Google and LinkedIn client ids and secrets are configured in any environment is *(unverified)*; no live provider test was run.
- **Email delivery** uses the notification email provider, which is the fake/Mailpit one unless a real provider is configured (see PLAT).
- **Audit admin endpoints** (`/admin/audit*`, PLAT-F06) were first protected by a temporary `IsStaffForNow` permission per the PLAT notes; whether they now use the `audit` admin permission area is *(unverified)*.
- **`accounts` tests/migration:** migration `0004` adds the `unassigned` role and alters the role constraint; I did not inspect the SQL.
