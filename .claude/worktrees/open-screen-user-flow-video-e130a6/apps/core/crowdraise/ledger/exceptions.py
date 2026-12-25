from crowdraise.platform.errors import DomainError


class LedgerImbalance(DomainError):
    def __init__(self, details: dict[str, object] | None = None) -> None:
        super().__init__("ledger_imbalance", "The ledger entry does not balance.", 500, details or {})


class LedgerCurrencyMismatch(DomainError):
    def __init__(self, details: dict[str, object] | None = None) -> None:
        super().__init__("ledger_currency_mismatch", "A ledger entry must use one currency.", 500, details or {})


class LedgerIdempotencyConflict(DomainError):
    def __init__(self, idempotency_key: str) -> None:
        super().__init__(
            "ledger_idempotency_conflict",
            "This idempotency key was already used for different ledger lines.",
            409,
            {"idempotency_key": idempotency_key},
        )
