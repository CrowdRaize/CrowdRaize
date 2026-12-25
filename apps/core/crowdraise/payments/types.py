"""Values returned by the payment provider (FUND-F02). Money is always integer minor units plus `currency`."""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

PAYMENT_REQUEST_STATUSES = ("requires_payment_method", "processing", "succeeded", "failed", "returned", "expired")
METHODS = ("ach_debit", "card")
CONNECTED_ACCOUNT_KINDS = ("startup", "investor", "seller")


@dataclass(frozen=True)
class HeldPaymentRef:
    financial_account_id: str
    transfer_group: str


@dataclass(frozen=True)
class PaymentRequest:
    id: str
    url: str
    status: str
    amount_minor: int
    currency: str
    method: str
    expires_at: datetime
    metadata: dict[str, str]
    charge_id: str | None = None
    failure_code: str | None = None
    return_code: str | None = None
    success_url: str = ""
    cancel_url: str = ""


@dataclass(frozen=True)
class MoveResult:
    id: str
    status: str  # succeeded | failed
    failure_code: str | None = None


@dataclass(frozen=True)
class TransferResult:
    id: str
    status: str  # succeeded | failed
    destination: str
    failure_code: str | None = None


@dataclass(frozen=True)
class PayoutResult:
    id: str
    status: str  # pending | paid | failed
    failure_code: str | None = None


@dataclass(frozen=True)
class RefundResult:
    id: str
    status: str  # succeeded | failed
    amount_minor: int
    failure_code: str | None = None


@dataclass(frozen=True)
class ConnectedAccount:
    id: str
    kind: str
    payouts_enabled: bool
    details_submitted: bool
    bank_last4: str | None
    external_account_id: str | None = None  # provider's bank-account id (MILE-A10); never shown to users


@dataclass(frozen=True)
class ProviderEvent:
    id: str
    type: str
    created: datetime
    data: dict[str, Any] = field(default_factory=dict)
