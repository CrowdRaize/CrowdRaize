# mypy: ignore-errors
# ruff: noqa: E501, S101
"""Runtime /custom/ reverse proxy tests (POC-T86)."""

from __future__ import annotations

import http.server
import json
import threading
from datetime import UTC, datetime, timedelta

import httpx

from app.config import Settings


async def test_poc_t86_custom_proxy_headers_limits_and_errors(
    cfg: Settings, runtime_client: httpx.AsyncClient, s3_client
) -> None:
    poc_id = "rt86aaaaaa"
    assert (await runtime_client.get("/rt86none00/custom/")).status_code == 404

    seen: dict[str, str] = {}

    class _Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            seen.clear()
            seen.update({k.lower(): v for k, v in self.headers.items()})
            if self.path == "/big":
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.end_headers()
                self.wfile.write(b"X" * (6 * 1024 * 1024))
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Set-Cookie", "upstream_secret=1")
            self.end_headers()
            self.wfile.write(b"<h1>Upgraded</h1>")

        def log_message(self, *args: object) -> None:
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        exp = (datetime.now(UTC) + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        s3_client.put_object(
            Bucket=cfg.s3_bucket,
            Key=f"poc-snapshots/{poc_id}/upgrade.json",
            Body=json.dumps({"upstream_url": f"http://127.0.0.1:{port}", "expires_at": exp}).encode(),
            ContentType="application/json",
        )

        r = await runtime_client.get(
            f"/{poc_id}/custom/", headers={"Cookie": "poc_sid=abc", "Authorization": "Bearer x"}
        )
        assert r.status_code == 200 and "Upgraded" in r.text
        assert "content-security-policy" in {k.lower() for k in r.headers}
        assert "cookie" not in seen and "authorization" not in seen
        assert "upstream_secret" not in (r.headers.get("set-cookie") or "")

        assert (await runtime_client.delete(f"/{poc_id}/custom/")).status_code == 405
        assert (await runtime_client.post(f"/{poc_id}/custom/", content=b"A" * (257 * 1024))).status_code == 413

        r_big = await runtime_client.get(f"/{poc_id}/custom/big")
        assert r_big.status_code == 502 and r_big.json()["error"]["code"] == "upstream_unavailable"
    finally:
        srv.shutdown()
