"""CrowdRaise real-time gateway: authenticated WebSockets fed by Redis Pub/Sub (PLAT-F15)."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
import redis.asyncio as aioredis
from fastapi import FastAPI
from fastapi.responses import JSONResponse

from app import room, service_jwt
from app.config import Settings
from app.core_client import CoreClient
from app.logging import configure_logging
from app.ws import Hub, Revocations, router


def create_app(settings: Settings | None = None, core_transport: httpx.AsyncBaseTransport | None = None) -> FastAPI:
    settings = settings or Settings()
    configure_logging(settings.log_level)
    service_jwt.configure(settings.service_jwt_keys, settings.service_jwt_active_kid)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.hub.revocations.start()
        yield
        await app.state.hub.close_all()  # 1001: going away
        await app.state.hub.revocations.stop()
        await app.state.core.aclose()
        await app.state.redis.aclose()

    app = FastAPI(
        title="CrowdRaise real-time gateway", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan
    )
    app.state.settings = settings
    app.state.hub = Hub()
    app.state.core = CoreClient(settings.core_internal_url, settings.core_timeout_s, core_transport)
    app.state.redis = aioredis.Redis.from_url(settings.redis_url, socket_connect_timeout=2)
    app.state.hub.revocations = Revocations(app.state.redis, app.state.hub)
    room.register()
    app.include_router(router)

    @app.get("/health/live")
    def health_live() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/health/ready")
    async def health_ready() -> JSONResponse:
        try:
            await app.state.redis.ping()
        except (aioredis.RedisError, OSError):
            return JSONResponse({"status": "unavailable", "checks": {"redis": "down"}}, status_code=503)
        return JSONResponse({"status": "ok", "checks": {"redis": "ok"}})

    return app
