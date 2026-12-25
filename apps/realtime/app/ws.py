"""`WS /ws/{channel}`: authenticate, ask Core for permission, then relay Redis `rt:<channel>` messages to the socket.

Every refusal accepts the handshake first and then closes with an application code, so browsers can read the code.
"""

import asyncio
import json
import re
import time
from collections import defaultdict, deque
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from uuid import UUID

import redis.asyncio as aioredis
import structlog
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from starlette.websockets import WebSocketState

from app.close_codes import BAD_CHANNEL, BAD_TOKEN, FORBIDDEN, GOING_AWAY, PONG_TIMEOUT, TOO_MANY, TRY_AGAIN_LATER
from app.config import Settings
from app.core_client import CoreClient, CoreUnavailable
from app.user_token import InvalidUserToken, UserClaims, verify_user_token

logger = structlog.get_logger("realtime.ws")
router = APIRouter()

CHANNEL_PATTERN = re.compile(r"^[a-z]+:[0-9a-f-]{36}(:party:(founder|investor))?$")


ClientHandler = Callable[[UserClaims, str, dict[str, object]], Awaitable[None]]
ConnectHandler = Callable[["Session"], Awaitable[None]]
_client_handlers: dict[str, ClientHandler] = {}
current_session: ContextVar["Session"] = ContextVar("current_session")
_connect_handlers: dict[str, ConnectHandler] = {}

SHARED_ROOM = re.compile(r"^room:[0-9a-f-]{36}$")
PRESENCE_TTL_S = 60
FRAME_LIMIT = 60
FRAME_WINDOW_S = 10.0


def register_client_handler(type: str, fn: ClientHandler) -> None:  # noqa: A002 - name fixed by the spec
    """React to client messages of `type`; `fn(claims, channel, message)`. `current_session.get()` is the socket."""
    _client_handlers[type] = fn


def register_connect_handler(prefix: str, fn: ConnectHandler) -> None:
    """Run `fn(session)` once for every new socket whose channel starts with `<prefix>:`, before relaying starts."""
    _connect_handlers[prefix] = fn


class Hub:
    """In-memory connection bookkeeping: per-user counts and the open sockets (for a clean shutdown)."""

    def __init__(self) -> None:
        self.per_user: defaultdict[UUID, int] = defaultdict(int)
        self.sockets: set[WebSocket] = set()
        self.sessions: defaultdict[UUID, set[Session]] = defaultdict(set)
        self.revocations: Revocations | None = None

    def revoke_user(self, user_id: UUID) -> int:
        """Tell every open session of the user (any channel) to close with 4401. Returns how many were told."""
        sessions = list(self.sessions.get(user_id, ()))
        for session in sessions:
            session.revoke()
        if sessions:
            logger.info("rt.revoked_close", user_id=str(user_id), sockets_closed=len(sessions))
        return len(sessions)

    async def close_all(self, code: int = GOING_AWAY) -> None:
        for socket in list(self.sockets):
            if socket.application_state == WebSocketState.CONNECTED:
                await socket.close(code=code)


async def _safe_close(websocket: WebSocket, code: int) -> None:
    if websocket.application_state == WebSocketState.CONNECTED:
        try:
            await websocket.close(code=code)
        except (RuntimeError, WebSocketDisconnect, OSError):
            pass


class Revocations:
    """One Redis subscription per gateway instance to `rt:user:<id>` for every user with an open socket. A
    `session.revoked` message there closes all of that user's sockets, whatever channel they listen to (AUTH-F08).

    Subscribe and unsubscribe requests are handled by the listener task itself, because a Redis pub/sub connection
    must not be used by two tasks at once; `watch` returns once the subscription is active."""

    def __init__(self, redis: aioredis.Redis, hub: "Hub") -> None:
        self._redis = redis
        self._hub = hub
        self._refs: defaultdict[UUID, int] = defaultdict(int)
        self._requests: asyncio.Queue[tuple[str, str, asyncio.Future[None]]] = asyncio.Queue()
        self._task: asyncio.Task[None] | None = None

    def start(self) -> None:
        self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)

    async def _request(self, action: str, channel: str) -> None:
        done: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        await self._requests.put((action, channel, done))
        await asyncio.wait_for(done, timeout=3.0)

    async def watch(self, user_id: UUID) -> None:
        self._refs[user_id] += 1
        if self._refs[user_id] == 1:
            await self._request("subscribe", f"rt:user:{user_id}")

    async def unwatch(self, user_id: UUID) -> None:
        self._refs[user_id] -= 1
        if self._refs[user_id] <= 0:
            del self._refs[user_id]
            try:
                await self._request("unsubscribe", f"rt:user:{user_id}")
            except (TimeoutError, asyncio.CancelledError):
                pass

    async def _run(self) -> None:
        pubsub = self._redis.pubsub()
        try:
            while True:
                while not self._requests.empty():
                    action, channel, done = self._requests.get_nowait()
                    try:
                        await (pubsub.subscribe(channel) if action == "subscribe" else pubsub.unsubscribe(channel))
                    except (aioredis.RedisError, OSError) as exc:
                        if not done.done():
                            done.set_exception(exc)
                    else:
                        if not done.done():
                            done.set_result(None)
                if not pubsub.subscribed:
                    await asyncio.sleep(0.02)
                    continue
                message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=0.05)
                if message is not None:
                    self._handle(message)
        except (aioredis.RedisError, OSError) as exc:
            logger.error("rt.revocation_listener_failed", error=type(exc).__name__)
        finally:
            try:
                await pubsub.aclose()
            except (aioredis.RedisError, OSError):
                pass

    def _handle(self, message: dict[str, object]) -> None:
        channel = message.get("channel")
        data = message.get("data")
        channel_text = channel.decode() if isinstance(channel, bytes) else str(channel)
        data_text = data.decode() if isinstance(data, bytes) else str(data)
        try:
            body = json.loads(data_text)
            user_id = UUID(channel_text.removeprefix("rt:user:"))
        except ValueError:
            return
        if isinstance(body, dict) and body.get("type") == "session.revoked":
            self._hub.revoke_user(user_id)


class Session:
    """One connected, authorized socket: cooperating tasks; the first to finish decides the close code."""

    def __init__(
        self, websocket: WebSocket, claims: UserClaims, channel: str, redis: aioredis.Redis, settings: Settings
    ) -> None:
        self.ws = websocket
        self.claims = claims
        self.channel = channel
        self.redis = redis
        self.settings = settings
        self.queue: asyncio.Queue[str] = asyncio.Queue(maxsize=settings.send_queue_size)
        self.last_pong = time.monotonic()
        self.core: CoreClient | None = None
        self.last_typing = float("-inf")
        self._frames: deque[float] = deque()
        self._send_lock = asyncio.Lock()
        self._revoked = asyncio.Event()

    def revoke(self) -> None:
        self._revoked.set()

    async def _send(self, text: str) -> None:
        async with self._send_lock:
            await self.ws.send_text(text)

    async def send_json(self, payload: dict[str, object]) -> None:
        """Send one event to this socket only."""
        await self._send(json.dumps(payload, separators=(",", ":")))

    @property
    def presence_key(self) -> str | None:
        """Redis key that says this user has the shared room open (read by Core for offline notifications)."""
        if not SHARED_ROOM.fullmatch(self.channel):
            return None
        return f"rt:presence:{self.channel}:{self.claims.user_id}"

    async def _touch_presence(self) -> None:
        if self.presence_key is not None:
            try:
                await self.redis.set(self.presence_key, 1, ex=PRESENCE_TTL_S)
            except (aioredis.RedisError, OSError):
                logger.warning("ws.presence_unavailable")

    async def _drop_presence(self) -> None:
        if self.presence_key is not None:
            try:
                await self.redis.delete(self.presence_key)
            except (aioredis.RedisError, OSError):
                logger.warning("ws.presence_unavailable")

    async def _subscriber(self, pubsub: aioredis.client.PubSub) -> int | None:
        while True:
            message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
            if message is None:
                continue
            data = message["data"]
            try:
                self.queue.put_nowait(data.decode() if isinstance(data, bytes) else str(data))
            except asyncio.QueueFull:
                logger.warning("ws.slow_consumer", channel=self.channel, user_id=str(self.claims.user_id))
                return TRY_AGAIN_LATER

    async def _sender(self) -> int | None:
        while True:
            await self._send(await self.queue.get())

    async def _receiver(self) -> int | None:
        while True:
            try:
                raw = await self.ws.receive_text()
            except WebSocketDisconnect:
                return None
            if self.channel.startswith("room:") and self._too_many_frames():
                return TOO_MANY
            try:
                message = json.loads(raw)
            except ValueError:
                message = None
            if not isinstance(message, dict):
                if self.channel.startswith("room:"):
                    await self.send_error("message", "validation_error", "Messages must be JSON objects.")
                continue
            kind = message.get("type")
            if kind == "pong":
                self.last_pong = time.monotonic()
                await self._touch_presence()
            elif isinstance(kind, str) and kind in _client_handlers:
                token = current_session.set(self)
                try:
                    await _client_handlers[kind](self.claims, self.channel, message)
                finally:
                    current_session.reset(token)

    def _too_many_frames(self) -> bool:
        now = time.monotonic()
        self._frames.append(now)
        while self._frames and now - self._frames[0] > FRAME_WINDOW_S:
            self._frames.popleft()
        return len(self._frames) > FRAME_LIMIT

    async def send_error(self, kind: str, code: str, message: str, client_id: object = None) -> None:
        data: dict[str, object] = {"for": kind, "code": code, "message": message}
        if client_id is not None:
            data["client_id"] = client_id
        await self.send_json({"type": "error", "data": data})

    async def _heartbeat(self) -> int | None:
        while True:
            await asyncio.sleep(self.settings.heartbeat_interval_s)
            if time.monotonic() - self.last_pong > self.settings.pong_timeout_s:
                return PONG_TIMEOUT
            await self._send(json.dumps({"type": "ping", "ts": _now()}))

    async def _expiry(self) -> int | None:
        await asyncio.sleep(max(0.0, self.claims.exp - time.time()))
        return BAD_TOKEN

    async def _revocation(self) -> int | None:
        """The user's sessions were revoked: close with 4401 once the revocation message itself has been delivered to
        a socket that listens on `user:<id>`."""
        await self._revoked.wait()
        if self.channel == f"user:{self.claims.user_id}":
            await asyncio.sleep(0.1)
            deadline = time.monotonic() + 1.0
            while not self.queue.empty() and time.monotonic() < deadline:
                await asyncio.sleep(0.02)
        return BAD_TOKEN

    async def run(self) -> int | None:
        pubsub = self.redis.pubsub()
        await pubsub.subscribe("rt:" + self.channel)
        await self._touch_presence()
        handler = _connect_handlers.get(self.channel.split(":", 1)[0])
        if handler is not None:
            await handler(self)
        tasks = [
            asyncio.create_task(coro)
            for coro in (
                self._subscriber(pubsub),
                self._sender(),
                self._receiver(),
                self._heartbeat(),
                self._expiry(),
                self._revocation(),
            )
        ]
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            code: int | None = None
            for task in done:
                if task.cancelled():
                    continue
                if exc := task.exception():
                    if not isinstance(exc, (WebSocketDisconnect, RuntimeError, OSError)):
                        logger.error("ws.task_failed", error=type(exc).__name__)
                        code = TRY_AGAIN_LATER
                else:
                    code = task.result() or code
            return code
        finally:
            for task in tasks:
                task.cancel()
            await self._drop_presence()  # first await: still runs when this task is itself being cancelled
            await asyncio.gather(*tasks, return_exceptions=True)
            try:
                await pubsub.unsubscribe("rt:" + self.channel)
                await pubsub.aclose()
            except (aioredis.RedisError, OSError):
                pass


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


@router.websocket("/ws/{channel}")
async def connect(websocket: WebSocket, channel: str) -> None:
    state = websocket.app.state
    settings: Settings = state.settings
    hub: Hub = state.hub
    core: CoreClient = state.core
    offered = websocket.scope.get("subprotocols", [])
    await websocket.accept(subprotocol="bearer" if "bearer" in offered else None)

    origin = websocket.headers.get("origin")
    if origin is None or origin not in settings.allowed_origins:
        return await _refuse(websocket, FORBIDDEN, "origin", channel)
    token = next((p for p in offered if p != "bearer"), None)
    if token is None:
        return await _refuse(websocket, BAD_TOKEN, "no_token", channel)
    try:
        claims = verify_user_token(token, settings.jwt_signing_key)
    except InvalidUserToken:
        return await _refuse(websocket, BAD_TOKEN, "bad_token", channel)
    if not CHANNEL_PATTERN.fullmatch(channel):
        return await _refuse(websocket, BAD_CHANNEL, "bad_channel", channel, claims.user_id)

    if hub.per_user[claims.user_id] >= settings.rt_max_connections_per_user:
        return await _refuse(websocket, TOO_MANY, "too_many_connections", channel, claims.user_id)
    hub.per_user[claims.user_id] += 1
    hub.sockets.add(websocket)
    code: int | None = None
    watching = False
    session: Session | None = None
    try:
        try:
            if hub.revocations is not None:  # listen for revocations before asking Core, so none can slip through
                await hub.revocations.watch(claims.user_id)
                watching = True
            decision = await core.authorize(claims.user_id, channel, claims.tv)
        except (CoreUnavailable, aioredis.RedisError, TimeoutError, OSError) as exc:
            logger.warning("ws.core_unavailable", reason=str(exc) or type(exc).__name__)
            return await _safe_close(websocket, TRY_AGAIN_LATER)
        if not decision.allowed:
            if decision.reason == "token_revoked":
                return await _refuse(websocket, BAD_TOKEN, "token_revoked", channel, claims.user_id)
            return await _refuse(websocket, FORBIDDEN, "not_authorized", channel, claims.user_id)
        logger.info("ws.connected", channel=channel, user_id=str(claims.user_id))
        session = Session(websocket, claims, channel, state.redis, settings)
        session.core = core
        hub.sessions[claims.user_id].add(session)
        try:
            code = await session.run()
        except asyncio.CancelledError:
            await _safe_close(websocket, GOING_AWAY)
            raise
        except (aioredis.RedisError, OSError):
            code = TRY_AGAIN_LATER
        if code is not None:
            await _safe_close(websocket, code)
        logger.info("ws.closed", channel=channel, user_id=str(claims.user_id), code=code)
    finally:
        if session is not None:
            hub.sessions[claims.user_id].discard(session)
            if not hub.sessions[claims.user_id]:
                del hub.sessions[claims.user_id]
        if watching and hub.revocations is not None:
            await hub.revocations.unwatch(claims.user_id)
        hub.sockets.discard(websocket)
        hub.per_user[claims.user_id] -= 1
        if hub.per_user[claims.user_id] <= 0:
            del hub.per_user[claims.user_id]


async def _refuse(websocket: WebSocket, code: int, reason: str, channel: str, user_id: UUID | None = None) -> None:
    if code == BAD_TOKEN:
        logger.info("rt.auth_failed", reason=reason)
    logger.info("ws.refused", code=code, reason=reason, channel=channel, user_id=str(user_id) if user_id else None)
    await _safe_close(websocket, code)
