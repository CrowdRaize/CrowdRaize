"""Data blocks for the model and the citations that go with them. `[n]` is the 1-based position in the list."""

from app.providers.web_search import WebResult
from app.rag.retrieval import Chunk

SNIPPET_CHARS = 240


def _snippet(text: str) -> str:
    return " ".join(text.split())[:SNIPPET_CHARS]


def build(chunks: list[Chunk], web: list[WebResult]) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """(data blocks, citations), chunks first. Neither carries a collection name or startup id."""
    blocks: list[dict[str, str]] = []
    citations: list[dict[str, str]] = []
    for chunk in chunks:
        number = len(citations) + 1
        blocks.append({"source": f"chunk.{number}", "content": chunk.text})
        key = chunk.metadata.get("source_key", "")
        citations.append(
            {
                "type": "chunk",
                "ref": f"{key}#{chunk.metadata.get('chunk_index', 0)}",
                "title": str(chunk.metadata.get("title", "")),
                "snippet": _snippet(chunk.text),
            }
        )
    for result in web:
        number = len(citations) + 1
        blocks.append({"source": f"web.{number}", "content": f"{result.title}\n{result.url}\n{result.content}"})
        citations.append(
            {
                "type": "web",
                "ref": result.url,
                "title": result.title,
                "url": result.url,
                "snippet": _snippet(result.content),
            }
        )
    return blocks, citations
