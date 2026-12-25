from decimal import Decimal

from django.db import models

from crowdraise.funding import constants as c
from crowdraise.platform.models import BaseModel


class HeldPayment(BaseModel):
    """The processor account that keeps one contract's money apart until a milestone is released (FUND-F03).

    CrowdRaise holds no money itself: this row only points at the processor's financial account; the balance is
    derived from the `held_payments` ledger account owned by the contract.
    """

    contract = models.OneToOneField("contracts.Contract", on_delete=models.PROTECT, related_name="held_payment")
    provider = models.CharField(max_length=20, choices=[(p, p) for p in c.HELD_PROVIDERS])
    financial_account_id = models.CharField(max_length=100, blank=True, default="")
    transfer_group = models.CharField(max_length=100, blank=True, default="")
    ledger_account = models.ForeignKey(
        "ledger.LedgerAccount", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    currency = models.CharField(max_length=3)
    status = models.CharField(max_length=10, choices=[(s, s) for s in c.HELD_STATUSES], default=c.CREATING)
    closed_at = models.DateTimeField(null=True, blank=True)

    class Meta(BaseModel.Meta):
        constraints = [
            models.UniqueConstraint(
                fields=["transfer_group"],
                condition=~models.Q(transfer_group=""),
                name="held_payment_transfer_group_unique",
            ),
        ]

    def __str__(self) -> str:
        return f"HeldPayment({self.contract_id}, {self.status})"


class FundingPhase(BaseModel):
    """One dated payment the investor owes for a contract (FUND-F04). Only `amount_minor` is held; the investor fee
    and the processing cost are charged on top. Paid/failed states are set from verified webhooks (FUND-F05)."""

    contract = models.ForeignKey("contracts.Contract", on_delete=models.PROTECT, related_name="funding_phases")
    seq = models.PositiveSmallIntegerField()
    amount_minor = models.BigIntegerField()
    investor_fee_minor = models.BigIntegerField()
    processing_cost_minor = models.BigIntegerField(default=0)
    currency = models.CharField(max_length=3)
    due_at = models.DateTimeField()
    opens_at = models.DateTimeField()
    status = models.CharField(max_length=20, choices=[(s, s) for s in c.PHASE_STATUSES], default=c.SCHEDULED)
    payment_request_ref = models.CharField(max_length=100, blank=True, default="")
    provider_ref = models.CharField(max_length=100, blank=True, default="")
    checkout_url = models.CharField(max_length=500, blank=True, default="")
    request_expires_at = models.DateTimeField(null=True, blank=True)
    request_count = models.PositiveSmallIntegerField(default=0)
    payment_started_at = models.DateTimeField(null=True, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    failure_reason = models.CharField(max_length=200, blank=True, default="")
    failure_kind = models.CharField(max_length=10, choices=[(k, k) for k in c.FAILURE_KINDS], null=True, blank=True)
    blocked_reason = models.CharField(max_length=40, blank=True, default="")
    reminders_sent = models.JSONField(default=list, blank=True)
    timer_resume_at = models.DateTimeField(null=True, blank=True)
    refunded_minor = models.BigIntegerField(default=0)
    fee_refunded_minor = models.BigIntegerField(default=0)

    class Meta(BaseModel.Meta):
        ordering = ("contract", "seq")
        constraints = [
            models.UniqueConstraint(fields=["contract", "seq"], name="funding_phase_contract_seq_unique"),
            models.CheckConstraint(condition=models.Q(amount_minor__gt=0), name="funding_phase_amount_positive"),
            models.CheckConstraint(
                condition=models.Q(investor_fee_minor__gte=0), name="funding_phase_fee_non_negative"
            ),
            models.CheckConstraint(
                condition=models.Q(refunded_minor__lte=models.F("amount_minor")), name="funding_phase_refund_le_amount"
            ),
        ]
        indexes = [models.Index(fields=["status", "opens_at"], name="funding_phase_status_opens")]

    def __str__(self) -> str:
        return f"FundingPhase({self.contract_id}, {self.seq}, {self.status})"

    @property
    def total_charged_minor(self) -> int:
        return self.amount_minor + self.investor_fee_minor

    @property
    def amount_due_minor(self) -> int:
        return self.total_charged_minor + self.processing_cost_minor


class ContractFeeTerms(BaseModel):
    """The platform fee rates of one contract (FUND-F06, FUND-A4). Frozen when the contract is sent for signature;
    a Postgres trigger refuses any change to a frozen row."""

    contract = models.OneToOneField("contracts.Contract", on_delete=models.PROTECT, related_name="fee_terms")
    investor_pct = models.DecimalField(max_digits=5, decimal_places=2)
    founder_pct = models.DecimalField(max_digits=5, decimal_places=2)
    frozen_at = models.DateTimeField(null=True, blank=True)

    class Meta(BaseModel.Meta):
        constraints = [
            models.CheckConstraint(
                condition=models.Q(investor_pct__gte=Decimal("0.00"), investor_pct__lte=Decimal("10.00")),
                name="contract_fee_terms_investor_pct_range",
            ),
            models.CheckConstraint(
                condition=models.Q(founder_pct__gte=Decimal("0.00"), founder_pct__lte=Decimal("10.00")),
                name="contract_fee_terms_founder_pct_range",
            ),
        ]

    def __str__(self) -> str:
        return f"ContractFeeTerms({self.contract_id}, {self.investor_pct}/{self.founder_pct})"


class TreasuryMove(BaseModel):
    """One movement of a paid phase's amount into (or, after an ACH return, out of) the contract's financial account
    at the processor (FUND-F07). Only the phase amount moves; fees and processing costs stay on the platform balance."""

    contract = models.ForeignKey("contracts.Contract", on_delete=models.PROTECT, related_name="treasury_moves")
    phase = models.ForeignKey(FundingPhase, on_delete=models.PROTECT, related_name="treasury_moves")
    direction = models.CharField(max_length=12, choices=[(d, d) for d in c.MOVE_DIRECTIONS])
    amount_minor = models.BigIntegerField()
    currency = models.CharField(max_length=3)
    status = models.CharField(max_length=10, choices=[(s, s) for s in c.MOVE_STATUSES], default=c.MOVE_PENDING)
    provider_ref = models.CharField(max_length=100, blank=True, default="")
    attempts = models.PositiveSmallIntegerField(default=0)
    last_error = models.CharField(max_length=200, blank=True, default="")
    journal_entry = models.ForeignKey("ledger.JournalEntry", on_delete=models.PROTECT, related_name="+")
    idempotency_key = models.CharField(max_length=200, unique=True)

    class Meta(BaseModel.Meta):
        constraints = [
            # One move per payment (a phase paid again after an ACH return moves again) and one reversal per return.
            models.UniqueConstraint(fields=["journal_entry", "direction"], name="treasury_move_entry_direction_unique"),
            models.CheckConstraint(condition=models.Q(amount_minor__gt=0), name="treasury_move_amount_positive"),
        ]
        indexes = [models.Index(fields=["status", "updated_at"], name="treasury_move_status_updated")]

    def __str__(self) -> str:
        return f"TreasuryMove({self.phase_id}, {self.direction}, {self.status})"


class MoneyRetryRequest(BaseModel):
    """A failed money movement waiting for an Admin to confirm one more attempt (FUND-A5, REL-7).

    `error` holds codes and short reasons only, never personal data.
    """

    kind = models.CharField(max_length=20, choices=[(k, k) for k in c.RETRY_KINDS])
    ref_type = models.CharField(max_length=40)
    ref_id = models.UUIDField()
    contract_id = models.UUIDField(null=True, blank=True, db_index=True)
    error = models.CharField(max_length=500)
    auto_retried = models.BooleanField(default=True)
    status = models.CharField(max_length=25, choices=[(s, s) for s in c.RETRY_STATUSES], default=c.RETRY_AWAITING)
    confirmed_by = models.UUIDField(null=True, blank=True)
    confirmed_at = models.DateTimeField(null=True, blank=True)
    confirm_reason = models.CharField(max_length=2000, blank=True, default="")

    class Meta(BaseModel.Meta):
        constraints = [
            models.UniqueConstraint(
                fields=["kind", "ref_id"],
                condition=models.Q(status="awaiting_confirmation"),
                name="money_retry_one_open_per_ref",
            ),
        ]
        indexes = [models.Index(fields=["status", "created_at"], name="money_retry_status_created")]

    def __str__(self) -> str:
        return f"MoneyRetryRequest({self.kind}, {self.ref_type}:{self.ref_id}, {self.status})"


class UnmatchedPayment(BaseModel):
    """A verified payment that could not be matched to a payable phase (FUND-F07). Parked for Admin review; it never
    changes contract, phase or ledger state (module rule 1)."""

    payment_event = models.OneToOneField(
        "payments.PaymentEvent", on_delete=models.PROTECT, related_name="unmatched_payment"
    )
    reason = models.CharField(max_length=30, choices=[(r, r) for r in c.UNMATCHED_REASONS])
    amount_minor = models.BigIntegerField(null=True, blank=True)
    currency = models.CharField(max_length=3, blank=True, default="")
    charge_id = models.CharField(max_length=100, blank=True, default="")
    contract_id = models.UUIDField(null=True, blank=True)
    phase_id = models.UUIDField(null=True, blank=True)
    status = models.CharField(max_length=10, choices=[(s, s) for s in c.UNMATCHED_STATUSES], default=c.UNMATCHED_OPEN)
    resolved_by = models.UUIDField(null=True, blank=True)
    resolved_at = models.DateTimeField(null=True, blank=True)
    resolution_note = models.CharField(max_length=500, blank=True, default="")

    class Meta(BaseModel.Meta):
        indexes = [models.Index(fields=["status", "created_at"], name="unmatched_status_created")]

    def __str__(self) -> str:
        return f"UnmatchedPayment({self.payment_event_id}, {self.reason}, {self.status})"


class Refund(BaseModel):
    """Money given back to the investor's original payment method (FUND-F09, module rules 8, 10, 17).

    `amount_minor` is held money refunded; the investor's platform fee on it comes back too; processing costs do not.
    The ledger entry is written only after the processor confirmed the refund.
    """

    contract = models.ForeignKey(
        "contracts.Contract", on_delete=models.PROTECT, null=True, blank=True, related_name="refunds"
    )
    phase = models.ForeignKey(FundingPhase, on_delete=models.PROTECT, null=True, blank=True, related_name="refunds")
    amount_minor = models.BigIntegerField()
    platform_fee_refunded_minor = models.BigIntegerField(default=0)
    total_refunded_minor = models.BigIntegerField()
    moved_back_minor = models.BigIntegerField(default=0)
    currency = models.CharField(max_length=3)
    reason = models.CharField(max_length=30, choices=[(r, r) for r in c.REFUND_REASONS])
    status = models.CharField(max_length=10, choices=[(s, s) for s in c.REFUND_STATUSES], default=c.REFUND_PENDING)
    provider_ref = models.CharField(max_length=100, blank=True, default="")
    attempts = models.PositiveSmallIntegerField(default=0)
    last_error = models.CharField(max_length=200, blank=True, default="")
    # Bumped after a definite processor failure so the next attempt uses a fresh idempotency key (FUND-F07 rule).
    provider_key_version = models.PositiveSmallIntegerField(default=0)
    idempotency_key = models.CharField(max_length=200, unique=True)
    journal_entry = models.ForeignKey(
        "ledger.JournalEntry", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    unmatched = models.ForeignKey(
        UnmatchedPayment, on_delete=models.PROTECT, null=True, blank=True, related_name="refunds"
    )
    requested_by = models.UUIDField(null=True, blank=True)

    class Meta(BaseModel.Meta):
        constraints = [
            models.CheckConstraint(condition=models.Q(amount_minor__gt=0), name="refund_amount_positive"),
            models.CheckConstraint(
                condition=models.Q(platform_fee_refunded_minor__gte=0), name="refund_fee_non_negative"
            ),
            models.CheckConstraint(
                condition=models.Q(
                    total_refunded_minor=models.F("amount_minor") + models.F("platform_fee_refunded_minor")
                ),
                name="refund_total_is_sum",
            ),
        ]
        indexes = [models.Index(fields=["contract", "created_at"], name="refund_contract_created")]

    def __str__(self) -> str:
        return f"Refund({self.contract_id}, {self.amount_minor}, {self.status})"
