"""Hook lists other modules append to. Import-safe before the app registry is ready (no model imports)."""

from collections.abc import Callable
from typing import Any

AbandonGuard = Callable[[Any], str | None]
ReopenHook = Callable[..., None]

abandon_guards: list[AbandonGuard] = []
on_reopen: list[ReopenHook] = []  # fn(deal, *, actor, reason); NEGO-F12 appends the summary supersede step


def register_abandon_guard(fn: AbandonGuard) -> None:
    """`fn(deal) -> str | None`; a returned text blocks abandoning (409 `deal_has_active_contract`)."""
    if fn not in abandon_guards:
        abandon_guards.append(fn)
