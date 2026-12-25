from typing import Literal, Self

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Default (long, chat, classify, degraded chat) models per vendor, used when a tier setting is empty.
PROVIDER_MODEL_DEFAULTS: dict[str, tuple[str, str, str, str]] = {
    "anthropic": ("claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5", "claude-haiku-5-5"),
    "groq": ("openai/gpt-oss-120b",) * 3 + ("openai/gpt-oss-20b",),
    "openai": ("gpt-6.3-astra", "gpt-6.1-terra", "gpt-6-luna", "gpt-6-luna"),
}


class Settings(BaseSettings):
    """AI service settings, read from the environment. No database settings: the service never talks to Core's DB."""

    model_config = SettingsConfigDict(env_file=None, extra="ignore")

    service_jwt_keys: str = Field(default="", repr=False)
    service_jwt_active_kid: str = ""
    ai_default_token_budget: int = Field(default=8000, gt=0)
    log_level: str = "INFO"

    # MCP sync (DASH-F04): where Core redeems grants, and the two read-only MCP servers.
    core_url: str = "http://localhost:8000"
    atlassian_mcp_url: str = "https://mcp.atlassian.com/v1/mcp"
    notion_mcp_url: str = "https://mcp.notion.com/mcp"

    # LLM gateway (PLAT-F14). Empty directories mean "next to the code" (repo layout) or /app/... inside the image.
    schemas_dir: str = ""
    prompts_dir: str = ""
    ai_llm_provider: Literal["anthropic", "groq", "openai"] = "anthropic"
    ai_model_tier_long: str = ""
    ai_model_tier_chat: str = ""
    ai_model_tier_classify: str = ""
    ai_model_degraded_chat: str = ""
    anthropic_api_key: str = Field(default="", repr=False)
    groq_api_key: str = Field(default="", repr=False)
    groq_reasoning_effort: Literal["low", "medium", "high"] = "low"
    openai_api_key: str = Field(default="", repr=False)
    openai_reasoning_effort: Literal["none", "low", "medium", "high"] = "low"
    provider_llm: str = ""
    provider_mode: str = "fake"

    # Vector store and embeddings (ADVS-F01). `memory://` is an in-process Chroma for tests.
    chroma_url: str = "http://chroma:8000"
    embedding_provider: str = "fake"
    embedding_dim: int = Field(default=1024, ge=8, le=4096)
    provider_embeddings: Literal["", "fake", "real"] = ""
    rag_chunk_tokens: int = Field(default=800, gt=0)
    rag_chunk_overlap: int = Field(default=100, ge=0)
    rag_top_k: int = Field(default=5, ge=1, le=20)
    rag_confidence_threshold: float = Field(default=0.75, ge=0, le=1)
    rag_web_results: int = Field(default=5, ge=1, le=20)
    rag_chunk_min_sim: float = Field(default=0.55, ge=0, le=1)
    web_search_provider: Literal["fake", "tavily"] = "fake"
    tavily_api_key: str = Field(default="", repr=False)

    @model_validator(mode="after")
    def chunk_overlap_fits(self) -> Self:
        if self.rag_chunk_overlap >= self.rag_chunk_tokens:
            raise ValueError("RAG_CHUNK_OVERLAP must be smaller than RAG_CHUNK_TOKENS")
        return self

    @model_validator(mode="after")
    def model_defaults(self) -> Self:
        defaults = PROVIDER_MODEL_DEFAULTS[self.ai_llm_provider]
        for field, default in zip(
            ("ai_model_tier_long", "ai_model_tier_chat", "ai_model_tier_classify", "ai_model_degraded_chat"),
            defaults,
            strict=True,
        ):
            if not getattr(self, field):
                setattr(self, field, default)
        return self
