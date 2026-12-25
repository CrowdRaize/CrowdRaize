"""Task registry (`packages/schemas/ai/tasks.v1.json`), schema lookup and model selection."""

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import jsonschema

from app.config import Settings
from app.errors import ApiError

TASKS_FILE = "ai/tasks.v1.json"
TASKS_SCHEMA_FILE = "ai/tasks.schema.json"
_SCHEMA_ID = re.compile(r"^[a-z0-9_]+(/[a-z0-9_]+)*(\.[a-z0-9_]+)*$")
_PROMPT_ID = re.compile(r"^[a-z0-9_]{1,64}$")
_PROMPT_VERSION = re.compile(r"^[A-Za-z0-9_.-]{1,32}$")
_TIER_FIELDS = {"long": "ai_model_tier_long", "chat": "ai_model_tier_chat", "classify": "ai_model_tier_classify"}


@dataclass(frozen=True)
class Task:
    name: str
    tier: str
    budget_class: str
    advisory_scope: str | None
    max_output_tokens: int
    streaming: bool


def _first_existing(*candidates: Path) -> Path:
    for candidate in candidates:
        if candidate.is_dir():
            return candidate
    return candidates[0]


def resolve_schemas_dir(settings: Settings) -> Path:
    if settings.schemas_dir:
        return Path(settings.schemas_dir)
    here = Path(__file__).resolve()
    return _first_existing(here.parents[4] / "packages" / "schemas", Path("/app/schemas"))


def resolve_prompts_dir(settings: Settings) -> Path:
    return Path(settings.prompts_dir) if settings.prompts_dir else Path(__file__).resolve().parents[2] / "prompts"


class Registry:
    """Loaded and validated once at startup; a malformed registry stops the service from starting."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.schemas_dir = resolve_schemas_dir(settings).resolve()
        self.prompts_dir = resolve_prompts_dir(settings).resolve()
        raw = json.loads((self.schemas_dir / TASKS_FILE).read_text())
        schema = json.loads((self.schemas_dir / TASKS_SCHEMA_FILE).read_text())
        jsonschema.Draft202012Validator(schema).validate(raw)
        self.tasks = {name: Task(name=name, **spec) for name, spec in raw.items()}

    def task(self, name: str) -> Task:
        try:
            return self.tasks[name]
        except KeyError:
            raise ApiError("unknown_task", "Unknown task.", 400, {"task": name}) from None

    @property
    def allowed_models(self) -> set[str]:
        return {getattr(self.settings, field) for field in _TIER_FIELDS.values()} | {
            self.settings.ai_model_degraded_chat
        }

    def model_for(self, task: Task, override: str | None) -> str:
        if override is not None:
            if override not in self.allowed_models:
                raise ApiError("model_not_allowed", "That model is not allowed.", 400, {"model": override})
            return override
        from_env = os.environ.get(f"AI_MODEL_{task.name.upper()}")
        if from_env:
            return from_env
        return str(getattr(self.settings, _TIER_FIELDS[task.tier]))

    def schema(self, schema_id: str) -> dict[str, Any]:
        """The JSON Schema in `packages/schemas/<schema_id>.json`, or 400 `unknown_schema`."""
        unknown = ApiError("unknown_schema", "Unknown schema.", 400, {"schema_id": schema_id})
        if not _SCHEMA_ID.fullmatch(schema_id):
            raise unknown
        path = (self.schemas_dir / f"{schema_id}.json").resolve()
        if not path.is_relative_to(self.schemas_dir) or not path.is_file():
            raise unknown
        loaded: dict[str, Any] = json.loads(path.read_text())
        return loaded

    def prompt_path(self, prompt_id: str, version: str) -> Path:
        unknown = ApiError(
            "unknown_prompt", "Unknown prompt.", 400, {"prompt_id": prompt_id, "prompt_version": version}
        )
        if not _PROMPT_ID.fullmatch(prompt_id) or not _PROMPT_VERSION.fullmatch(version):
            raise unknown
        path = (self.prompts_dir / prompt_id / f"{version}.md").resolve()
        if not path.is_relative_to(self.prompts_dir) or not path.is_file():
            raise unknown
        return path
