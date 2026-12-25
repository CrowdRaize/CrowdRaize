"""System moderation reporting hook for crowdraise.poc (POC-F04, POC-A7).

ADMN-F04 registers a reporter via `poc.register_system_reporter(fn)`. Until then, filing is a no-op.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from uuid import UUID

SystemReporterFn = Callable[[str, UUID | str, str, dict[str, Any]], None]

_reporter: SystemReporterFn | None = None


def register_system_reporter(fn: SystemReporterFn | None) -> None:
    """Register (or clear when `None`) the ADMN system-report callback."""
    global _reporter  # noqa: PLW0603
    _reporter = fn


def file_system_report(target_type: str, target_id: UUID | str, reason_code: str, details: dict[str, Any]) -> None:
    """Delegate a system content report to ADMN if registered; otherwise no-op."""
    if _reporter is not None:
        _reporter(target_type, target_id, reason_code, details)
