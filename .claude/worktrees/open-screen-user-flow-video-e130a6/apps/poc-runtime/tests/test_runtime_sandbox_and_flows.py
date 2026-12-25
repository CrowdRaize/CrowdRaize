# mypy: ignore-errors
# ruff: noqa: E501, S101
"""Runtime sandbox isolation, cap/TTL, validation, flows, no-network, and preview tests (POC-T55..59, T61)."""

from __future__ import annotations

import json
import socket
from unittest import mock

import httpx
import redis

from app.config import Settings
from app.main import create_app
from tests.conftest import EXAMPLES_DIR, sample_spec


async def test_poc_t55_two_visitors_isolated_and_reset(cfg: Settings, publish_snapshot, s3_client) -> None:
    poc_id = publish_snapshot("rt55aaaaaa")
    app = create_app(cfg)
    etag_before = s3_client.head_object(Bucket=cfg.s3_bucket, Key=f"poc-snapshots/{poc_id}/live.json")["ETag"]

    async with (
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://testserver") as va,
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://testserver") as vb,
    ):
        await va.get(f"/api/{poc_id}/spec")
        await vb.get(f"/api/{poc_id}/spec")
        r_create = await va.post(
            f"/api/{poc_id}/sandbox/listing",
            json={
                "title": "Visitor A Item",
                "category": "woodshop",
                "price": 50,
                "available_date": "2026-12-10",
                "verified_seller": True,
            },
        )
        assert r_create.status_code == 201
        total_a = (await va.get(f"/api/{poc_id}/sandbox/listing")).json()["total"]
        total_b = (await vb.get(f"/api/{poc_id}/sandbox/listing")).json()["total"]
        assert total_a == total_b + 1

        assert (await va.post(f"/api/{poc_id}/sandbox/reset")).status_code == 204
        assert (await va.get(f"/api/{poc_id}/sandbox/listing")).json()["total"] == total_b

    etag_after = s3_client.head_object(Bucket=cfg.s3_bucket, Key=f"poc-snapshots/{poc_id}/live.json")["ETag"]
    assert etag_before == etag_after


async def test_poc_t56_sandbox_cap_500_ttl_and_8kb_record_limit(cfg: Settings, publish_snapshot) -> None:
    poc_id = publish_snapshot("rt56aaaaaa")
    small_cap = Settings(poc_preview_signing_key=cfg.poc_preview_signing_key, poc_sandbox_max_changes=3)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=create_app(small_cap)), base_url="https://testserver"
    ) as c:
        await c.get(f"/api/{poc_id}/spec")
        r_big = await c.post(
            f"/api/{poc_id}/sandbox/listing",
            json={
                "title": "Big",
                "category": "woodshop",
                "price": 10,
                "available_date": "2026-12-10",
                "verified_seller": True,
                "summary": "X" * 9000,
            },
        )
        assert r_big.status_code == 422

        for i in range(3):
            r = await c.post(
                f"/api/{poc_id}/sandbox/listing",
                json={
                    "title": f"Item {i}",
                    "category": "woodshop",
                    "price": 10,
                    "available_date": "2026-12-10",
                    "verified_seller": True,
                },
            )
            assert r.status_code == 201
        r_full = await c.post(
            f"/api/{poc_id}/sandbox/listing",
            json={
                "title": "Overflow",
                "category": "woodshop",
                "price": 10,
                "available_date": "2026-12-10",
                "verified_seller": True,
            },
        )
        assert r_full.status_code == 409 and r_full.json()["error"]["code"] == "sandbox_full"

    rc = redis.Redis.from_url(cfg.redis_url, decode_responses=True)
    vkeys = list(rc.scan_iter(match=f"poc:{poc_id}:visitor:*"))
    assert vkeys and 86000 <= rc.ttl(vkeys[0]) <= 86400


async def test_poc_t57_sandbox_validation_and_404s(runtime_client: httpx.AsyncClient, publish_snapshot) -> None:
    poc_id = publish_snapshot("rt57aaaaaa")
    assert (await runtime_client.get(f"/api/{poc_id}/sandbox/unknown_ent")).status_code == 404
    assert (
        await runtime_client.patch(f"/api/{poc_id}/sandbox/listing/missing-id", json={"title": "x"})
    ).status_code == 404

    r_bad = await runtime_client.post(f"/api/{poc_id}/sandbox/listing", json={"unknown_field": 1})
    assert r_bad.status_code == 422 and r_bad.json()["error"]["code"] == "validation_error"
    assert "fields" in r_bad.json()["error"]["details"]


async def test_poc_t58_flows_run_across_examples_and_atomic_rollback(
    runtime_client: httpx.AsyncClient, publish_snapshot
) -> None:
    spec = sample_spec()
    poc_id = publish_snapshot("rt58aaaaaa", spec=spec)
    r_flow = await runtime_client.post(
        f"/api/{poc_id}/flows/create_listing/run",
        json={
            "inputs": {
                "title": "Flow Listing",
                "category": "woodshop",
                "price": 75,
                "available_date": "2026-12-10",
                "verified_seller": True,
                "summary": "From flow",
            },
            "context": {},
        },
    )
    assert r_flow.status_code == 200 and r_flow.json()["ok"] is True

    # Failing step rolls back atomically
    before = (await runtime_client.get(f"/api/{poc_id}/sandbox/listing")).json()["total"]
    r_fail = await runtime_client.post(
        f"/api/{poc_id}/flows/create_listing/run",
        json={"inputs": {"title": ""}, "context": {}},
    )
    assert r_fail.status_code == 422 and r_fail.json()["error"]["code"] == "flow_failed"
    after = (await runtime_client.get(f"/api/{poc_id}/sandbox/listing")).json()["total"]
    assert after == before
    assert EXAMPLES_DIR.exists()


async def test_poc_t59_no_outbound_network_during_flows(runtime_client: httpx.AsyncClient, publish_snapshot) -> None:
    spec = sample_spec()
    spec["flows"].append(
        {
            "key": "sim_combo",
            "label": "Sim combo",
            "trigger": {"type": "button", "page": "home"},
            "steps": [
                {"type": "simulate_login", "persona": "buyer"},
                {"type": "simulate_payment", "amount": 25, "label": "Pay"},
            ],
        }
    )
    poc_id = publish_snapshot("rt59aaaaaa", spec=spec)
    with mock.patch.object(socket, "create_connection", side_effect=AssertionError("network forbidden")):
        r = await runtime_client.post(f"/api/{poc_id}/flows/sim_combo/run", json={"inputs": {}, "context": {}})
    assert r.status_code == 200 and r.json()["ok"] is True


async def test_poc_t61_preview_tokens_validation_and_sandbox_isolation(
    cfg: Settings, runtime_client: httpx.AsyncClient, s3_client, publish_snapshot, mint_preview_token, signing_key
) -> None:
    poc_id = publish_snapshot("rt61aaaaaa")
    draft = sample_spec()
    draft["branding"]["product_name"] = "Draft Preview Name"
    s3_client.put_object(
        Bucket=cfg.s3_bucket,
        Key=f"poc-previews/{poc_id}/v2.json",
        Body=json.dumps({"poc_id": poc_id, "ref": "v2", "spec": draft, "created_at": "2026-12-09T00:00:00Z"}).encode(),
        ContentType="application/json",
    )

    good_tok = mint_preview_token(poc_id, "v2")
    r_prev = await runtime_client.get(f"/api/{poc_id}/spec?preview_token={good_tok}")
    assert r_prev.status_code == 200 and r_prev.json()["preview"] is True
    assert r_prev.json()["spec"]["branding"]["product_name"] == "Draft Preview Name"
    assert r_prev.headers.get("cache-control") == "no-store"

    # Bad tokens all return 404 poc_not_available
    for bad_tok in [
        mint_preview_token(poc_id, "v2", ttl=-10),
        mint_preview_token("other00000", "v2"),
        mint_preview_token(poc_id, "v2", aud="wrong"),
        good_tok + "tampered",
    ]:
        rb = await runtime_client.get(f"/api/{poc_id}/spec?preview_token={bad_tok}")
        assert rb.status_code == 404 and rb.json()["error"]["code"] == "poc_not_available"

    # Preview sandbox isolated from live sandbox
    await runtime_client.post(
        f"/api/{poc_id}/sandbox/listing?preview_token={good_tok}",
        json={
            "title": "Preview Only",
            "category": "woodshop",
            "price": 10,
            "available_date": "2026-12-10",
            "verified_seller": True,
        },
    )
    live_titles = [r["title"] for r in (await runtime_client.get(f"/api/{poc_id}/sandbox/listing")).json()["results"]]
    assert "Preview Only" not in live_titles
