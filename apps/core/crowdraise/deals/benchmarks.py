"""Market benchmarks for the deal agent (NEGO-F07): stage and industry norms from the knowledge base, then the web.

The question is built only from the stage, the industry and the term label, so one answer is shared by every deal and
nothing about a deal, its terms, its positions or its users can leak. A failure of the AI service or ADVS never raises:
the caller gets `source "none"`.
"""

import time
from datetime import UTC, datetime
from typing import Any

import structlog
from django.conf import settings
from django.core.cache import cache

from crowdraise.deals.terms import TERM_SPECS
from crowdraise.platform import providers

logger = structlog.get_logger(__name__)

BENCHMARK_TERMS = ("pre_money_valuation", "equity_pct", "valuation_cap", "discount_pct", "liquidation_preference")
MAX_UNCACHED = 5
TOTAL_TIMEOUT_S = 20.0
FAILURE_TTL_S = 300
QUESTION = (
    "What are typical {label} for {stage} stage {industry} startups in the United States? "
    "Answer in at most two sentences and say if no reliable figure exists."
)


def _key(stage: str, industry: str, term_key: str) -> str:
    return f"deals:bench:{stage}:{industry}:{term_key}"


def _none(retrieved_at: str | None = None) -> dict[str, Any]:
    return {
        "summary": "",
        "source": "none",
        "confidence": 0.0,
        "citations": [],
        "retrieved_at": retrieved_at or datetime.now(UTC).isoformat().replace("+00:00", "Z"),
    }


def cached(stage: str | None, industry: str | None, term_key: str) -> dict[str, Any] | None:
    """The cached benchmark, or None. Never calls the AI service."""
    if not stage or not industry or term_key not in BENCHMARK_TERMS:
        return None
    try:
        value = cache.get(_key(stage, industry, term_key))
    except Exception:
        return None
    return value if isinstance(value, dict) else None


def _fetch(stage: str, industry: str, term_key: str, deadline: float) -> tuple[dict[str, Any], bool]:
    """Ask ADVS once. Returns `(benchmark, ok)`; `ok` False means the failure should be cached only briefly."""
    question = QUESTION.format(label=TERM_SPECS[term_key].label.lower(), stage=stage, industry=industry)
    text: list[str] = []
    meta: dict[str, Any] = {}
    try:
        client = providers.get("llm")
        for event in client.stream(
            "/v1/rag/answer",
            {"collections": ["kb_global"], "question": question, "history": [], "mode": "benchmark", "threshold": 0.5},
            task="deal_benchmark",
        ):
            if time.monotonic() > deadline:
                return _none(), False
            name = event.get("event")
            if name == "token":
                text.append(str(event.get("text", "")))
            elif name == "meta":
                meta = event
            elif name == "done":
                break
    except Exception as exc:  # AI or ADVS outage, timeout, bad stream: negotiation must go on
        logger.warning("deals.benchmark_failed", error=type(exc).__name__)
        return _none(), False
    route = meta.get("route")
    summary = "".join(text).strip()
    if route not in ("kb", "web") or not summary:
        return _none(), True
    citations = [
        {k: c[k] for k in ("title", "url") if k in c} for c in meta.get("citations", []) if isinstance(c, dict)
    ]
    return {
        "summary": summary,
        "source": route,
        "confidence": float(meta.get("confidence") or 0.0),
        "citations": citations,
        "retrieved_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
    }, True


def lookup(stage: str | None, industry: str | None, term_keys: list[str]) -> dict[str, dict[str, Any]]:
    """Benchmarks for the benchmarkable keys in `term_keys` (cache first, at most 5 AI lookups, 20 s overall)."""
    result: dict[str, dict[str, Any]] = {}
    deadline = time.monotonic() + TOTAL_TIMEOUT_S
    fetched = 0
    ttl = int(getattr(settings, "NEGO_BENCHMARK_TTL_HOURS", 24)) * 3600
    for term_key in term_keys:
        if term_key not in BENCHMARK_TERMS or term_key in result:
            continue
        if not stage or not industry:
            result[term_key] = _none()
            continue
        hit = cached(stage, industry, term_key)
        if hit is not None:
            result[term_key] = hit
            continue
        if fetched >= MAX_UNCACHED or time.monotonic() > deadline:
            result[term_key] = _none()
            continue
        fetched += 1
        benchmark, ok = _fetch(stage, industry, term_key, deadline)
        result[term_key] = benchmark
        try:
            cache.set(_key(stage, industry, term_key), benchmark, ttl if ok else FAILURE_TTL_S)
        except Exception:
            logger.warning("deals.benchmark_cache_unavailable")
    return result
