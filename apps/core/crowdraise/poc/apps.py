from __future__ import annotations

import copy
from typing import Any

from django.apps import AppConfig


def _fake_poc_spec_generate(request_json: dict[str, Any]) -> dict[str, Any] | None:
    inp = request_json.get("input")
    if isinstance(inp, dict) and isinstance(inp.get("template_default"), dict):
        default_spec: dict[str, Any] = copy.deepcopy(inp["template_default"])
        return default_spec
    return None


def _fake_poc_chat_patch(request_json: dict[str, Any]) -> dict[str, Any]:
    return {
        "patch": [{"op": "replace", "path": "/branding/tagline", "value": "Updated via AI chat"}],
        "summary": "Updated branding tagline.",
    }


def _fake_poc_upgrade_codegen(request_json: dict[str, Any]) -> dict[str, Any]:
    return {
        "files": [
            {
                "path": "main.py",
                "content": (
                    "from fastapi import FastAPI\n"
                    "app = FastAPI()\n"
                    "@app.get('/')\n"
                    "def index():\n"
                    "    return {'banner': 'Demo — not a real product', 'ok': True}\n"
                ),
            }
        ],
        "start_command": ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8080"],  # nosec B104 # noqa: S104 - container cmd
    }


def _fake_poc_fit_check(request_json: dict[str, Any]) -> dict[str, Any]:
    return {
        "score": 4,
        "notes": ["Strong alignment with startup identity and sample records."],
        "mismatched_paths": [],
    }


class PocConfig(AppConfig):
    name = "crowdraise.poc"
    label = "poc"
    verbose_name = "PoC Runtime & Studio"

    def ready(self) -> None:
        from crowdraise.platform.ai_client import FAKE_STRUCTURED_DEFAULTS
        from crowdraise.poc import checks, containers, expiry, qa, runtime_client, versions

        FAKE_STRUCTURED_DEFAULTS.setdefault("poc_spec_generate", _fake_poc_spec_generate)
        FAKE_STRUCTURED_DEFAULTS.setdefault("poc_chat_patch", _fake_poc_chat_patch)
        FAKE_STRUCTURED_DEFAULTS.setdefault("poc_upgrade_codegen", _fake_poc_upgrade_codegen)
        FAKE_STRUCTURED_DEFAULTS.setdefault("poc_fit_check", _fake_poc_fit_check)
        runtime_client.register_provider()
        containers.register_provider()
        checks.register_hooks()
        qa.register_poc_stage()

        def _recompute_expiry(poc: Any) -> None:
            expiry.recompute(poc)

        versions.register_expiry_recomputer(_recompute_expiry)
