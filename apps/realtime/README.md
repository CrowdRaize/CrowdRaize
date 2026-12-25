# CrowdRaise real-time gateway

`WS /ws/{channel}` relays Redis `rt:<channel>` messages to authenticated browsers and apps. The client opens the socket
with the access token as a subprotocol: `new WebSocket(url, ["bearer", accessToken])`.

## Authentication (AUTH-F08)
- The token is the same HS256 access token Core issues (`JWT_SIGNING_KEY`): claims `sub`, `tv`, `fam`, `jti`, `iat`,
  `exp`, `typ="access"`. `iat` may be at most 10 s in the future.
- After the token check the gateway asks Core (`POST /internal/rt/authorize {user_id, channel, tv}`). Core answers
  `allowed: false, reason: "token_revoked"` when `tv` is stale (logout-all, password change, suspension, deactivation).
- The gateway closes a token at its `exp`.
- When a `session.revoked` message is published on `user:<id>`, every socket of that user on any channel closes with
  4401 (the message itself is delivered first to sockets on `user:<id>`).

## Close codes (`app/close_codes.py`)
| Code | Meaning | What the client does |
|---|---|---|
| 4400 | Malformed channel | A bug: do not retry |
| 4401 | Token expired, invalid or revoked | Refresh the access token, then reconnect. If the refresh fails, sign out |
| 4403 | Origin or channel not allowed | Do not retry; back off |
| 4408 | No heartbeat answer (answer `ping` with `{"type":"pong"}`) | Reconnect with backoff |
| 4429 | Too many open sockets for this user | Close other sockets, retry later |
| 1013 | Core or Redis unavailable, or the client reads too slowly | Reconnect with backoff |
| 1001 | The gateway is shutting down | Reconnect with backoff |

## Logs
`rt.auth_failed` (reason only), `rt.revoked_close` (user id and number of sockets). Tokens are never logged.
