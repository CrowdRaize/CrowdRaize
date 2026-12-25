"""Error types for PoC spec validation."""

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class SpecError:
    """A single validation or safety error located by a JSON Pointer path."""

    code: str
    path: str
    message: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "path": self.path,
            "message": self.message,
        }


def json_pointer(parts: list[str | int] | tuple[str | int, ...]) -> str:
    """Build an RFC 6901 JSON Pointer from path segments."""
    if not parts:
        return ""
    escaped = [str(p).replace("~", "~0").replace("/", "~1") for p in parts]
    return "/" + "/".join(escaped)
