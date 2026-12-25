from django.contrib.postgres.indexes import GinIndex
from django.db import models as m
from django.db.models.functions import Length
from django.db.models.lookups import GreaterThanOrEqual, LessThanOrEqual

from crowdraise.platform.models import BaseModel

SUBJECTS = ("contract", "milestone", "release", "payout", "purchase")
KINDS = ("standard", "cooling_off_cancellation", "fraud_report")
OUTCOMES = ("full_release", "partial_release", "refund", "extension", "continue", "terminate")
CLOSED = ("resolved", "rejected_out_of_window")
STATES = ("open", "awaiting_response", "under_review", "awaiting_second_approval", "applying", *CLOSED)
OPEN = m.Q(freezes_contract=True) & ~m.Q(status__in=CLOSED)


class Dispute(BaseModel):
    subject_type = m.CharField(max_length=12, choices=[(v, v) for v in SUBJECTS])
    subject_id = m.UUIDField()
    contract = m.ForeignKey("contracts.Contract", on_delete=m.PROTECT, null=True)
    purchase_id = m.UUIDField(null=True)
    freezes_contract = m.BooleanField(default=False)
    raised_by = m.ForeignKey("accounts.User", on_delete=m.PROTECT, related_name="raised_disputes")
    other_party = m.ForeignKey("accounts.User", on_delete=m.PROTECT, related_name="received_disputes")
    raised_from_status = m.CharField(max_length=24, blank=True)
    kind = m.CharField(max_length=24, choices=[(v, v) for v in KINDS])
    requested_outcome = m.CharField(max_length=20, null=True, choices=[(v, v) for v in OUTCOMES])
    reason = m.TextField()
    evidence = m.JSONField(default=list)
    frozen_amount_minor = m.BigIntegerField(default=0)
    currency = m.CharField(max_length=3)
    status = m.CharField(max_length=30, default="open", choices=[(v, v) for v in STATES])
    response = m.TextField(blank=True)
    response_evidence = m.JSONField(default=list)
    response_due_at = m.DateTimeField(null=True)
    decision_due_at = m.DateTimeField(null=True)
    ai_summary = m.JSONField(default=dict)
    outcome = m.CharField(max_length=20, blank=True)
    outcome_amounts = m.JSONField(default=dict)
    new_due_at = m.DateTimeField(null=True)
    resolution_reason = m.TextField(blank=True)
    decided_by = m.ForeignKey("accounts.User", on_delete=m.PROTECT, null=True, related_name="+")
    second_approver = m.ForeignKey("accounts.User", on_delete=m.PROTECT, null=True, related_name="+")
    apply_error = m.TextField(blank=True)
    resolved_at = m.DateTimeField(null=True)

    class Meta(BaseModel.Meta):
        constraints = [
            m.UniqueConstraint(fields=["contract"], condition=OPEN, name="uniq_open_contract_dispute"),
            m.CheckConstraint(
                condition=GreaterThanOrEqual(Length("reason"), 20) & LessThanOrEqual(Length("reason"), 2000),
                name="dispute_reason_length",
            ),
        ]
        indexes = [
            GinIndex(fields=["evidence"]),
            GinIndex(fields=["response_evidence"]),
            m.Index(fields=["contract", "-created_at"]),
        ]
