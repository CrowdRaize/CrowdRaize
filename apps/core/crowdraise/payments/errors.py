from crowdraise.platform.errors import DomainError


class InvalidSignature(DomainError):  # noqa: N818 - public name fixed by the spec
    """Missing, garbled or wrong webhook signature: 400 `invalid_signature` (same code as ONBD-F13)."""

    def __init__(self) -> None:
        super().__init__("invalid_signature", "The signature is not valid.", 400)


class StaleEvent(DomainError):  # noqa: N818 - public name fixed by the spec
    """Webhook timestamp more than 5 minutes from now: 400 `stale_webhook` (same code as ONBD-F13)."""

    def __init__(self) -> None:
        super().__init__("stale_webhook", "The timestamp is too old or too new.", 400)
