"""WebSocket close codes the gateway uses, in one table. The browser and mobile clients read these (AUTH-F08).

| Code | Name              | Meaning                                    | Client action                         |
|------|-------------------|--------------------------------------------|---------------------------------------|
| 4400 | BAD_CHANNEL       | The channel name is malformed              | Fix the code; do not retry            |
| 4401 | AUTH              | Token expired, invalid or revoked          | Refresh the token, then reconnect     |
| 4403 | FORBIDDEN         | Origin or channel not allowed for this user| Do not retry; back off                |
| 4408 | PONG_TIMEOUT      | No heartbeat answer in time                | Reconnect with backoff                |
| 4429 | TOO_MANY          | Too many open sockets for this user        | Close other sockets, retry later      |
| 1013 | TRY_AGAIN_LATER   | Core or Redis unavailable, slow consumer   | Reconnect with backoff                |
| 1001 | GOING_AWAY        | The gateway is shutting down               | Reconnect with backoff                |
"""

BAD_CHANNEL = 4400
BAD_TOKEN = 4401
FORBIDDEN = 4403
PONG_TIMEOUT = 4408
TOO_MANY = 4429
GOING_AWAY = 1001
TRY_AGAIN_LATER = 1013

TABLE: dict[int, str] = {
    BAD_CHANNEL: "bad channel",
    BAD_TOKEN: "auth expired or revoked: refresh and reconnect",
    FORBIDDEN: "forbidden: do not retry",
    PONG_TIMEOUT: "heartbeat timeout: reconnect",
    TOO_MANY: "too many connections",
    TRY_AGAIN_LATER: "try later",
    GOING_AWAY: "going away",
}
