from typing import Any

from pydantic import BaseModel, Field

from app.gateway.prompting import SOURCE_PATTERN


class DataBlock(BaseModel):
    source: str = Field(pattern=SOURCE_PATTERN)
    content: str


class LLMRequest(BaseModel):
    task: str
    prompt_id: str
    prompt_version: str
    input: dict[str, Any] = Field(default_factory=dict)
    data_blocks: list[DataBlock] = Field(default_factory=list)
    model_override: str | None = None
    max_output_tokens: int | None = Field(default=None, gt=0)
    token_budget: int | None = Field(default=None, gt=0)


class StructuredRequest(LLMRequest):
    schema_id: str
