"""Shared fixtures for the platform tests."""

import os
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
from django.conf import settings

AI_DIR = Path(__file__).resolve().parents[4] / "ai"


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@pytest.fixture
def live_ai_service() -> Iterator[str]:
    """The real AI app under uvicorn on a random port, using its own virtualenv and the key ring Core uses."""
    python = AI_DIR / ".venv" / "bin" / "python"
    if not python.exists():
        pytest.fail(f"AI virtualenv missing: run 'uv sync' in {AI_DIR} first")
    port = _free_port()
    env = {
        **os.environ,
        "SERVICE_JWT_KEYS": settings.SERVICE_JWT_KEYS_RAW,
        "SERVICE_JWT_ACTIVE_KID": settings.SERVICE_JWT_ACTIVE_KID_RAW,
        "LOG_LEVEL": "WARNING",
    }
    process = subprocess.Popen(  # noqa: S603
        [
            str(python),
            "-m",
            "uvicorn",
            "--factory",
            "app.main:create_app",
            "--port",
            str(port),
            "--log-level",
            "warning",
        ],
        cwd=AI_DIR,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    base = f"http://127.0.0.1:{port}"
    try:
        for _ in range(100):
            try:
                if httpx.get(f"{base}/health/live", timeout=1).status_code == 200:
                    break
            except httpx.HTTPError:
                time.sleep(0.1)
        else:
            pytest.fail("the AI service did not start")
        yield base
    finally:
        process.terminate()
        process.wait(timeout=10)
        if sys.platform != "win32":
            assert process.returncode is not None
