"""Configuration for apps/poc-runtime (POC-F06).

This service NEVER holds database credentials, Django, or Core secrets.
"""

from __future__ import annotations

import base64
import os

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


def assert_no_database_credentials() -> None:
    """Fail closed at startup if DATABASE_URL is present in the runtime environment."""
    if os.environ.get("DATABASE_URL", "").strip():
        raise RuntimeError("poc-runtime must not be given database credentials")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=None, extra="ignore")

    poc_base_url: str = "https://poc.crowdraise.app"
    web_origin: str = "http://localhost:5173"
    redis_url: str = "redis://localhost:6379/0"

    s3_endpoint_url: str = ""
    s3_bucket: str = "crowdraise-dev"
    s3_region: str = "us-east-1"
    poc_runtime_s3_access_key: str = Field(default="", repr=False)
    poc_runtime_s3_secret_key: str = Field(default="", repr=False)
    s3_access_key: str = Field(default="", repr=False)
    s3_secret_key: str = Field(default="", repr=False)

    poc_preview_signing_key: str = Field(default="", repr=False)
    service_jwt_keys: str = Field(default="", repr=False)
    service_jwt_active_kid: str = ""

    poc_image_host_allowlist: str = "images.unsplash.com,images.pexels.com"
    poc_web_dist_dir: str = ""
    poc_cookie_dev: bool = False
    poc_rate_limit_per_min: int = Field(default=120, gt=0)
    poc_sandbox_ttl_s: int = Field(default=86400, gt=0)
    poc_sandbox_max_changes: int = Field(default=500, gt=0)
    trust_proxy: bool = False
    log_level: str = "INFO"

    @property
    def effective_s3_access_key(self) -> str:
        return self.poc_runtime_s3_access_key or self.s3_access_key

    @property
    def effective_s3_secret_key(self) -> str:
        return self.poc_runtime_s3_secret_key or self.s3_secret_key

    @property
    def image_hosts(self) -> list[str]:
        return [h.strip().lower() for h in self.poc_image_host_allowlist.split(",") if h.strip()]

    def preview_signing_key_bytes(self) -> bytes | None:
        raw = self.poc_preview_signing_key.strip()
        if not raw:
            return None
        try:
            decoded = base64.b64decode(raw, validate=True)
        except ValueError:
            raise ValueError("POC_PREVIEW_SIGNING_KEY must be valid base64.") from None
        if len(decoded) != 32:
            raise ValueError("POC_PREVIEW_SIGNING_KEY must decode to exactly 32 bytes.")
        return decoded
