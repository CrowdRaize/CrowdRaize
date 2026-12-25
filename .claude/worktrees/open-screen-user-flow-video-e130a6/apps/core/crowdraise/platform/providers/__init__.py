"""Provider registry (PLAT-F09): every external service is reached through `providers.get(name)`.

    providers.register("payments", interface=PaymentProvider, real=None, fake=FakePaymentProvider)
    pay = providers.get("payments")        # a GuardedProvider: circuit breaker, timing log, fake or real by config

Mode: env `PROVIDER_<NAME>` (`fake` or `real`), else `PROVIDER_MODE`. Adapters take their timeout from
`providers.context(name).timeout_s` (or use `providers.http_client(name)`).
"""

import os
import threading
from collections.abc import Callable
from dataclasses import dataclass

import httpx
import pybreaker
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

from crowdraise.platform.providers.errors import ProviderError, ProviderNotConfigured, ProviderUnavailable
from crowdraise.platform.providers.guard import GuardedProvider, new_breaker

__all__ = [
    "GuardedProvider",
    "ProviderContext",
    "ProviderError",
    "ProviderNotConfigured",
    "ProviderUnavailable",
    "context",
    "get",
    "http_client",
    "modes",
    "register",
]

USER_AGENT = "CrowdRaise/1.0"
_MODES = ("fake", "real")


@dataclass(frozen=True)
class ProviderContext:
    name: str
    timeout_s: float


@dataclass(frozen=True)
class _Registration:
    name: str
    interface: type
    real: Callable[[], object] | None
    fake: Callable[[], object]
    timeout_s: float


_registry: dict[str, _Registration] = {}
_instances: dict[tuple[str, str], GuardedProvider] = {}
_breakers: dict[str, pybreaker.CircuitBreaker] = {}
_overrides: dict[str, GuardedProvider] = {}
_lock = threading.RLock()


def register(
    name: str,
    *,
    interface: type,
    real: Callable[[], object] | None,
    fake: Callable[[], object],
    timeout_s: float = 10.0,
) -> None:
    """Register a provider. `real=None` means no real adapter exists yet. A name can be registered only once."""
    with _lock:
        if name in _registry:
            raise ValueError(f"provider {name!r} is already registered")
        _registry[name] = _Registration(name, interface, real, fake, timeout_s)


def _registration(name: str) -> _Registration:
    try:
        return _registry[name]
    except KeyError:
        raise KeyError(f"unknown provider {name!r}") from None


def _mode(name: str) -> str:
    mode = os.environ.get(f"PROVIDER_{name.upper()}") or settings.PROVIDER_MODE
    if mode not in _MODES:
        raise ImproperlyConfigured(f"PROVIDER_{name.upper()} must be 'fake' or 'real', not {mode!r}.")
    return str(mode)


def _breaker(name: str) -> pybreaker.CircuitBreaker:
    if name not in _breakers:
        _breakers[name] = new_breaker(name)
    return _breakers[name]


def _check_interface(reg: _Registration, instance: object) -> None:
    missing = [
        attr
        for attr, value in vars(reg.interface).items()
        if not attr.startswith("_") and callable(value) and not callable(getattr(instance, attr, None))
    ]
    if missing:
        raise TypeError(f"{type(instance).__name__} does not implement {reg.interface.__name__}: {missing}")


def get(name: str) -> GuardedProvider:
    """The guarded singleton for `name`. Raises `KeyError` (unknown) or `ProviderNotConfigured` (real, no adapter)."""
    reg = _registration(name)
    with _lock:
        if name in _overrides:
            return _overrides[name]
        mode = _mode(name)
        key = (name, mode)
        if key not in _instances:
            factory = reg.fake if mode == "fake" else reg.real
            if factory is None:
                raise ProviderNotConfigured(name)
            instance = factory()
            _check_interface(reg, instance)
            _instances[key] = GuardedProvider(name, instance, _breaker(name))
        return _instances[key]


def modes() -> dict[str, str]:
    """Resolved mode per registered provider: `fake`, `real`, or `unconfigured` (real requested, no adapter)."""
    result: dict[str, str] = {}
    for name, reg in sorted(_registry.items()):
        mode = _mode(name)
        result[name] = "unconfigured" if mode == "real" and reg.real is None else mode
    return result


def context(name: str) -> ProviderContext:
    return ProviderContext(name, _registration(name).timeout_s)


def http_client(name: str) -> httpx.Client:
    """An `httpx.Client` with the provider's timeout and the CrowdRaise User-Agent. The caller closes it."""
    return httpx.Client(timeout=context(name).timeout_s, headers={"User-Agent": USER_AGENT})
