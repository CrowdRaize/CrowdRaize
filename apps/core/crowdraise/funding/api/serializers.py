from rest_framework import serializers


class HeldPaymentSerializer(serializers.Serializer[dict[str, object]]):
    """A contract's held payment. Processor identifiers (financial account, transfer group) stay server-side."""

    contract_id = serializers.UUIDField()
    balance_minor = serializers.IntegerField(help_text="Money held for the contract, in minor units (cents).")
    currency = serializers.CharField()
    status = serializers.ChoiceField(choices=["open", "closed"])
    ready = serializers.BooleanField(help_text="False while the processor account is still being opened.")


class PhaseSerializer(serializers.Serializer[dict[str, object]]):
    """One funding phase. `total_charged_minor` = amount + investor fee (what fee screens show); `amount_due_minor`
    adds the pass-through processing cost (what is debited). `blocked_reason` is shown to the investor only."""

    seq = serializers.IntegerField()
    amount_minor = serializers.IntegerField()
    investor_fee_minor = serializers.IntegerField()
    processing_cost_minor = serializers.IntegerField()
    total_charged_minor = serializers.IntegerField()
    amount_due_minor = serializers.IntegerField()
    currency = serializers.CharField()
    due_at = serializers.DateTimeField()
    opens_at = serializers.DateTimeField()
    grace_ends_at = serializers.DateTimeField()
    status = serializers.CharField()
    payment_started_at = serializers.DateTimeField(allow_null=True)
    paid_at = serializers.DateTimeField(allow_null=True)
    failure_reason = serializers.CharField(allow_null=True)
    failure_kind = serializers.CharField(allow_null=True)
    blocked_reason = serializers.CharField(allow_null=True)
    refunded_minor = serializers.IntegerField()


class PhaseListSerializer(serializers.Serializer[dict[str, object]]):
    results = PhaseSerializer(many=True)
    next_cursor = serializers.CharField(allow_null=True)


class FundingInstructionsSerializer(serializers.Serializer[dict[str, object]]):
    phase_seq = serializers.IntegerField()
    phase_amount_minor = serializers.IntegerField(help_text="The part held for the contract.")
    platform_fee_minor = serializers.IntegerField()
    processing_cost_minor = serializers.IntegerField()
    total_charged_minor = serializers.IntegerField()
    amount_due_minor = serializers.IntegerField(help_text="What the bank debit will take.")
    platform_fee_investor_pct = serializers.CharField()
    currency = serializers.CharField()
    due_at = serializers.DateTimeField()
    checkout_url = serializers.CharField(allow_null=True, help_text="Hosted ACH checkout; null without a live request.")
    expires_at = serializers.DateTimeField(allow_null=True)
    payment_methods = serializers.ListField(child=serializers.CharField())
    status = serializers.CharField()


class IssueInstructionsSerializer(serializers.Serializer[dict[str, object]]):
    method = serializers.CharField(required=False, default="ach_debit")


class FeePhaseSerializer(serializers.Serializer[dict[str, object]]):
    seq = serializers.IntegerField()
    amount_minor = serializers.IntegerField()
    fee_minor = serializers.IntegerField()
    status = serializers.CharField(help_text="The phase status, or `planned` before phases exist.")


class FeeMilestoneSerializer(serializers.Serializer[dict[str, object]]):
    seq = serializers.IntegerField()
    release_amount_minor = serializers.IntegerField()
    fee_minor = serializers.IntegerField()
    net_to_founder_minor = serializers.IntegerField()


class FeeBreakdownSerializer(serializers.Serializer[dict[str, object]]):
    """FE `FeeBreakdown` (OQ-FE-82). Planned totals at the contract's rates; paid/refunded/taken from the ledger."""

    contract_id = serializers.UUIDField()
    frozen = serializers.BooleanField(help_text="True once the contract was sent for signature.")
    currency = serializers.CharField()
    platform_fee_investor_pct = serializers.CharField()
    platform_fee_founder_pct = serializers.CharField()
    investor_fees_minor = serializers.IntegerField()
    founder_fees_minor = serializers.IntegerField()
    investor_fees_paid_minor = serializers.IntegerField()
    investor_fees_refunded_minor = serializers.IntegerField()
    founder_fees_taken_minor = serializers.IntegerField()
    per_phase = FeePhaseSerializer(many=True)
    per_milestone = FeeMilestoneSerializer(many=True)


class RefundSerializer(serializers.Serializer[dict[str, object]]):
    """FE `Refund` (FUND-S06). The founder sees `platform_fee_refunded_minor` and `total_refunded_minor` as null."""

    id = serializers.UUIDField()
    phase_seq = serializers.IntegerField(allow_null=True)
    amount_minor = serializers.IntegerField(help_text="Held money refunded (minor units).")
    platform_fee_refunded_minor = serializers.IntegerField(allow_null=True)
    total_refunded_minor = serializers.IntegerField(allow_null=True)
    currency = serializers.CharField()
    reason = serializers.ChoiceField(
        choices=["termination", "cooling_off_cancellation", "failed_funding", "dispute_decision", "admin"]
    )
    status = serializers.ChoiceField(choices=["pending", "succeeded", "failed"])
    created_at = serializers.DateTimeField()


class RefundListSerializer(serializers.Serializer[dict[str, object]]):
    results = RefundSerializer(many=True)
    next_cursor = serializers.CharField(allow_null=True)
