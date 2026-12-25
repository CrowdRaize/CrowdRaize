"""Domain errors raised by services and mapped to the API error envelope."""

from typing import Any


class DomainError(Exception):
    """A business-rule failure with a stable error code, e.g. `DomainError("thing_locked", "Locked.", 409)`."""

    def __init__(self, code: str, message: str, status: int = 400, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.details: dict[str, Any] = details if details is not None else {}

    def __repr__(self) -> str:
        return f"DomainError(code={self.code!r}, status={self.status})"
