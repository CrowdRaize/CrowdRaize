# mypy: ignore-errors
# ruff: noqa: S101
"""Shared fixtures for apps/poc-runtime tests using real Compose Redis 8 and MinIO."""

from __future__ import annotations

import base64
import json
import os
import time
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

import boto3
import httpx
import jwt
import pytest
import redis
from botocore.client import Config

from app.config import Settings
from app.main import create_app

EXAMPLES_DIR = Path(__file__).resolve().parents[3] / "apps" / "core" / "crowdraise" / "poc" / "examples"


def sample_spec() -> dict[str, Any]:
    return json.loads((EXAMPLES_DIR / "marketplace" / "marketplace_01_craftbench.json").read_text(encoding="utf-8"))


@pytest.fixture
def signing_key() -> tuple[str, bytes]:
    raw = b"poc-test-signing-key-32-bytes!!!"
    return base64.b64encode(raw).decode("ascii"), raw


@pytest.fixture
def cfg(signing_key: tuple[str, bytes]) -> Settings:
    b64_key, _ = signing_key
    service_priv = os.environ.get("SERVICE_JWT_TEST_KEY", "")
    # Use Settings from env (Redis & MinIO from Compose) with deterministic preview signing key
    s = Settings(
        poc_preview_signing_key=b64_key,
        poc_cookie_dev=False,
        poc_rate_limit_per_min=120,
    )
    if not s.service_jwt_keys and service_priv:
        s = Settings(
            poc_preview_signing_key=b64_key,
            service_jwt_keys=service_priv,
            poc_cookie_dev=False,
        )
    return s


@pytest.fixture(autouse=True)
def _clean_redis_and_s3(cfg: Settings) -> Iterator[None]:
    rc = redis.Redis.from_url(cfg.redis_url, decode_responses=True)
    for pattern in ("poc:*",):
        keys = list(rc.scan_iter(match=pattern))
        if keys:
            rc.delete(*keys)

    s3 = boto3.client(
        "s3",
        endpoint_url=cfg.s3_endpoint_url or None,
        aws_access_key_id=cfg.effective_s3_access_key or None,
        aws_secret_access_key=cfg.effective_s3_secret_key or None,
        region_name=cfg.s3_region,
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
    )

    def _purge_s3() -> None:
        for prefix in ("poc-snapshots/rt", "poc-previews/rt"):
            resp = s3.list_objects_v2(Bucket=cfg.s3_bucket, Prefix=prefix)
            contents = resp.get("Contents") or []
            if contents:
                s3.delete_objects(
                    Bucket=cfg.s3_bucket,
                    Delete={"Objects": [{"Key": o["Key"]} for o in contents], "Quiet": True},
                )

    _purge_s3()
    yield
    for pattern in ("poc:*",):
        keys = list(rc.scan_iter(match=pattern))
        if keys:
            rc.delete(*keys)
    _purge_s3()


@pytest.fixture
def s3_client(cfg: Settings) -> Any:
    return boto3.client(
        "s3",
        endpoint_url=cfg.s3_endpoint_url or None,
        aws_access_key_id=cfg.effective_s3_access_key or None,
        aws_secret_access_key=cfg.effective_s3_secret_key or None,
        region_name=cfg.s3_region,
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
    )


@pytest.fixture
def publish_snapshot(cfg: Settings, s3_client: Any) -> Any:
    def _pub(
        poc_id: str = "rt12345678",
        *,
        spec: dict[str, Any] | None = None,
        version: int = 1,
        assets: list[str] | None = None,
    ) -> str:
        payload = {
            "poc_id": poc_id,
            "version": version,
            "published_at": "2026-12-09T00:00:00Z",
            "spec": spec or sample_spec(),
            "assets": assets or [],
        }
        s3_client.put_object(
            Bucket=cfg.s3_bucket,
            Key=f"poc-snapshots/{poc_id}/live.json",
            Body=json.dumps(payload).encode("utf-8"),
            ContentType="application/json",
        )
        return poc_id

    return _pub


@pytest.fixture
def mint_preview_token(signing_key: tuple[str, bytes]) -> Any:
    _, raw_key = signing_key

    def _mint(
        poc_id: str = "rt12345678",
        ref: str = "v1",
        *,
        ttl: int = 300,
        aud: str = "poc-preview",
    ) -> str:
        now = int(time.time())
        return str(
            jwt.encode(
                {"poc": poc_id, "ref": ref, "sub": "user-1", "iat": now, "exp": now + ttl, "aud": aud},
                raw_key,
                algorithm="HS256",
            )
        )

    return _mint


@pytest.fixture
async def runtime_client(cfg: Settings) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(cfg)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="https://testserver") as client:
        yield client
