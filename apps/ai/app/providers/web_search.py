"""Web search providers (ADVS-F03): Tavily, and a scripted fake."""

import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Protocol

import httpx
import pybreaker

from app.config import Settings
from app.errors import ApiError

TAVILY_URL = "https://api.tavily.com/search"
TIMEOUT_S = 10.0
MAX_QUERY = 400
MAX_CONTENT = 1500
MAX_TITLE = 200


@dataclass(frozen=True)
class WebResult:
    title: str
    url: str
    content: str
    score: float


class WebSearchProvider(Protocol):
    def search(self, query: str, max_results: int) -> list[WebResult]: ...


class TavilyWebSearch:
    def __init__(self, api_key: str, transport: httpx.BaseTransport | None = None) -> None:
        self._http = httpx.Client(
            timeout=TIMEOUT_S, headers={"Authorization": f"Bearer {api_key}"}, transport=transport
        )
        self._breaker = pybreaker.CircuitBreaker(fail_max=5, reset_timeout=30, name="web_search")

    def search(self, query: str, max_results: int) -> list[WebResult]:
        body: Any = self._breaker.call(self._post, query[:MAX_QUERY], max_results)
        results: list[WebResult] = []
        seen: set[str] = set()
        for item in body.get("results", []):
            url = str(item.get("url", ""))
            if not url.startswith(("http://", "https://")) or url in seen:
                continue
            seen.add(url)
            results.append(
                WebResult(
                    title=str(item.get("title") or url)[:MAX_TITLE],
                    url=url,
                    content=str(item.get("content") or "")[:MAX_CONTENT],
                    score=float(item.get("score") or 0.0),
                )
            )
        return results[:max_results]

    def _post(self, query: str, max_results: int) -> Any:
        response = self._http.post(
            TAVILY_URL,
            json={"query": query, "max_results": max_results, "search_depth": "basic", "include_answer": False},
        )
        response.raise_for_status()
        return response.json()


class FakeWebSearch:
    """`script(match, results)` with a substring or compiled regex; the first match wins, otherwise nothing."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, int]] = []
        self._scripts: list[tuple[str | re.Pattern[str], list[WebResult]]] = []

    def script(self, match: str | re.Pattern[str], results: list[WebResult]) -> None:
        self._scripts.append((match, results))

    def search(self, query: str, max_results: int) -> list[WebResult]:
        self.calls.append((query, max_results))
        for match, results in self._scripts:
            found = match in query if isinstance(match, str) else match.search(query)
            if found:
                return results[:max_results]
        return []


@lru_cache
def _build(name: str, api_key: str) -> WebSearchProvider:
    if name == "fake":
        return FakeWebSearch()
    if not api_key:
        raise ApiError("provider_not_configured", "Web search is not configured.", 503)
    return TavilyWebSearch(api_key)


def get_web_search(settings: Settings | None = None) -> WebSearchProvider:
    settings = settings or Settings()
    name = "fake" if settings.provider_mode == "fake" else settings.web_search_provider
    return _build(name, settings.tavily_api_key if name != "fake" else "")
