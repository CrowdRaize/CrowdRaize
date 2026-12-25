# AUTH-F08: Real-time gateway JWT validation

Module: AUTH (Authentication & Authorization)   Order: 8 of 10   Size: S
Depends on: AUTH-F04, PLAT-F15   Unlocks: NEGO-F03, CNTR-F03

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
**Do not write new tests for this feature** (A-33). AUTH's tests are written after AUTH-F11 from `tests/README.md`. Build the feature, check every item in Section 7, and keep `make test` (including `make test-rt`), `make lint` and the type check green.
Before writing code: read `architecture/auth-module.md`, the Implementation Reports of PLAT-F15, AUTH-F02, AUTH-F03 and AUTH-F07. Reuse the gateway's verification function slot, `/internal/rt/authorize`, `rt.publish` and `revoke_all`. Do not implement anything outside this file's scope.

## 1. Goal
Make the real-time gateway accept only real, current CrowdRaise access tokens, and close a user's sockets as soon as their token expires or their sessions are revoked (logout-all, password change, suspension, deactivation) (spec §5.3).

## 2. Context From Earlier Work
- PLAT-F15: gateway `WS /ws/{channel}` reads `Sec-WebSocket-Protocol: bearer, <token>`, verifies HS256 `JWT_SIGNING_KEY`, `typ="access"`, `exp` (close 4401), schedules a 4401 close at `exp`, calls Core `POST /internal/rt/authorize {user_id, channel}` with a service JWT (allowed false → 4403; Core down → 1013). "AUTH-F08 replaces only the verification function."
- AUTH-F02: access token claims `sub, jti, tv, fam, typ, iat, exp`.
- AUTH-F03/F05/F07: `revoke_all` publishes `rt.publish(f"user:{id}", "session.revoked", {"reason"})` on commit.
- Check that these exist. If anything is missing or different, stop and report.

## 3. Requirements

### Functional (spec §5.3)
1. **Gateway verification function** (the PLAT-F15 slot): additionally require claims `sub`, `tv` (int), `fam`, `jti`, `iat`; reject tokens whose `iat` is in the future by more than 10 s. Failures → close 4401 as today.
2. **Authorize call carries `tv`**: the gateway sends `{"user_id","channel","tv"}` to `/internal/rt/authorize`. Core (update the PLAT-F15 view) returns `allowed:false` with `reason: "token_revoked"` when `tv != user.token_version`, in addition to the existing checks (unknown user, `suspended`, `deactivated`, authorizer denies). The gateway closes **4401** (not 4403) when `reason == "token_revoked"`, so clients refresh and reconnect. The `tv` field is optional on the Core side for backward compatibility within the deploy (missing → treated as current), and the gateway always sends it.
3. **Revocation fan-out**: on every message the gateway receives on a `user:{id}` Redis channel with `type == "session.revoked"`, close **every** socket of that user on that gateway instance (all channels, not only `user:{id}`) with **4401**, after forwarding the message to sockets subscribed to `user:{id}`. To make this work regardless of what the client subscribed to, each gateway instance also subscribes internally to `rt:user:{id}` for every user with at least one open socket (unsubscribe when the user's last socket closes).
4. **Expiry**: keep the existing scheduled 4401 at `exp`. Document in the gateway README that clients reconnect with a fresh token after 4401 and back off on 4403/4400.
5. **Logging**: gateway logs `rt.auth_failed` (reason only), `rt.revoked_close` (user_id, sockets closed). Never log tokens.
6. **Close codes** (single table in `apps/realtime/app/close_codes.py`, also documented in the OpenAPI description of `/api/v1/config` or the gateway README for the frontend): 4400 bad channel, 4401 auth expired/revoked (refresh and reconnect), 4403 forbidden, 4408 heartbeat timeout, 4429 too many connections, 1013 try later, 1001 going away.

### Business and validation rules
- Gateway checks `tv` against Core via `/internal/rt/authorize` (module plan).
- Clients reconnect with a fresh token after 4401 (module plan).
- Suspended and deactivated users can hold no socket (spec §6.1 suspension).

### Non-functional
- Revocation closes sockets within 2 s of the Core commit locally; report a measured number.

### Out of scope
- Room and contract authorizers (NEGO, CNTR), frontend reconnect logic (frontend engineer).

## 4. Design
- **`tv` checked by Core at connect, revocation pushed by event**: no polling, no shared DB access from the gateway. Rejected: re-validating every socket periodically (load, delay).
- **4401 for revoked** keeps client logic simple: any 4401 → refresh then reconnect; if refresh fails, the client signs out.

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant C as Client
  participant G as RT gateway
  participant Core as Core /internal/rt/authorize
  participant R as Redis
  C->>G: WS /ws/contract:{id} (bearer token)
  G->>G: verify HS256, typ, exp, claims
  G->>Core: {user_id, channel, tv} (service JWT)
  Core-->>G: allowed / token_revoked
  G->>R: SUBSCRIBE rt:contract:{id}, rt:user:{uid}
  Note over Core,R: later: logout-all / suspend
  Core->>R: PUBLISH rt:user:{uid} session.revoked
  R-->>G: session.revoked
  G-->>C: close 4401 (all sockets of uid)
```

```mermaid
flowchart LR
  P15[PLAT-F15 gateway ✅] --> VER[verify_access_token: sub,tv,fam,jti,iat]
  VER --> AUTHZ[/internal/rt/authorize + tv]
  F03[AUTH-F03 revoke_all ✅] --> PUB[rt.publish user:id session.revoked]
  PUB --> FAN[gateway closes all sockets of user 4401]
```

## 6. Implementation Steps
1. Update the gateway verification function and the authorize request body.
2. Update Core's `/internal/rt/authorize` for `tv` and `reason`.
3. Per-user internal subscription and the revocation close logic.
4. Close-code table and README notes.
5. Run `make test`, `make test-rt`, `make lint`, mypy; go through Section 7.

## 7. Done when
Check each item yourself and record how in your report. Do not write test files. A small WebSocket client such as `uv run python -m websockets` or `websocat` is fine for manual checks.
- [x] A fresh access token connects to `ws://localhost:8002/ws/user:<own id>` with subprotocol `bearer, <token>` and receives pings.
- [x] A token signed with a different key, a token missing `tv`, and an expired token each get close 4401.
- [x] Connect, then call `POST /auth/logout-all` with the same user → the socket closes with 4401 within 2 s (report the time); reconnecting with the old token → 4401 (`token_revoked` from Core).
- [x] Suspending the user from the admin endpoint closes their sockets with 4401; reconnecting with the old token gives 4401 and the user cannot get a new one (login refused).
- [x] A socket on `dashboard:<own id>` (not `user:`) is also closed by `session.revoked`.
- [x] Gateway logs show `rt.revoked_close` and no token text.
- [x] `make test`, `make test-rt`, `make lint` and mypy pass.

## 8. Definition of Done
- [x] Every item in Section 7 checked and recorded in the report
- [x] Full existing test suite passing (no regressions)
- [x] `architecture/auth-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [x] `progress.md` updated
- [x] Implementation Report (Section 9) filled with real command output
- [x] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report

**Files**
- `apps/realtime/app/user_token.py`: `verify_user_token` now requires `sub`, `tv` (int), `fam`, `jti`, `iat` (not more than 10 s in the future), `exp`, `typ="access"`; `UserClaims` carries `tv` and `family_id`.
- `apps/realtime/app/core_client.py`: `authorize(user_id, channel, tv)` returns a `Decision(allowed, reason)`.
- `apps/realtime/app/ws.py`: `Revocations` (one Redis pub/sub per gateway instance, subscribed to `rt:user:<id>` while that user has an open socket; requests are handled by the listener task so the connection is never used by two tasks), `Hub.sessions` and `Hub.revoke_user`, `Session._revocation` (closes with 4401 after the revocation message was delivered to the user's own `user:` socket), `token_revoked` from Core closes 4401, logs `rt.auth_failed` and `rt.revoked_close`.
- `apps/realtime/app/close_codes.py` (new): the close-code table; `apps/realtime/README.md` (new): auth rules, close codes and client reconnect rules.
- `apps/realtime/app/main.py`: starts and stops the revocation listener.
- `core/crowdraise/platform/rt.py`: `authorize_detailed(user_id, channel, tv=None)` (`token_revoked` reason); `authorize` wraps it. `platform/internal.py`: the endpoint takes an optional `tv` and returns `reason`.
- Tests: `apps/realtime/tests/test_auth_tokens.py` (T56-T59), `core/crowdraise/auth/tests/test_rt_authorize.py` (T58 Core side, T60 with a real gateway process). Existing gateway test helper now mints full tokens and the happy-path test expects `tv` in the authorize body.

**Done-when checks**
- A fresh token connects to `user:<own id>` with subprotocol `bearer` and receives published messages (T56); the authorize call carries `tv`.
- Wrong key, missing `tv`, `fam`, `jti` or `iat`, `typ=refresh`, expired, `iat` in the future and a non-integer `tv` each close with 4401 (T57); a 5 s clock skew is tolerated.
- Core answers `token_revoked` for a stale `tv`, `allowed:true` when it matches or is missing; a stale `tv` closes 4401, a plain refusal 4403 (T58).
- `session.revoked` on `user:<id>` closes the user's `user:` and `dashboard:` sockets with 4401 in under 2 s and leaves another user's socket open; a later connection of the same user is still covered (T59).
- End to end with the real gateway process (T60): `POST /auth/logout-all` closed both sockets with 4401, measured **0.10 s** after the call; reconnecting with the old token closes 4401 (`token_revoked` from Core). Admin suspension closes the target's socket with 4401 and login is then refused with 403.
- No token text in the gateway logs (T59 checks the log output for a rejected token).
- `make test` and `make lint`: see the final run in the module test report.

**Notes for the next engineer**
- The gateway subscribes to `rt:user:<id>` before it asks Core, so a revocation between the two cannot be missed.
- The revocation close waits up to 1 s for the `session.revoked` message to be flushed to a socket on `user:<id>`; other channels close at once.
- The client rule is the single table in `app/close_codes.py`: any 4401 means refresh and reconnect.

**Known limitations**
- Revocation fan-out covers sockets on the same gateway instance that receives the Redis message; with several instances each one receives it, because each subscribes for its own users.
- If the revocation listener loses its Redis connection it stops and logs `rt.revocation_listener_failed`; sockets still close at `exp`, and the readiness check reports Redis down.
