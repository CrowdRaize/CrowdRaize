"""The `GET /auth/me` payload, extensible by later features (AUTH-F10/F11 add an `admin` block)."""

from collections.abc import Callable
from typing import Any

from crowdraise.accounts.models import User

MeExtension = Callable[[User], dict[str, Any]]

_extensions: list[MeExtension] = []


def register_me_extension(fn: MeExtension) -> None:
    """`fn(user)` returns extra top-level keys merged into the response."""
    if fn not in _extensions:
        _extensions.append(fn)


def set_mfa_session(user: User, passed: bool) -> None:
    """Remember on the user object whether the request's session passed the second factor (AUTH-F11), so the admin
    block of the payload can say so without a query of its own."""
    user.__dict__["mfa_session"] = passed


def mfa_session_of(user: User) -> bool:
    return bool(user.__dict__.get("mfa_session", False))


def extensions_for(user: User) -> dict[str, Any]:
    merged: dict[str, Any] = {}
    for fn in _extensions:
        merged.update(fn(user))
    return merged
