"""Extra fields other modules add to the contract detail response (MILE-A15). CNTR never imports those modules:
they register here at start-up (`AppConfig.ready()`), and `ContractDetailSerializer` adds each field."""

from collections.abc import Callable
from typing import Any

from rest_framework import serializers

FieldFactory = Callable[[], serializers.Field]  # type: ignore[type-arg]
_FIELDS: dict[str, tuple[Callable[[Any], Any], FieldFactory]] = {}


def register(name: str, fn: Callable[[Any], Any], field: FieldFactory) -> None:
    """`fn(contract)` gives the value; `field()` builds the read-only serializer field that documents it."""
    _FIELDS[name] = (fn, field)


def registered() -> dict[str, tuple[Callable[[Any], Any], FieldFactory]]:
    return dict(_FIELDS)
