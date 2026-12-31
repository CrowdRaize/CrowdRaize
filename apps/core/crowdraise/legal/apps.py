import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from django.apps import AppConfig
from django.conf import settings


def schema_path(name: str) -> Path:
    return Path(settings.SCHEMAS_DIR) / "legal" / f"{name}.v1.json"


class LegalConfig(AppConfig):
    name = "crowdraise.legal"

    def ready(self) -> None:
        from crowdraise.files import storage
        from crowdraise.legal.documents import can_read
        from crowdraise.platform.ai_client import FAKE_STRUCTURED_DEFAULTS

        storage.register_access_rule("contract_pdf", can_read)
        storage.register_access_rule("signed_contract", can_read)

        def example(schema: str) -> Callable[[dict[str, Any]], dict[str, Any]]:
            def answer(_request: dict[str, Any]) -> dict[str, Any]:
                found: dict[str, Any] = json.loads(schema_path(schema).read_text(encoding="utf-8"))["examples"][0]
                return found

            return answer

        # The fake AI answers these tasks with their schema's first example instead of `{}`.
        for task in ("legal_risk", "contract_review", "legal_briefing"):
            FAKE_STRUCTURED_DEFAULTS[task] = example(task)

        def free_text(request: dict[str, Any]) -> dict[str, Any]:
            wanted = next(row["content"] for row in request["data_blocks"] if row["source"] == "wanted_texts")
            return {"values": [{"key": key, "text": "Text written by the fake AI."} for key in json.loads(wanted)]}

        FAKE_STRUCTURED_DEFAULTS["contract_free_text"] = free_text
