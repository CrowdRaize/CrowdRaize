"""Core wrapper around packages/poc-spec (POC-F01)."""

from __future__ import annotations

from crowdraise.platform.errors import DomainError
from poc_spec import ALLOWED_OPERATORS, SpecError, register_content_check, validate

validate_spec = validate


def validate_or_raise(spec: object) -> None:
    """Validate a PoC spec and raise DomainError('poc_spec_invalid', ..., 422) if invalid."""
    errors = validate(spec)
    if errors:
        raise DomainError(
            "poc_spec_invalid",
            "The PoC spec is not valid.",
            422,
            {"errors": [err.to_dict() for err in errors[:10]]},
        )


__all__ = [
    "ALLOWED_OPERATORS",
    "SpecError",
    "register_content_check",
    "validate",
    "validate_or_raise",
    "validate_spec",
]
