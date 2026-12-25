"""FastAPI application for CrowdRaise's shared PoC runtime (POC-F06)."""

from __future__ import annotations

import json
import re
import secrets
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import jwt
import redis.asyncio as aioredis
import structlog
from fastapi import FastAPI, Query, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from pydantic import BaseModel, Field
from redis.exceptions import RedisError

from app import service_jwt
from app.config import Settings, assert_no_database_credentials
from app.errors import ApiError, install_error_handlers
from app.logging import configure_logging
from app.sandbox import (
    FIELD_PERSONA,
    MAX_RECORD_BYTES,
    BufferedRedisSandboxState,
    RecordTooLargeError,
    SandboxFullError,
    count_changed_records,
    merge_entity_records,
    record_field,
    record_view_if_due,
    serialized_record_bytes,
    snapshot_cache_key,
    upgrade_cache_key,
    visitor_hash_key,
)
from app.security import SecurityHeadersMiddleware
from app.storage import SnapshotStore
from poc_spec import FlowNotFoundError, coerce_and_validate_record, run_flow

logger = structlog.get_logger(__name__)

POC_ID_RE = re.compile(r"^[a-z0-9]{10}$")
SID_RE = re.compile(r"^[0-9a-f]{32}$")
FILE_ID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
SNAPSHOT_CACHE_TTL_S = 300
PREVIEW_SANDBOX_TTL_S = 3600
PREVIEW_AUDIENCE = "poc-preview"
PREVIEW_MAX_LIFETIME_S = 600
PREVIEW_LEEWAY_S = 10
NOT_AVAILABLE_MESSAGE = "This demo is not available."


def _not_available() -> ApiError:
    return ApiError("poc_not_available", NOT_AVAILABLE_MESSAGE, 404)


def _validate_poc_id(poc_id: str) -> str:
    if not POC_ID_RE.fullmatch(poc_id):
        raise _not_available()
    return poc_id


def _client_ip(request: Request, settings: Settings) -> str:
    if settings.trust_proxy:
        xff = request.headers.get("X-Forwarded-For", "")
        if xff:
            return xff.split(",")[0].strip() or "unknown"
    return request.client.host if request.client else "unknown"


def _resolve_sid(request: Request) -> tuple[str, bool]:
    existing = request.cookies.get("poc_sid", "")
    if SID_RE.fullmatch(existing):
        return existing, False
    return secrets.token_hex(16), True


def _attach_sid_cookie(response: Response, sid: str, is_new: bool, settings: Settings) -> None:
    if not is_new:
        return
    if settings.poc_cookie_dev:
        response.headers.append("Set-Cookie", f"poc_sid={sid}; Path=/; HttpOnly; SameSite=Lax")
    else:
        response.headers.append("Set-Cookie", f"poc_sid={sid}; Path=/; HttpOnly; Secure; SameSite=None; Partitioned")


def _verify_preview_token(token: str, poc_id: str, settings: Settings) -> str:
    key = settings.preview_signing_key_bytes()
    if key is None:
        raise _not_available()
    try:
        header = jwt.get_unverified_header(token)
        if header.get("alg") != "HS256":
            raise _not_available()
        payload = jwt.decode(
            token,
            key,
            algorithms=["HS256"],
            audience=PREVIEW_AUDIENCE,
            leeway=PREVIEW_LEEWAY_S,
            options={"require": ["poc", "ref", "sub", "iat", "exp", "aud"]},
        )
    except jwt.PyJWTError:
        raise _not_available() from None
    if payload.get("poc") != poc_id or payload.get("aud") != PREVIEW_AUDIENCE:
        raise _not_available()
    iat = payload.get("iat")
    exp = payload.get("exp")
    if not isinstance(iat, int) or not isinstance(exp, int) or exp <= iat or (exp - iat) > PREVIEW_MAX_LIFETIME_S:
        raise _not_available()
    ref = payload.get("ref")
    if not isinstance(ref, str) or not re.fullmatch(r"^[a-z0-9_-]{1,64}$", ref):
        raise _not_available()
    return ref


async def _enforce_rate_limit(request: Request, redis_client: Any, settings: Settings) -> None:
    ip = _client_ip(request, settings)
    minute = int(time.time()) // 60
    rkey = f"poc:rl:{ip}:{minute}"
    try:
        count = await redis_client.incr(rkey)
        if count == 1:
            await redis_client.expire(rkey, 70)
    except RedisError:
        # Rate limiter degrades cleanly if Redis is down; sandbox endpoints handle Redis outage separately.
        return
    if int(count) > settings.poc_rate_limit_per_min:
        retry_after = max(1, 60 - (int(time.time()) % 60))
        raise ApiError(
            "rate_limited",
            "Too many requests.",
            429,
            {"retry_after": retry_after},
            headers={"Retry-After": str(retry_after)},
        )


async def _load_snapshot(
    poc_id: str,
    preview_token: str | None,
    *,
    redis_client: Any,
    store: SnapshotStore,
    settings: Settings,
) -> tuple[dict[str, Any], str | None]:
    """Return `(snapshot_dict, preview_ref_or_none)`."""
    _validate_poc_id(poc_id)
    if preview_token is not None:
        ref = _verify_preview_token(preview_token, poc_id, settings)
        preview = await store.get_preview_snapshot(poc_id, ref)
        if preview is None or not isinstance(preview.get("spec"), dict):
            raise _not_available()
        return preview, ref

    cache_key = snapshot_cache_key(poc_id)
    try:
        cached = await redis_client.get(cache_key)
        if cached:
            loaded: dict[str, Any] = json.loads(cached)
            return loaded, None
    except RedisError:
        pass

    snapshot = await store.get_live_snapshot(poc_id)
    if snapshot is None or not isinstance(snapshot.get("spec"), dict):
        raise _not_available()

    try:
        await redis_client.set(cache_key, json.dumps(snapshot, separators=(",", ":")), ex=SNAPSHOT_CACHE_TTL_S)
    except RedisError:
        pass
    return snapshot, None


def _entity_def(spec: dict[str, Any], entity: str) -> dict[str, Any]:
    for ent in spec.get("entities", []):
        if isinstance(ent, dict) and ent.get("key") == entity:
            return ent
    raise ApiError("not_found", "Not found.", 404)


def _sandbox_ttl(preview_ref: str | None, settings: Settings) -> int:
    return PREVIEW_SANDBOX_TTL_S if preview_ref else settings.poc_sandbox_ttl_s


class PersonaUpdateBody(BaseModel):
    persona: str = Field(min_length=1, max_length=64)


class FlowRunBody(BaseModel):
    inputs: dict[str, Any] = Field(default_factory=dict)
    context: dict[str, Any] = Field(default_factory=dict)


def create_app(settings: Settings | None = None) -> FastAPI:
    assert_no_database_credentials()
    cfg = settings or Settings()
    configure_logging(cfg.log_level)

    if cfg.service_jwt_keys and cfg.service_jwt_active_kid:
        service_jwt.configure(cfg.service_jwt_keys, cfg.service_jwt_active_kid)

    redis_client: Any = aioredis.from_url(cfg.redis_url, decode_responses=True)
    store = SnapshotStore(cfg)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            await redis_client.aclose()

    app = FastAPI(title="CrowdRaise PoC Runtime", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.settings = cfg
    app.state.redis = redis_client
    app.state.store = store

    app.add_middleware(SecurityHeadersMiddleware, settings=cfg)
    install_error_handlers(app)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/health/ready")
    async def health_ready() -> JSONResponse:
        redis_ok = False
        try:
            redis_ok = bool(await redis_client.ping())
        except Exception:
            redis_ok = False
        s3_ok = await store.check_ready()
        if redis_ok and s3_ok:
            return JSONResponse({"status": "ok", "redis": "ok", "s3": "ok"}, status_code=200)
        return JSONResponse(
            {"status": "unavailable", "redis": "ok" if redis_ok else "error", "s3": "ok" if s3_ok else "error"},
            status_code=503,
        )

    @app.post("/internal/snapshots/{poc_id}/refresh", status_code=204)
    async def internal_refresh(poc_id: str, request: Request) -> Response:
        scheme, _, token = request.headers.get("Authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not token.strip():
            raise ApiError("unauthenticated", "Authentication required.", 401)
        try:
            service_jwt.verify(token.strip(), "poc-runtime", {"core"})
        except service_jwt.InvalidServiceToken:
            raise ApiError("unauthenticated", "Authentication required.", 401) from None
        _validate_poc_id(poc_id)
        try:
            await redis_client.delete(snapshot_cache_key(poc_id), upgrade_cache_key(poc_id))
        except RedisError:
            raise ApiError("provider_unavailable", "Redis is unavailable.", 503) from None
        return Response(status_code=204)

    @app.get("/api/{poc_id}/spec")
    async def get_spec(
        poc_id: str,
        request: Request,
        preview_token: str | None = Query(default=None),
    ) -> JSONResponse:
        await _enforce_rate_limit(request, redis_client, cfg)
        sid, is_new = _resolve_sid(request)
        snapshot, preview_ref = await _load_snapshot(
            poc_id, preview_token, redis_client=redis_client, store=store, settings=cfg
        )
        if preview_ref is not None:
            body: dict[str, Any] = {
                "poc_id": poc_id,
                "version": snapshot.get("version"),
                "published_at": snapshot.get("published_at"),
                "spec": snapshot["spec"],
                "ai_generated": True,
                "preview": True,
            }
            resp = JSONResponse(body, status_code=200, headers={"Cache-Control": "no-store"})
        else:
            await record_view_if_due(redis_client, poc_id, sid, cfg.poc_sandbox_ttl_s)
            body = {
                "poc_id": poc_id,
                "version": snapshot.get("version"),
                "published_at": snapshot.get("published_at"),
                "spec": snapshot["spec"],
                "ai_generated": True,
            }
            resp = JSONResponse(body, status_code=200)
        _attach_sid_cookie(resp, sid, is_new, cfg)
        return resp

    @app.get("/api/{poc_id}/sandbox/state")
    async def sandbox_state(
        poc_id: str,
        request: Request,
        preview_token: str | None = Query(default=None),
    ) -> JSONResponse:
        await _enforce_rate_limit(request, redis_client, cfg)
        sid, is_new = _resolve_sid(request)
        _, preview_ref = await _load_snapshot(
            poc_id, preview_token, redis_client=redis_client, store=store, settings=cfg
        )
        vkey = visitor_hash_key(poc_id, sid, preview_ref=preview_ref)
        try:
            overlay = await redis_client.hgetall(vkey)
        except RedisError:
            raise ApiError("provider_unavailable", "Sandbox storage is temporarily unavailable.", 503) from None
        resp = JSONResponse(
            {
                "persona": overlay.get(FIELD_PERSONA) or None,
                "changed_records": count_changed_records(overlay),
                "max_changed_records": cfg.poc_sandbox_max_changes,
            },
            status_code=200,
        )
        _attach_sid_cookie(resp, sid, is_new, cfg)
        return resp

    @app.put("/api/{poc_id}/sandbox/persona")
    async def sandbox_persona(
        poc_id: str,
        body: PersonaUpdateBody,
        request: Request,
        preview_token: str | None = Query(default=None),
    ) -> JSONResponse:
        await _enforce_rate_limit(request, redis_client, cfg)
        sid, is_new = _resolve_sid(request)
        snapshot, preview_ref = await _load_snapshot(
            poc_id, preview_token, redis_client=redis_client, store=store, settings=cfg
        )
        spec = snapshot["spec"]
        valid_personas = {str(p.get("key")) for p in spec.get("personas", []) if isinstance(p, dict)}
        if body.persona not in valid_personas:
            raise ApiError(
                "validation_error",
                "Invalid input.",
                422,
                {"fields": {"persona": [f"Unknown persona '{body.persona}'."]}},
            )
        vkey = visitor_hash_key(poc_id, sid, preview_ref=preview_ref)
        ttl_s = _sandbox_ttl(preview_ref, cfg)
        try:
            pipe = redis_client.pipeline(transaction=True)
            pipe.hset(vkey, FIELD_PERSONA, body.persona)
            pipe.expire(vkey, ttl_s)
            await pipe.execute()
        except RedisError:
            raise ApiError("provider_unavailable", "Sandbox storage is temporarily unavailable.", 503) from None
        resp = JSONResponse({"persona": body.persona}, status_code=200)
        _attach_sid_cookie(resp, sid, is_new, cfg)
        return resp

    @app.post("/api/{poc_id}/sandbox/reset", status_code=204)
    async def sandbox_reset(
        poc_id: str,
        request: Request,
        preview_token: str | None = Query(default=None),
    ) -> Response:
        await _enforce_rate_limit(request, redis_client, cfg)
        sid, is_new = _resolve_sid(request)
        _, preview_ref = await _load_snapshot(
            poc_id, preview_token, redis_client=redis_client, store=store, settings=cfg
        )
        vkey = visitor_hash_key(poc_id, sid, preview_ref=preview_ref)
        try:
            await redis_client.delete(vkey)
        except RedisError:
            raise ApiError("provider_unavailable", "Sandbox storage is temporarily unavailable.", 503) from None
        resp = Response(status_code=204)
        _attach_sid_cookie(resp, sid, is_new, cfg)
        return resp

    @app.get("/api/{poc_id}/sandbox/{entity}")
    async def sandbox_list(
        poc_id: str,
        entity: str,
        request: Request,
        preview_token: str | None = Query(default=None),
    ) -> JSONResponse:
        await _enforce_rate_limit(request, redis_client, cfg)
        sid, is_new = _resolve_sid(request)
        snapshot, preview_ref = await _load_snapshot(
            poc_id, preview_token, redis_client=redis_client, store=store, settings=cfg
        )
        spec = snapshot["spec"]
        _entity_def(spec, entity)
        vkey = visitor_hash_key(poc_id, sid, preview_ref=preview_ref)
        try:
            overlay = await redis_client.hgetall(vkey)
        except RedisError:
            raise ApiError("provider_unavailable", "Sandbox storage is temporarily unavailable.", 503) from None
        sample_list = spec.get("sample_data", {}).get(entity, [])
        merged = merge_entity_records(sample_list if isinstance(sample_list, list) else [], overlay, entity)
        resp = JSONResponse({"results": merged, "total": len(merged)}, status_code=200)
        _attach_sid_cookie(resp, sid, is_new, cfg)
        return resp

    @app.post("/api/{poc_id}/sandbox/{entity}", status_code=201)
    async def sandbox_create(
        poc_id: str,
        entity: str,
        request: Request,
        preview_token: str | None = Query(default=None),
    ) -> JSONResponse:
        await _enforce_rate_limit(request, redis_client, cfg)
        sid, is_new = _resolve_sid(request)
        snapshot, preview_ref = await _load_snapshot(
            poc_id, preview_token, redis_client=redis_client, store=store, settings=cfg
        )
        spec = snapshot["spec"]
        ent_def = _entity_def(spec, entity)

        try:
            raw_body = await request.json()
        except ValueError:
            raise ApiError(
                "validation_error", "Invalid JSON body.", 422, {"fields": {"non_field_errors": ["Invalid JSON."]}}
            ) from None
        if not isinstance(raw_body, dict):
            raise ApiError(
                "validation_error",
                "Body must be a JSON object.",
                422,
                {"fields": {"non_field_errors": ["Expected object."]}},
            )

        vkey = visitor_hash_key(poc_id, sid, preview_ref=preview_ref)
        try:
            overlay = await redis_client.hgetall(vkey)
        except RedisError:
            raise ApiError("provider_unavailable", "Sandbox storage is temporarily unavailable.", 503) from None

        if count_changed_records(overlay) >= cfg.poc_sandbox_max_changes:
            raise ApiError(
                "sandbox_full",
                "Sandbox change limit reached. Reset the demo to continue.",
                409,
                {"max": cfg.poc_sandbox_max_changes},
            )

        existing_by_entity = {
            str(e["key"]): merge_entity_records(
                spec.get("sample_data", {}).get(str(e["key"]), []), overlay, str(e["key"])
            )
            for e in spec.get("entities", [])
            if isinstance(e, dict) and "key" in e
        }
        coerced, field_errors = coerce_and_validate_record(
            ent_def, raw_body, existing_records_by_entity=existing_by_entity, partial=False
        )
        if field_errors:
            raise ApiError("validation_error", "Invalid input.", 422, {"fields": field_errors})

        state = BufferedRedisSandboxState(spec.get("sample_data", {}), overlay, max_changes=cfg.poc_sandbox_max_changes)
        try:
            created = state.create(entity, coerced)
        except SandboxFullError:
            raise ApiError(
                "sandbox_full",
                "Sandbox change limit reached. Reset the demo to continue.",
                409,
                {"max": cfg.poc_sandbox_max_changes},
            ) from None
        except RecordTooLargeError:
            raise ApiError(
                "validation_error",
                "Record exceeds 8 KB size limit.",
                422,
                {"fields": {"non_field_errors": ["Record exceeds 8 KB."]}},
            ) from None

        ttl_s = _sandbox_ttl(preview_ref, cfg)
        try:
            pipe = redis_client.pipeline(transaction=True)
            for fk, fv in state.pending_sets.items():
                pipe.hset(vkey, fk, fv)
            pipe.expire(vkey, ttl_s)
            await pipe.execute()
        except RedisError:
            raise ApiError("provider_unavailable", "Sandbox storage is temporarily unavailable.", 503) from None

        resp = JSONResponse(created, status_code=201)
        _attach_sid_cookie(resp, sid, is_new, cfg)
        return resp

    @app.patch("/api/{poc_id}/sandbox/{entity}/{record_id}")
    async def sandbox_update(
        poc_id: str,
        entity: str,
        record_id: str,
        request: Request,
        preview_token: str | None = Query(default=None),
    ) -> JSONResponse:
        await _enforce_rate_limit(request, redis_client, cfg)
        sid, is_new = _resolve_sid(request)
        snapshot, preview_ref = await _load_snapshot(
            poc_id, preview_token, redis_client=redis_client, store=store, settings=cfg
        )
        spec = snapshot["spec"]
        ent_def = _entity_def(spec, entity)

        try:
            raw_body = await request.json()
        except ValueError:
            raise ApiError(
                "validation_error", "Invalid JSON body.", 422, {"fields": {"non_field_errors": ["Invalid JSON."]}}
            ) from None
        if not isinstance(raw_body, dict):
            raise ApiError(
                "validation_error",
                "Body must be a JSON object.",
                422,
                {"fields": {"non_field_errors": ["Expected object."]}},
            )

        vkey = visitor_hash_key(poc_id, sid, preview_ref=preview_ref)
        try:
            overlay = await redis_client.hgetall(vkey)
        except RedisError:
            raise ApiError("provider_unavailable", "Sandbox storage is temporarily unavailable.", 503) from None

        existing_by_entity = {
            str(e["key"]): merge_entity_records(
                spec.get("sample_data", {}).get(str(e["key"]), []), overlay, str(e["key"])
            )
            for e in spec.get("entities", [])
            if isinstance(e, dict) and "key" in e
        }
        target = next((r for r in existing_by_entity.get(entity, []) if r.get("id") == record_id), None)
        if target is None:
            raise ApiError("not_found", "Not found.", 404)

        fkey = record_field(entity, record_id)
        if fkey not in overlay and count_changed_records(overlay) >= cfg.poc_sandbox_max_changes:
            raise ApiError(
                "sandbox_full",
                "Sandbox change limit reached. Reset the demo to continue.",
                409,
                {"max": cfg.poc_sandbox_max_changes},
            )

        coerced, field_errors = coerce_and_validate_record(
            ent_def, raw_body, existing_records_by_entity=existing_by_entity, partial=True
        )
        if field_errors:
            raise ApiError("validation_error", "Invalid input.", 422, {"fields": field_errors})

        updated = {**target, **coerced, "id": record_id}
        encoded = serialized_record_bytes(updated)
        if len(encoded) > MAX_RECORD_BYTES:
            raise ApiError(
                "validation_error",
                "Record exceeds 8 KB size limit.",
                422,
                {"fields": {"non_field_errors": ["Record exceeds 8 KB."]}},
            )

        ttl_s = _sandbox_ttl(preview_ref, cfg)
        try:
            pipe = redis_client.pipeline(transaction=True)
            pipe.hset(vkey, fkey, encoded.decode("utf-8"))
            pipe.expire(vkey, ttl_s)
            await pipe.execute()
        except RedisError:
            raise ApiError("provider_unavailable", "Sandbox storage is temporarily unavailable.", 503) from None

        resp = JSONResponse(updated, status_code=200)
        _attach_sid_cookie(resp, sid, is_new, cfg)
        return resp

    @app.post("/api/{poc_id}/flows/{flow_key}/run")
    async def flow_run(
        poc_id: str,
        flow_key: str,
        body: FlowRunBody,
        request: Request,
        preview_token: str | None = Query(default=None),
    ) -> JSONResponse:
        await _enforce_rate_limit(request, redis_client, cfg)
        sid, is_new = _resolve_sid(request)
        snapshot, preview_ref = await _load_snapshot(
            poc_id, preview_token, redis_client=redis_client, store=store, settings=cfg
        )
        spec = snapshot["spec"]
        vkey = visitor_hash_key(poc_id, sid, preview_ref=preview_ref)
        try:
            overlay = await redis_client.hgetall(vkey)
        except RedisError:
            raise ApiError("provider_unavailable", "Sandbox storage is temporarily unavailable.", 503) from None

        state = BufferedRedisSandboxState(spec.get("sample_data", {}), overlay, max_changes=cfg.poc_sandbox_max_changes)
        try:
            result = run_flow(spec, flow_key, state, inputs=body.inputs, context=body.context)
        except FlowNotFoundError:
            raise ApiError("not_found", "Not found.", 404) from None
        except SandboxFullError:
            raise ApiError(
                "sandbox_full",
                "Sandbox change limit reached. Reset the demo to continue.",
                409,
                {"max": cfg.poc_sandbox_max_changes},
            ) from None
        except RecordTooLargeError:
            raise ApiError(
                "validation_error",
                "Record exceeds 8 KB size limit.",
                422,
                {"fields": {"non_field_errors": ["Record exceeds 8 KB."]}},
            ) from None

        if not result.ok:
            raise ApiError("flow_failed", "Flow execution failed.", 422, result.error or {})

        if state.pending_sets:
            ttl_s = _sandbox_ttl(preview_ref, cfg)
            try:
                pipe = redis_client.pipeline(transaction=True)
                for fk, fv in state.pending_sets.items():
                    pipe.hset(vkey, fk, fv)
                pipe.expire(vkey, ttl_s)
                await pipe.execute()
            except RedisError:
                raise ApiError("provider_unavailable", "Sandbox storage is temporarily unavailable.", 503) from None

        resp = JSONResponse({"ok": True, "effects": result.effects, "persona": state.persona}, status_code=200)
        _attach_sid_cookie(resp, sid, is_new, cfg)
        return resp

    @app.get("/api/{poc_id}/assets/{file_id}")
    async def get_asset(poc_id: str, file_id: str, request: Request) -> Response:
        await _enforce_rate_limit(request, redis_client, cfg)
        _validate_poc_id(poc_id)
        if not FILE_ID_RE.fullmatch(file_id):
            raise ApiError("not_found", "Not found.", 404)
        snapshot, _ = await _load_snapshot(poc_id, None, redis_client=redis_client, store=store, settings=cfg)
        declared_assets = snapshot.get("assets") or []
        if file_id not in declared_assets:
            raise ApiError("not_found", "Not found.", 404)
        asset = await store.get_asset(poc_id, file_id)
        if asset is None:
            raise ApiError("not_found", "Not found.", 404)
        data, content_type = asset
        return Response(
            content=data,
            media_type=content_type,
            headers={"Cache-Control": "public, max-age=300"},
        )

    @app.get("/assets/{asset_path:path}")
    async def serve_static_asset(asset_path: str) -> Response:
        if not cfg.poc_web_dist_dir:
            raise ApiError("not_found", "Not found.", 404)
        assets_root = (Path(cfg.poc_web_dist_dir) / "assets").resolve()
        candidate = (assets_root / asset_path).resolve()
        if not assets_root.is_dir() or not candidate.is_relative_to(assets_root) or not candidate.is_file():
            raise ApiError("not_found", "Not found.", 404)
        return FileResponse(candidate)

    def _serve_frontend_index(poc_id: str) -> Response:
        _validate_poc_id(poc_id)
        if cfg.poc_web_dist_dir:
            index_file = (Path(cfg.poc_web_dist_dir) / "index.html").resolve()
            if index_file.is_file():
                return FileResponse(index_file, media_type="text/html")
        return HTMLResponse(
            "<!doctype html><html><head><title>CrowdRaise PoC</title></head>"
            "<body><h1>PoC web app not built</h1></body></html>",
            status_code=503,
        )

    @app.get("/{poc_id}")
    async def frontend_root(poc_id: str) -> Response:
        return _serve_frontend_index(poc_id)

    _PROXY_METHODS = ("GET", "POST", "PATCH")
    _PROXY_ALL_METHODS = ["GET", "POST", "PATCH", "PUT", "DELETE", "HEAD", "OPTIONS"]
    _HOP_BY_HOP = frozenset(
        {
            "connection",
            "keep-alive",
            "proxy-authenticate",
            "proxy-authorization",
            "te",
            "trailers",
            "transfer-encoding",
            "upgrade",
            "host",
            "content-length",
            "cookie",
            "authorization",
            "set-cookie",
        }
    )
    _UPGRADE_CACHE_TTL_S = 60
    _PROXY_MAX_REQ_BYTES = 256 * 1024
    _PROXY_MAX_RESP_BYTES = 5 * 1024 * 1024
    _PROXY_TIMEOUT_S = 30.0

    async def _load_upgrade_config(poc_id: str) -> dict[str, Any]:
        _validate_poc_id(poc_id)
        cache_key = upgrade_cache_key(poc_id)
        raw_cfg: dict[str, Any] | None = None
        try:
            cached = await redis_client.get(cache_key)
            if cached == "__NONE__":
                raise ApiError("poc_not_available", "This demo is not available.", 404)
            if cached:
                raw_cfg = json.loads(cached)
        except ApiError:
            raise
        except Exception:
            raw_cfg = None

        if raw_cfg is None:
            raw_cfg = await store.get_upgrade_config(poc_id)
            try:
                if raw_cfg is None:
                    await redis_client.set(cache_key, "__NONE__", ex=_UPGRADE_CACHE_TTL_S)
                else:
                    await redis_client.set(cache_key, json.dumps(raw_cfg), ex=_UPGRADE_CACHE_TTL_S)
            except RedisError:
                pass
            if raw_cfg is None:
                raise ApiError("poc_not_available", "This demo is not available.", 404)

        upstream_url = str(raw_cfg.get("upstream_url") or "").strip()
        expires_raw = str(raw_cfg.get("expires_at") or "").strip()
        if not upstream_url:
            raise ApiError("poc_not_available", "This demo is not available.", 404)
        if expires_raw:
            try:
                exp_dt = datetime.fromisoformat(expires_raw.replace("Z", "+00:00"))
                if exp_dt <= datetime.now(UTC):
                    raise ApiError("poc_not_available", "This demo is not available.", 404)
            except ValueError:
                pass
        return raw_cfg

    async def _proxy_custom(poc_id: str, subpath: str, request: Request) -> Response:
        await _enforce_rate_limit(request, redis_client, cfg)
        if request.method.upper() not in _PROXY_METHODS:
            raise ApiError("method_not_allowed", f"Method {request.method} is not allowed.", 405)

        upgrade_cfg = await _load_upgrade_config(poc_id)
        sid, is_new = _resolve_sid(request)
        await record_view_if_due(redis_client, poc_id, sid, cfg.poc_sandbox_ttl_s)

        req_body = await request.body()
        if len(req_body) > _PROXY_MAX_REQ_BYTES:
            raise ApiError("payload_too_large", "Request body exceeds 256 KB limit.", 413)

        fwd_headers = {k: v for k, v in request.headers.items() if k.lower() not in _HOP_BY_HOP}
        base_upstream = str(upgrade_cfg["upstream_url"]).rstrip("/")
        clean_sub = subpath.lstrip("/")
        target_url = f"{base_upstream}/{clean_sub}" if clean_sub else f"{base_upstream}/"
        if request.url.query:
            target_url = f"{target_url}?{request.url.query}"

        try:
            async with httpx.AsyncClient(timeout=_PROXY_TIMEOUT_S, follow_redirects=False) as client:
                async with client.stream(
                    request.method.upper(),
                    target_url,
                    headers=fwd_headers,
                    content=req_body,
                ) as upstream_resp:
                    chunks: list[bytes] = []
                    total = 0
                    async for chunk in upstream_resp.aiter_bytes():
                        total += len(chunk)
                        if total > _PROXY_MAX_RESP_BYTES:
                            raise ApiError(
                                "upstream_unavailable",
                                "Upstream response exceeded 5 MB limit.",
                                502,
                            )
                        chunks.append(chunk)
                    out_headers = {k: v for k, v in upstream_resp.headers.items() if k.lower() not in _HOP_BY_HOP}
                    content_type = upstream_resp.headers.get("content-type")
                    resp = Response(
                        content=b"".join(chunks),
                        status_code=upstream_resp.status_code,
                        headers=out_headers,
                        media_type=content_type,
                    )
                    _attach_sid_cookie(resp, sid, is_new, cfg)
                    return resp
        except ApiError:
            raise
        except httpx.HTTPError as exc:
            logger.warning("poc.custom_proxy_error", poc_id=poc_id, error=str(exc))
            raise ApiError("upstream_unavailable", "Upgrade demo container is unavailable.", 502) from None

    @app.api_route("/{poc_id}/custom", methods=_PROXY_ALL_METHODS)
    async def custom_root(poc_id: str, request: Request) -> Response:
        return await _proxy_custom(poc_id, "", request)

    @app.api_route("/{poc_id}/custom/{subpath:path}", methods=_PROXY_ALL_METHODS)
    async def custom_subpath(poc_id: str, subpath: str, request: Request) -> Response:
        return await _proxy_custom(poc_id, subpath, request)

    @app.get("/{poc_id}/{subpath:path}")
    async def frontend_subpath(poc_id: str, subpath: str) -> Response:
        return _serve_frontend_index(poc_id)

    return app
