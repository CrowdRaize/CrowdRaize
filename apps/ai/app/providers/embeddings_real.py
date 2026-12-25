"""Slot for the real embedding adapter."""

from typing import NoReturn

from app.errors import ApiError


def unconfigured(dim: int) -> NoReturn:
    raise ApiError("provider_not_configured", "No real embedding provider has been chosen (Q-1)", 503)
