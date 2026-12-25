"""Read-only S3 snapshot, preview, and asset reader using threadpool offloading (POC-F06)."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import boto3
from botocore.client import Config
from botocore.exceptions import BotoCoreError, ClientError

from app.config import Settings

ALLOWED_ASSET_TYPES = frozenset({"image/png", "image/jpeg"})


class SnapshotStore:
    """Async wrapper over boto3 S3 read-only operations (never blocks the event loop)."""

    def __init__(self, settings: Settings) -> None:
        self._bucket = settings.s3_bucket
        self._client = boto3.client(
            "s3",
            endpoint_url=settings.s3_endpoint_url or None,
            aws_access_key_id=settings.effective_s3_access_key or None,
            aws_secret_access_key=settings.effective_s3_secret_key or None,
            region_name=settings.s3_region,
            config=Config(
                signature_version="s3v4",
                s3={"addressing_style": "path"},
                connect_timeout=5,
                read_timeout=15,
                retries={"max_attempts": 2},
            ),
        )

    def _get_bytes_sync(self, key: str) -> tuple[bytes, str] | None:
        try:
            resp = self._client.get_object(Bucket=self._bucket, Key=key)
        except ClientError as exc:
            code = exc.response.get("Error", {}).get("Code")
            if code in {"404", "NoSuchKey", "NotFound"}:
                return None
            raise
        body = resp["Body"]
        try:
            data = bytes(body.read())
        finally:
            body.close()
        content_type = str(resp.get("ContentType") or "")
        return data, content_type

    async def get_json(self, key: str) -> dict[str, Any] | None:
        result = await asyncio.to_thread(self._get_bytes_sync, key)
        if result is None:
            return None
        raw, _ = result
        parsed: dict[str, Any] = json.loads(raw.decode("utf-8"))
        return parsed

    async def get_live_snapshot(self, poc_id: str) -> dict[str, Any] | None:
        return await self.get_json(f"poc-snapshots/{poc_id}/live.json")

    async def get_preview_snapshot(self, poc_id: str, ref: str) -> dict[str, Any] | None:
        return await self.get_json(f"poc-previews/{poc_id}/{ref}.json")

    async def get_upgrade_config(self, poc_id: str) -> dict[str, Any] | None:
        return await self.get_json(f"poc-snapshots/{poc_id}/upgrade.json")

    async def get_asset(self, poc_id: str, file_id: str) -> tuple[bytes, str] | None:
        result = await asyncio.to_thread(self._get_bytes_sync, f"poc-snapshots/{poc_id}/assets/{file_id}")
        if result is None:
            return None
        data, content_type = result
        if content_type not in ALLOWED_ASSET_TYPES:
            return None
        return data, content_type

    async def check_ready(self) -> bool:
        def _head() -> bool:
            try:
                self._client.head_bucket(Bucket=self._bucket)
                return True
            except (ClientError, BotoCoreError, OSError):
                return False

        return await asyncio.to_thread(_head)
