import uuid
from typing import ClassVar

from django.conf import settings
from django.db import models
from django.db.models.functions import Upper

from crowdraise.contracts import constants as c
from crowdraise.platform.models import BaseModel

_STATE_CHOICES = [(s, s) for s in c.STATES]
_TERMINAL_SQL = ", ".join(f"'{s}'" for s in c.TERMINAL)


class Contract(BaseModel):
    """One contract per agreed deal. Agreed terms are immutable (DB trigger); `status` changes only through the
    CNTR-F02 engine. Optimistic concurrency is `status_version` (CNTR-A2), not `VersionedModel`."""

    deal = models.ForeignKey("deals.Deal", on_delete=models.PROTECT, related_name="contracts")
    summary_version = models.PositiveIntegerField()
    version = models.PositiveIntegerField(default=1)
    title = models.CharField(max_length=200)
    clauses = models.JSONField(default=list, blank=True)
    terms_snapshot = models.JSONField()
    currency = models.CharField(max_length=3)
    funding_mode = models.CharField(max_length=10, choices=[(m, m) for m in c.FUNDING_MODES])
    status = models.CharField(max_length=24, choices=_STATE_CHOICES, default=c.DRAFT)
    status_version = models.PositiveIntegerField(default=1)
    cooling_off_days = models.PositiveSmallIntegerField(default=c.DEFAULT_COOLING_OFF_DAYS)
    cooling_off_started_at = models.DateTimeField(null=True, blank=True)
    cooling_off_ends_at = models.DateTimeField(null=True, blank=True)
    term_end_date = models.DateField(null=True, blank=True)
    esign_envelope_id = models.CharField(max_length=100, blank=True)
    review_report = models.JSONField(default=dict, blank=True)
    founder = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="contracts_as_founder")
    investor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="contracts_as_investor"
    )
    startup = models.ForeignKey("startups.Startup", on_delete=models.PROTECT, related_name="contracts")
    template_key = models.CharField(max_length=100, blank=True)
    template_version = models.PositiveIntegerField(null=True, blank=True)
    on_hold = models.BooleanField(default=False)
    hold_reason = models.TextField(blank=True)
    hold_source = models.CharField(max_length=20, blank=True)

    class Meta(BaseModel.Meta):
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(
                fields=["deal"],
                condition=~models.Q(status__in=c.TERMINAL),
                name="uniq_open_contract_per_deal",
            ),
            models.CheckConstraint(condition=models.Q(status__in=c.STATES), name="contract_status_valid"),
            models.CheckConstraint(
                condition=models.Q(cooling_off_days__gte=0, cooling_off_days__lte=c.MAX_COOLING_OFF_DAYS),
                name="contract_cooling_off_days_range",
            ),
            models.CheckConstraint(
                condition=models.Q(currency=Upper("currency")),
                name="contract_currency_upper",
            ),
        ]
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=["founder", "status"], name="contract_founder_status_idx"),
            models.Index(fields=["investor", "status"], name="contract_investor_status_idx"),
            models.Index(
                fields=["cooling_off_ends_at"],
                condition=models.Q(status=c.COOLING_OFF),
                name="contract_cooling_ends_idx",
            ),
        ]

    def __str__(self) -> str:
        return f"Contract {self.pk} ({self.status})"


class ContractTransition(models.Model):
    """History of one contract. Rows are written by the creation service and the CNTR-F02 engine."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    contract = models.ForeignKey(Contract, on_delete=models.CASCADE, related_name="transitions")
    from_status = models.CharField(max_length=24, null=True, blank=True)
    to_status = models.CharField(max_length=24)
    event = models.CharField(max_length=40)
    actor_kind = models.CharField(max_length=10, choices=[(k, k) for k in c.ACTOR_KINDS])
    actor_id = models.UUIDField(null=True, blank=True)
    reason = models.CharField(max_length=2000, blank=True)
    detail = models.JSONField(default=dict)
    status_version = models.PositiveIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(fields=["contract", "status_version"], name="contract_transition_unique_version"),
        ]
        ordering: ClassVar[tuple[str, ...]] = ("status_version",)


class TerminationRequest(BaseModel):
    contract = models.ForeignKey(Contract, on_delete=models.CASCADE)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    reason = models.CharField(max_length=2000)
    founder_agreed_at = models.DateTimeField(null=True)
    investor_agreed_at = models.DateTimeField(null=True)
    status = models.CharField(
        max_length=10, default="pending", choices=[(v, v) for v in ("pending", "executed", "cancelled")]
    )
    ended_reason = models.CharField(
        max_length=13, blank=True, choices=[(v, v) for v in ("executed", "expired", "state_changed")]
    )
    expires_at = models.DateTimeField()

    class Meta(BaseModel.Meta):
        constraints = [
            models.UniqueConstraint(
                fields=["contract"], condition=models.Q(status="pending"), name="uniq_pending_termination"
            ),
        ]
        indexes = [
            models.Index(fields=["expires_at"], condition=models.Q(status="pending"), name="termination_due_idx")
        ]


class ReleaseAuthorization(BaseModel):
    contract = models.ForeignKey(Contract, on_delete=models.PROTECT)
    milestone_id = models.UUIDField()
    amount_minor = models.BigIntegerField()
    currency = models.CharField(max_length=3)
    token_hash = models.CharField(max_length=64, unique=True)
    dispute = models.ForeignKey("disputes.Dispute", on_delete=models.PROTECT, null=True)
    issued_at = models.DateTimeField()
    expires_at = models.DateTimeField()
    consumed_at = models.DateTimeField(null=True)
    revoked_at = models.DateTimeField(null=True)

    class Meta(BaseModel.Meta):
        constraints = [
            models.CheckConstraint(condition=models.Q(amount_minor__gt=0), name="release_auth_amount_positive")
        ]
        indexes = [models.Index(fields=["contract", "milestone_id"], name="release_auth_milestone_idx")]


class ContractHold(BaseModel):
    contract = models.ForeignKey(Contract, on_delete=models.CASCADE)
    source = models.CharField(max_length=20, choices=[(value, value) for value in c.HOLD_SOURCES])
    reason = models.TextField()
    set_by_kind = models.CharField(max_length=10, choices=[(value, value) for value in c.ACTOR_KINDS])
    set_by_id = models.UUIDField(null=True)
    set_at = models.DateTimeField()
    cleared_at = models.DateTimeField(null=True)
    cleared_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True)
    clear_reason = models.TextField(blank=True)

    class Meta(BaseModel.Meta):
        constraints = [
            models.UniqueConstraint(
                fields=["contract", "source"],
                condition=models.Q(cleared_at__isnull=True),
                name="uniq_active_contract_hold",
            ),
        ]
