"""Embedding provider slot (ADVS-F01). No real provider is chosen yet (Q-1); add one class and one `ADAPTERS` line."""

import hashlib
import math
import re
from collections.abc import Callable
from functools import lru_cache
from typing import Protocol

from app.config import Settings
from app.errors import ApiError

MAX_BATCH = 128
_TOKEN = re.compile(r"[a-z0-9]+")


class EmbeddingProvider(Protocol):
    name: str
    dim: int

    def embed(self, texts: list[str]) -> list[list[float]]: ...


class FakeEmbeddingProvider:
    """Deterministic, offline signed hashing of words and word pairs; unrelated texts have cosine near 0."""

    name = "fake"

    def __init__(self, dim: int) -> None:
        self.dim = dim

    def embed(self, texts: list[str]) -> list[list[float]]:
        if len(texts) > MAX_BATCH:
            raise ValueError(f"at most {MAX_BATCH} texts per call")
        return [self._vector(text) for text in texts]

    def _vector(self, text: str) -> list[float]:
        tokens = _TOKEN.findall(text.lower())
        vector = [0.0] * self.dim
        for token in tokens:
            self._add(vector, token, 1.0)
        for first, second in zip(tokens, tokens[1:], strict=False):
            self._add(vector, f"{first} {second}", 0.5)
        norm = math.sqrt(sum(value * value for value in vector))
        if not norm:
            vector[int.from_bytes(hashlib.sha256(b"<empty>").digest(), "big") % self.dim] = 1.0
            return vector
        return [value / norm for value in vector]

    def _add(self, vector: list[float], token: str, weight: float) -> None:
        value = int.from_bytes(hashlib.sha256(token.encode()).digest()[:8], "big")
        vector[value % self.dim] += -weight if value >> 63 else weight


ADAPTERS: dict[str, Callable[[int], EmbeddingProvider]] = {"fake": FakeEmbeddingProvider}


def adapter_name(settings: Settings) -> str:
    if (settings.provider_embeddings or settings.provider_mode) == "fake":
        return "fake"
    return settings.embedding_provider


@lru_cache
def _build(name: str, dim: int) -> EmbeddingProvider:
    factory = ADAPTERS.get(name)
    if factory is None:
        raise ApiError("provider_not_configured", "The embedding provider is not configured.", 503)
    return factory(dim)


def get_embedder(settings: Settings | None = None) -> EmbeddingProvider:
    settings = settings or Settings()
    return _build(adapter_name(settings), settings.embedding_dim)
