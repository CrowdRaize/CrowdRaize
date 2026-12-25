# AUTH module architecture (living document)

The Implementer updates this file after every feature: change the feature's node from `⬜ planned` to `✅ built`, add components, edges and data that really exist, and correct anything that differs from the plan. AUTH-F09 and AUTH-F12 are built by the frontend engineer (A-31) and are shown for context only.

## Component diagram

```mermaid
flowchart TB
  subgraph PLAT["PLAT (built)"]
    USER[(User fields)]
    AUD[audit.record]
    EV[events.emit / outbox]
    THR[AuthIPThrottle]
    NOTIF[notify + email provider]
    CRY[crypto / EncryptedTextField]
    PROV[providers registry]
    RTP[rt.publish + /internal/rt/authorize]
    GW[RT gateway]
    CA[createadmin + hooks]
  end
  subgraph AUTH["Core app crowdauth + accounts.status"]
    F01[F01 register, verify, resend, EmailToken, token mail ✅ built]
    F02[F02 login, lockout, RefreshToken, JWT, JWTAuthentication ✅ built]
    F03[F03 rotate, reuse detection, logout, logout-all, sessions ✅ built]
    F04[F04 IsActiveUser gate, HasRole, IsAdmin, get_object_for_user, /auth/me, next_step ✅ built]
    F05[F05 password reset + change ✅ built]
    F06[F06 social sign-in, SocialAccount, oauth providers ✅ built]
    F07[F07 set_status, suspend/reactivate, deactivate + anonymise ✅ built]
    F10[F10 AdminProfile, HasAdminPermission, IsSuperAdmin, admin management, invites ✅ built]
    F11[F11 TOTP, recovery codes, login/mfa, RequiresMfa, 12 h admin sessions ✅ built]
  end
  F08[F08 gateway token checks + revocation close ✅ built]
  WEB[F09/F12 web auth + Admin Panel<br/>frontend engineer]
  F01 --> F02 --> F03 --> F04
  F04 --> F05
  F04 --> F06
  F04 --> F07 --> F10 --> F11
  F04 --> F08
  F01 --> USER
  F01 --> NOTIF
  F01 --> EV
  F01 --> AUD
  F01 --> THR
  F01 --> CRY
  F03 --> RTP
  F06 --> PROV
  F07 --> NOTIF
  F10 --> CA
  F11 --> CRY
  F11 --> NOTIF
  F08 --> GW
  F08 --> RTP
  WEB -.REST + WS.-> F04
```

## Data model (planned)

```mermaid
erDiagram
  USER ||--o{ EMAIL_TOKEN : receives
  USER ||--o{ REFRESH_TOKEN : holds
  REFRESH_TOKEN ||--o| REFRESH_TOKEN : replaced_by
  USER ||--o{ SOCIAL_ACCOUNT : links
  USER ||--o| ADMIN_PROFILE : "is admin"
  USER {
    uuid id PK
    citext email UK
    string role
    string status
    string status_before_suspension
    int token_version
    int failed_login_count
    datetime last_failed_login_at
    datetime locked_until
    datetime deleted_at
  }
  EMAIL_TOKEN {
    uuid id PK
    string purpose
    string token_hash UK
    datetime expires_at
    datetime used_at
  }
  REFRESH_TOKEN {
    uuid id PK
    uuid family_id
    uuid jti UK
    string token_hash UK
    bool mfa
    datetime family_started_at
    datetime expires_at
    datetime revoked_at
    string revoked_reason
  }
  SOCIAL_ACCOUNT {
    uuid id PK
    string provider
    string subject
    citext email
  }
  ADMIN_PROFILE {
    uuid id PK
    bool is_super_admin
    string_array permissions
    text totp_secret
    datetime totp_confirmed_at
    json recovery_codes
    int failed_2fa_count
    bigint last_totp_step
    datetime locked_until
    datetime deactivated_at
  }
```

## Key rules (summary)
- Access JWT: HS256, 15 min, claims `sub, jti, tv, fam, typ, iat, exp`; roles and status read from the DB. Refresh: opaque, SHA-256 stored, 14 days sliding, family reuse detection; admin families end 12 h after login (A-34).
- Gate: non-active users reach only `/auth`, `/onboarding`, `/files`, `/notifications`, `/mobile`, `/jobs` and `gate_exempt` views.
- Admin endpoints: `ADMIN_BASE_PERMISSIONS` (admin role + active profile + MFA session) + `HasAdminPermission(area)`; at least one active Super Admin.
- Token emails go straight to the email provider after commit; raw tokens never reach the database or logs.

## Public interface summary (update as built)

| Feature | Exposes |
|---|---|
| F01 | `POST /auth/register`, `/auth/verify-email`, `/auth/verify-email/resend`; `tokens.issue_email_token`, `tokens.consume_email_token`, `mail.send_token_email`, `mail.TOKEN_EMAILS`, `passwords.validate_password`, `registration.register/verify_email/resend_verification` |
| F02 | `POST /auth/login` (needs `X-Client: web\|mobile`); `jwt.mint_access/decode_access`, `sessions.start_session`, `authentication.JWTAuthentication`, `cookies.set_refresh_cookie/clear_refresh_cookie` (`cr_refresh`), `login.login`, `errors.TokenExpired/TokenRevoked`, `UserSummarySerializer`. Data: `RefreshToken` (crowdauth 0002), `User.failed_login_count/last_failed_login_at/locked_until` (accounts 0002). Settings: `JWT_SIGNING_KEY` (required, ≥32 bytes), `AUTH_ACCESS_TTL_SECONDS`, `AUTH_REFRESH_TTL_DAYS`, `AUTH_LOCKOUT_*`, `AUTH_COOKIE_SECURE`. PLAT exception handler now keeps `token_expired`/`token_revoked` codes and `WWW-Authenticate: Bearer` |
| F03 | `POST /auth/token/refresh`, `/auth/logout`, `/auth/logout-all`, `GET /auth/sessions`, `DELETE /auth/sessions/{id}`; `rotate`, `revoke_family`, `revoke_all` |
| F04 | DRF defaults (`JWTAuthentication`, `IsActiveUser`; a view opts out with `AllowAny`), `permissions.IsActiveUser/IsAuthenticatedAnyStatus/HasRole(*roles)/IsAdmin`, `access.get_object_for_user`, `next_step.register_next_step_resolver/resolve_next_step`, `me.register_me_extension`, `MeSerializer` (used by login, refresh and `GET /auth/me`), `schema.JWTAuthenticationScheme` (bearer). Gate: non-active users reach only `gate_exempt` views and `/auth/ /onboarding/ /files/ /notifications/ /mobile/ /jobs/`, else `403 account_not_active` with `details.status` and `details.next_step`. `JWTAuthentication` binds `user_id` into the log context |
| F05 | `POST /auth/password/reset` (always 202, 3 mails/hour/email), `/auth/password/reset/confirm`, `/auth/password/change` (returns a new access token); `credentials.request_reset/confirm_reset/change_password`, `sessions.revoke_other_families`, `registration.hourly_limit_allowed`. Settings `AUTH_RESET_TTL_MINUTES`, `AUTH_RESET_PER_HOUR`. Catalogue `security.password_changed` (mandatory email). Weak-password errors from these endpoints are filed under `details.fields.new_password` |
| F06 | `POST /auth/social/{provider}`, `/auth/social/complete-role`; `OAuthProvider`, `oauth_google`, `oauth_linkedin`, `finish_login` |
| F07 | `accounts.set_status`, status hooks, deactivation hooks and guards; `POST /admin/users/{id}/suspend|reactivate`, `POST /auth/deactivate` |
| F08 | Gateway token verification, `tv` in `/internal/rt/authorize`, revocation close, close-code table |
| F10 | `AdminProfile`, `HasAdminPermission`, `IsSuperAdmin`, `ADMIN_BASE_PERMISSIONS`, `/admin/admins*`, `/auth/admin-invite/accept` |
| F11 | `POST /auth/login/mfa`, `/auth/mfa/enroll`, `/auth/mfa/enroll/confirm`, `/auth/mfa/recovery-codes`; `RequiresMfa` |
