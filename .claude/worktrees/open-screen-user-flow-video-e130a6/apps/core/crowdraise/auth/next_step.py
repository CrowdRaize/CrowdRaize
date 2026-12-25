"""What a signed-in user must do next. Other modules (ONBD) register resolvers; AUTH knows only its own statuses."""

from collections.abc import Callable

from crowdraise.accounts.models import User, UserStatus

Resolver = Callable[[User], str | None]

_resolvers: list[tuple[int, int, Resolver]] = []
_sequence = 0


def register_next_step_resolver(fn: Resolver, *, priority: int = 100) -> None:
    """Add a resolver. Lower `priority` runs first; the first non-None answer wins."""
    global _sequence
    _sequence += 1
    _resolvers.append((priority, _sequence, fn))
    _resolvers.sort(key=lambda item: item[:2])


def unregister_next_step_resolver(fn: Resolver) -> None:
    _resolvers[:] = [item for item in _resolvers if item[2] is not fn]


def resolve_next_step(user: User) -> str | None:
    for _, _, fn in _resolvers:
        step = fn(user)
        if step is not None:
            return step
    return None


def builtin_resolver(user: User) -> str | None:
    if user.status == UserStatus.PENDING_EMAIL:
        return "verify_email"
    if user.status == UserStatus.SUSPENDED:
        return "suspended"
    return None


register_next_step_resolver(builtin_resolver, priority=0)
