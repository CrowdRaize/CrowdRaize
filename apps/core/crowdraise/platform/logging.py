"""structlog JSON logging for Core, with key-based redaction.

Every log line (structlog and stdlib, including Django's own loggers) is rendered as one JSON object on stdout
with `ts`, `level`, `event`, `service="core"` and the request context bound by `RequestIdMiddleware`.
"""

import re
from collections.abc import Mapping, MutableMapping
from typing import Any

import structlog

REDACTED = "[REDACTED]"

# Matched as a substring of the key, case-insensitive.
_SUBSTRING_MARKERS = (
    "password",
    "token",
    "secret",
    "authorization",
    "cookie",
    "cr_refresh",
    "id_number",
    "card",
    "verifier",
    "limit_value",
)
# Short markers are matched as a whole key segment ("ein", "user_ein", "taxTin"), so that keys such as
# "setting", "waiting" or "being" are not masked by accident.
_SEGMENT_MARKERS = frozenset({"ssn", "ein", "tin"})
_SEGMENT_SPLIT = re.compile(r"[^a-z0-9]+")
_CAMEL_BOUNDARY = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")


def _is_sensitive(key: str) -> bool:
    lowered = key.lower()
    if any(marker in lowered for marker in _SUBSTRING_MARKERS):
        return True
    segments = _SEGMENT_SPLIT.split(_CAMEL_BOUNDARY.sub("_", key).lower())
    return any(segment in _SEGMENT_MARKERS for segment in segments)


def redact(obj: Any) -> Any:
    """Return a copy of `obj` with the value of every sensitive key, at any depth, replaced by "[REDACTED]".

    Dicts are walked recursively, as are lists and tuples inside them. Non-container values are returned as is.
    """
    if isinstance(obj, Mapping):
        return {
            key: REDACTED if isinstance(key, str) and _is_sensitive(key) else redact(value)
            for key, value in obj.items()
        }
    if isinstance(obj, list):
        return [redact(item) for item in obj]
    if isinstance(obj, tuple):
        return tuple(redact(item) for item in obj)
    return obj


def _redact_processor(_logger: Any, _method: str, event_dict: MutableMapping[str, Any]) -> MutableMapping[str, Any]:
    redacted: MutableMapping[str, Any] = redact(event_dict)
    return redacted


def _add_service(_logger: Any, _method: str, event_dict: MutableMapping[str, Any]) -> MutableMapping[str, Any]:
    event_dict.setdefault("service", "core")
    return event_dict


SHARED_PROCESSORS: list[Any] = [
    structlog.contextvars.merge_contextvars,
    structlog.stdlib.add_log_level,
    structlog.processors.TimeStamper(fmt="iso", utc=True, key="ts"),
    _add_service,
]


def build_logging_config(level: str) -> dict[str, Any]:
    """stdlib logging dictConfig that renders every record as redacted JSON on stdout."""
    return {
        "version": 1,
        "disable_existing_loggers": False,
        "formatters": {
            "json": {
                "()": structlog.stdlib.ProcessorFormatter,
                "foreign_pre_chain": SHARED_PROCESSORS,
                "processors": [
                    structlog.stdlib.ProcessorFormatter.remove_processors_meta,
                    structlog.processors.format_exc_info,
                    _redact_processor,
                    structlog.processors.JSONRenderer(),
                ],
            }
        },
        "handlers": {"stdout": {"class": "logging.StreamHandler", "stream": "ext://sys.stdout", "formatter": "json"}},
        "root": {"handlers": ["stdout"], "level": level},
        "loggers": {
            # Outbound client INFO logs include query values, such as embedded signing recipient addresses.
            "httpx": {"level": "WARNING"},
            # Access logging is done by RequestIdMiddleware; Django's duplicate request logs are dropped.
            "django.request": {"handlers": ["stdout"], "level": "CRITICAL", "propagate": False},
            "django.server": {"handlers": ["stdout"], "level": "CRITICAL", "propagate": False},
        },
    }


def configure_structlog() -> None:
    structlog.configure(
        processors=[*SHARED_PROCESSORS, structlog.stdlib.ProcessorFormatter.wrap_for_formatter],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )
