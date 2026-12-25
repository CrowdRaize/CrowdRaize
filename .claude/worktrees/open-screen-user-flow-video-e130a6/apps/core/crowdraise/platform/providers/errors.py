from crowdraise.platform.errors import DomainError


class ProviderError(Exception):
    """Raised by adapters on a transport or remote failure. Counts towards opening the circuit breaker."""


class ProviderUnavailable(DomainError):  # noqa: N818 - public name fixed by the spec
    """The provider's circuit breaker is open: 503 `provider_unavailable`, with the seconds until the next trial."""

    def __init__(self, name: str, retry_after: int = 30) -> None:
        label = name.replace("_", " ").capitalize()
        super().__init__(
            "provider_unavailable",
            f"{label} is temporarily unavailable. Please try again shortly.",
            503,
            {"provider": name, "retry_after": retry_after},
        )
        self.provider = name


class ProviderNotConfigured(DomainError):  # noqa: N818 - public name fixed by the spec
    """Real mode was requested for a provider that has no real adapter yet: 503 `provider_not_configured`."""

    def __init__(self, name: str) -> None:
        label = name.replace("_", " ").capitalize()
        super().__init__("provider_not_configured", f"{label} is not configured.", 503, {"provider": name})
        self.provider = name
