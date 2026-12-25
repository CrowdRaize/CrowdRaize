"""`search` is the only web function other code calls; it never raises (ADVS-F03)."""

import structlog

from app.config import Settings
from app.providers.web_search import WebResult, get_web_search

logger = structlog.get_logger(__name__)


def search(query: str, max_results: int | None = None, *, settings: Settings | None = None) -> list[WebResult]:
    try:
        settings = settings or Settings()
        return get_web_search(settings).search(query, max_results or settings.rag_web_results)
    except Exception as exc:  # a failed search means "no web answer", never a failed question
        logger.warning("rag.web_failed", error=type(exc).__name__)
        return []
