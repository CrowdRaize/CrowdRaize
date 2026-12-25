"""Token windows for indexing (ADVS-F02). The tokenizer is a length proxy, not tied to the embedding model."""

from functools import lru_cache

import tiktoken


@lru_cache
def _encoding() -> tiktoken.Encoding:
    return tiktoken.get_encoding("cl100k_base")


def chunk_text(text: str, *, tokens: int = 800, overlap: int = 100) -> list[str]:
    ids = _encoding().encode(text, disallowed_special=())
    chunks: list[str] = []
    for start in range(0, len(ids), tokens - overlap):
        chunk = _encoding().decode(ids[start : start + tokens])
        if chunk.strip():
            chunks.append(chunk)
        if start + tokens >= len(ids):
            break
    return chunks
