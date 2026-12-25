"""drf-spectacular extension: every operation documents 4XX/5XX responses with the ErrorEnvelope schema."""

from typing import Any

ERROR_ENVELOPE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["error"],
    "properties": {
        "error": {
            "type": "object",
            "required": ["code", "message", "details", "request_id"],
            "properties": {
                "code": {"type": "string", "description": "Stable snake_case error code.", "example": "not_found"},
                "message": {"type": "string", "description": "Human readable sentence.", "example": "Not found."},
                "details": {
                    "type": "object",
                    "additionalProperties": True,
                    "description": 'Error-specific data; validation errors use {"fields": {name: [messages]}}.',
                },
                "request_id": {"type": "string", "nullable": True, "description": "Echo of X-Request-ID."},
            },
        }
    },
}

_EXAMPLES: dict[str, dict[str, Any]] = {
    "4XX": {
        "validation_error": {
            "error": {
                "code": "validation_error",
                "message": "Invalid input.",
                "details": {"fields": {"email": ["Enter a valid email address."]}},
                "request_id": "6f1c2a9e-0b7d-4f6e-9a51-3c2d8e7f1a20",
            }
        },
        "not_found": {
            "error": {
                "code": "not_found",
                "message": "Not found.",
                "details": {},
                "request_id": "6f1c2a9e-0b7d-4f6e-9a51-3c2d8e7f1a20",
            }
        },
        "rate_limited": {
            "error": {
                "code": "rate_limited",
                "message": "Too many requests.",
                "details": {"retry_after": 7},
                "request_id": "6f1c2a9e-0b7d-4f6e-9a51-3c2d8e7f1a20",
            }
        },
    },
    "5XX": {
        "internal_error": {
            "error": {
                "code": "internal_error",
                "message": "An unexpected error occurred.",
                "details": {},
                "request_id": "6f1c2a9e-0b7d-4f6e-9a51-3c2d8e7f1a20",
            }
        }
    },
}

_REF = {"$ref": "#/components/schemas/ErrorEnvelope"}
_HTTP_METHODS = {"get", "put", "post", "delete", "options", "head", "patch", "trace"}


def add_error_envelope(result: dict[str, Any], generator: Any, request: Any, public: bool) -> dict[str, Any]:
    """POSTPROCESSING_HOOK: add the ErrorEnvelope component and default 4XX/5XX responses to every operation."""
    result.setdefault("components", {}).setdefault("schemas", {})["ErrorEnvelope"] = ERROR_ENVELOPE_SCHEMA
    for path_item in result.get("paths", {}).values():
        for method, operation in path_item.items():
            if method not in _HTTP_METHODS:
                continue
            responses = operation.setdefault("responses", {})
            for status_range, description in (("4XX", "Client error"), ("5XX", "Server error")):
                responses.setdefault(
                    status_range,
                    {
                        "description": description,
                        "content": {
                            "application/json": {
                                "schema": _REF,
                                "examples": {name: {"value": value} for name, value in _EXAMPLES[status_range].items()},
                            }
                        },
                    },
                )
    return result
