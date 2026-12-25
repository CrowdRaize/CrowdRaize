# mypy: ignore-errors
# ruff: noqa: E501, S101
"""Runtime spec, security headers, rate-limit, DB guard, internal refresh, static & assets tests (POC-T53..54, T63..67)."""

from __future__ import annotations

import json
from pathlib import Path
from unittest import mock

import httpx
import jwt
import pytest
import redis
from app.security import csp_header
from redis.exceptions import RedisError

from app.config import Settings, assert_no_database_credentials
from app.main import create_app


async def test_poc_t53_spec_endpoint_cookies_cache_and_uniform_404(
    cfg: Settings, runtime_client: httpx.AsyncClient, publish_snapshot
) -> None:
    poc_id = publish_snapshot("rt53aaaaaa")
    r1 = await runtime_client.get(f"/api/{poc_id}/spec")
    assert r1.status_code == 200
    assert r1.json()["version"] == 1
    sc = r1.headers.get("set-cookie", "")
    assert (
        "poc_sid=" in sc
        and "HttpOnly" in sc
        and "Secure" in sc
        and "samesite=none" in sc.lower()
        and "Partitioned" in sc
    )

    # Second call served from Redis cache (even if S3 mocked unavailable)
    r2 = await runtime_client.get(f"/api/{poc_id}/spec")
    assert r2.status_code == 200 and r2.json()["poc_id"] == poc_id

    # Unknown, malformed, and unpublished ids give identical 404 poc_not_available
    bodies = []
    for bad in ("rt99999999", "UPPERCASE1", "short", "rt123456789"):
        rb = await runtime_client.get(f"/api/{bad}/spec")
        assert rb.status_code == 404
        j = rb.json()["error"]
        assert j["code"] == "poc_not_available"
        bodies.append((j["code"], j["message"]))
    assert len(set(bodies)) == 1

    # Dev cookie mode
    dev_cfg = Settings(poc_preview_signing_key=cfg.poc_preview_signing_key, poc_cookie_dev=True)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=create_app(dev_cfg)), base_url="http://testserver"
    ) as dev_c:
        rd = await dev_c.get(f"/api/{poc_id}/spec")
        sc_dev = rd.headers.get("set-cookie", "").lower()
        assert "poc_sid=" in sc_dev and "samesite=lax" in sc_dev and "secure" not in sc_dev


async def test_poc_t54_security_headers_and_csp_on_every_route(
    cfg: Settings, runtime_client: httpx.AsyncClient, publish_snapshot
) -> None:
    poc_id = publish_snapshot("rt54aaaaaa")
    expected_csp = csp_header(cfg)
    for method, path in [
        ("GET", f"/api/{poc_id}/spec"),
        ("GET", f"/api/{poc_id}/sandbox/listing"),
        ("GET", "/api/unknown000/spec"),
        ("GET", f"/{poc_id}"),
    ]:
        r = await runtime_client.request(method, path)
        assert r.headers.get("content-security-policy") == expected_csp
        assert r.headers.get("x-content-type-options") == "nosniff"
        assert "access-control-allow-origin" not in {k.lower() for k in r.headers}


async def test_poc_t63_rate_limit_121st_and_redis_outage(cfg: Settings, publish_snapshot) -> None:
    poc_id = publish_snapshot("rt63aaaaaa")
    low_rl = Settings(poc_preview_signing_key=cfg.poc_preview_signing_key, poc_rate_limit_per_min=5)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=create_app(low_rl)), base_url="https://testserver"
    ) as c:
        for _ in range(5):
            assert (await c.get(f"/api/{poc_id}/spec")).status_code == 200
        r_rl = await c.get(f"/api/{poc_id}/spec")
        assert r_rl.status_code == 429 and r_rl.json()["error"]["code"] == "rate_limited"
        assert int(r_rl.headers["retry-after"]) > 0

    # Redis outage -> sandbox returns 503 provider_unavailable
    app = create_app(cfg)
    with mock.patch("redis.asyncio.Redis.hgetall", side_effect=RedisError("down")):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://testserver") as c:
            r503 = await c.get(f"/api/{poc_id}/sandbox/listing")
            assert r503.status_code == 503 and r503.json()["error"]["code"] == "provider_unavailable"


def test_poc_t64_no_core_db_access_and_compose_clean(monkeypatch: pytest.MonkeyPatch) -> None:
    assert not any("database" in f or "postgres" in f for f in Settings.model_fields)
    monkeypatch.setenv("DATABASE_URL", "postgres://user:pass@localhost:5432/db")
    with pytest.raises(RuntimeError):
        assert_no_database_credentials()

    compose_text = Path(__file__).resolve().parents[3] / "infra" / "docker-compose.yml"
    section = compose_text.read_text(encoding="utf-8").split("poc-runtime:")[1].split("\n  ")[0]
    assert "DATABASE_URL" not in section and "POSTGRES" not in section


async def test_poc_t65_internal_refresh_jwt_auth_and_cache_invalidation(cfg: Settings, publish_snapshot) -> None:
    import base64
    import uuid

    raw_key = b"service-jwt-test-key-32-bytes!!!"
    b64_key = base64.b64encode(raw_key).decode("ascii")
    jwt_cfg = Settings(
        poc_preview_signing_key=cfg.poc_preview_signing_key,
        service_jwt_keys=json.dumps({"k1": b64_key}),
        service_jwt_active_kid="k1",
    )
    poc_id = publish_snapshot("rt65aaaaaa")
    rc = redis.Redis.from_url(cfg.redis_url, decode_responses=True)
    now = int(__import__("time").time())

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=create_app(jwt_cfg)), base_url="https://testserver"
    ) as c:
        assert (await c.post(f"/internal/snapshots/{poc_id}/refresh")).status_code == 401
        bad_aud = jwt.encode(
            {
                "iss": "core",
                "aud": "ai",
                "sub": "core",
                "iat": now,
                "exp": now + 60,
                "jti": str(uuid.uuid4()),
                "rid": "r1",
            },
            raw_key,
            algorithm="HS256",
            headers={"kid": "k1"},
        )
        assert (
            await c.post(f"/internal/snapshots/{poc_id}/refresh", headers={"Authorization": f"Bearer {bad_aud}"})
        ).status_code == 401

        assert (await c.get(f"/api/{poc_id}/spec")).status_code == 200
        assert rc.exists(f"poc:{poc_id}:snapshot") == 1

        good_tok = jwt.encode(
            {
                "iss": "core",
                "aud": "poc-runtime",
                "sub": "core",
                "iat": now,
                "exp": now + 60,
                "jti": str(uuid.uuid4()),
                "rid": "r2",
            },
            raw_key,
            algorithm="HS256",
            headers={"kid": "k1"},
        )
        r_ok = await c.post(f"/internal/snapshots/{poc_id}/refresh", headers={"Authorization": f"Bearer {good_tok}"})
        assert r_ok.status_code == 204
        assert rc.exists(f"poc:{poc_id}:snapshot") == 0


async def test_poc_t66_static_frontend_missing_vs_built_and_traversal(cfg: Settings, tmp_path: Path) -> None:
    no_dist = Settings(poc_preview_signing_key=cfg.poc_preview_signing_key, poc_web_dist_dir="")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=create_app(no_dist)), base_url="https://testserver"
    ) as c:
        r503 = await c.get("/rt66aaaaaa")
        assert r503.status_code == 503 and "content-security-policy" in {k.lower() for k in r503.headers}

    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<html><body>PoC SPA</body></html>", encoding="utf-8")
    (tmp_path / "assets" / "app.js").write_text("console.log(1);", encoding="utf-8")

    with_dist = Settings(poc_preview_signing_key=cfg.poc_preview_signing_key, poc_web_dist_dir=str(tmp_path))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=create_app(with_dist)), base_url="https://testserver"
    ) as c:
        assert (await c.get("/rt66aaaaaa")).status_code == 200
        assert (await c.get("/rt66aaaaaa/listings/1")).status_code == 200
        assert (await c.get("/assets/app.js")).status_code == 200
        assert (await c.get("/assets/../../etc/passwd")).status_code == 404


async def test_poc_t67_assets_listed_only_and_image_type_enforced(
    cfg: Settings, runtime_client: httpx.AsyncClient, s3_client, publish_snapshot
) -> None:
    fid_ok = "11111111-1111-1111-1111-111111111111"
    fid_unlisted = "22222222-2222-2222-2222-222222222222"
    fid_badmime = "33333333-3333-3333-3333-333333333333"
    poc_id = publish_snapshot("rt67aaaaaa", assets=[fid_ok, fid_badmime])

    s3_client.put_object(
        Bucket=cfg.s3_bucket,
        Key=f"poc-snapshots/{poc_id}/assets/{fid_ok}",
        Body=b"\x89PNG\r\n",
        ContentType="image/png",
    )
    s3_client.put_object(
        Bucket=cfg.s3_bucket,
        Key=f"poc-snapshots/{poc_id}/assets/{fid_unlisted}",
        Body=b"\x89PNG\r\n",
        ContentType="image/png",
    )
    s3_client.put_object(
        Bucket=cfg.s3_bucket,
        Key=f"poc-snapshots/{poc_id}/assets/{fid_badmime}",
        Body=b"<script>",
        ContentType="text/html",
    )

    r_ok = await runtime_client.get(f"/api/{poc_id}/assets/{fid_ok}")
    assert r_ok.status_code == 200 and r_ok.headers.get("x-content-type-options") == "nosniff"
    assert (await runtime_client.get(f"/api/{poc_id}/assets/{fid_unlisted}")).status_code == 404
    assert (await runtime_client.get(f"/api/{poc_id}/assets/{fid_badmime}")).status_code == 404
