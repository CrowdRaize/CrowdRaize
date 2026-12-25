"""Test helpers for the provider registry."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager

from crowdraise.platform import providers
from crowdraise.platform.providers.guard import GuardedProvider


def reset() -> None:
    """Forget cached instances, overrides and breaker states (registrations stay). Runs before every test."""
    with providers._lock:
        providers._instances.clear()
        providers._breakers.clear()
        providers._overrides.clear()


@contextmanager
def override(name: str, instance: object) -> Iterator[GuardedProvider]:
    """Use `instance` for `name` (guarded, with the provider's real breaker) for the duration of the block."""
    providers._registration(name)
    guarded = GuardedProvider(name, instance, providers._breaker(name))
    with providers._lock:
        previous = providers._overrides.get(name)
        providers._overrides[name] = guarded
    try:
        yield guarded
    finally:
        with providers._lock:
            if previous is None:
                providers._overrides.pop(name, None)
            else:
                providers._overrides[name] = previous


@contextmanager
def registered(
    name: str,
    *,
    interface: type,
    real: Callable[[], object] | None,
    fake: Callable[[], object],
    timeout_s: float = 10.0,
) -> Iterator[None]:
    """Register a provider for one test and remove it afterwards."""
    providers.register(name, interface=interface, real=real, fake=fake, timeout_s=timeout_s)
    try:
        yield
    finally:
        with providers._lock:
            providers._registry.pop(name, None)
        reset()
