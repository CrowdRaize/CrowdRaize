"""`GuardedProvider`: every public method of an adapter runs under a circuit breaker and is timed and logged."""

import functools
import math
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pybreaker
import structlog

from crowdraise.platform.errors import DomainError
from crowdraise.platform.providers.errors import ProviderError, ProviderUnavailable

logger = structlog.get_logger(__name__)

FAIL_MAX = 5
RESET_TIMEOUT_S = 30

# Only these count as provider failures. A `DomainError` (card declined, ...) is a business answer, not an outage.
FAILURES: tuple[type[BaseException], ...] = (ProviderError, TimeoutError, httpx.HTTPError, ConnectionError)


def new_breaker(name: str) -> pybreaker.CircuitBreaker:
    return pybreaker.CircuitBreaker(
        fail_max=FAIL_MAX,
        reset_timeout=RESET_TIMEOUT_S,
        exclude=[lambda exc: not isinstance(exc, FAILURES)],
        name=name,
    )


def retry_after(breaker: pybreaker.CircuitBreaker) -> int:
    opened_at = breaker._state_storage.opened_at
    if opened_at is None:
        return RESET_TIMEOUT_S
    remaining = (opened_at + timedelta(seconds=RESET_TIMEOUT_S) - datetime.now(UTC)).total_seconds()
    return max(1, min(RESET_TIMEOUT_S, math.ceil(remaining)))


class GuardedProvider:
    """Proxy for an adapter. Non-callable public attributes (a fake's `calls`) pass through."""

    def __init__(self, name: str, instance: object, breaker: pybreaker.CircuitBreaker) -> None:
        self.__wrapped__ = instance
        self._provider_name = name
        self._breaker = breaker

    def __getattr__(self, attr: str) -> Any:
        if attr.startswith("_"):
            raise AttributeError(attr)
        value = getattr(self.__wrapped__, attr)
        if not callable(value):
            return value
        return self._guard(attr, value)

    def _guard(self, method: str, fn: Callable[..., Any]) -> Callable[..., Any]:
        @functools.wraps(fn)
        def call(*args: Any, **kwargs: Any) -> Any:
            started = time.perf_counter()
            outcome = "ok"
            try:
                return self._breaker.call(fn, *args, **kwargs)
            except pybreaker.CircuitBreakerError as exc:
                cause = exc.__context__
                if cause is not None:  # this very call tripped the breaker: show the caller what went wrong
                    outcome = "error"
                    raise cause from None
                outcome = "unavailable"
                raise ProviderUnavailable(self._provider_name, retry_after(self._breaker)) from None
            except DomainError:
                outcome = "domain_error"
                raise
            except Exception:
                outcome = "error"
                raise
            finally:
                logger.info(
                    "provider.call",
                    provider=self._provider_name,
                    method=method,
                    duration_ms=round((time.perf_counter() - started) * 1000, 3),
                    outcome=outcome,
                )

        return call
