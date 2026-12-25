from typing import Any, ClassVar

from django.conf import settings
from django.db import models
from django.db.models.functions import Length
from django.db.models.lookups import GreaterThanOrEqual

from crowdraise.platform.models import BaseModel


class DealStatus(models.TextChoices):
    OPEN = "open", "Open"
    SUMMARY_PENDING = "summary_pending", "Summary pending"
    AGREED = "agreed", "Agreed"
    CONTRACTING = "contracting", "Contracting"
    CONTRACTED = "contracted", "Contracted"
    ABANDONED = "abandoned", "Abandoned"


class Party(models.TextChoices):
    FOUNDER = "founder", "Founder"
    INVESTOR = "investor", "Investor"


class Deal(BaseModel):
    """One negotiation per (startup, investor). Status changes go through `deals.status.transition` only."""

    startup = models.ForeignKey("startups.Startup", on_delete=models.PROTECT, related_name="deals")
    founder = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="deals_as_founder")
    investor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="deals_as_investor")
    status = models.CharField(max_length=20, choices=DealStatus.choices, default=DealStatus.OPEN, db_index=True)
    version = models.PositiveIntegerField(default=1)
    abandoned_by = models.CharField(max_length=10, choices=Party.choices, null=True, blank=True)
    abandoned_reason = models.TextField(null=True, blank=True)
    abandoned_at = models.DateTimeField(null=True, blank=True)
    contract_id = models.UUIDField(null=True, blank=True)
    # Counters used by NEGO-F02 (messages), F03 (read receipts) and F09 (extraction); created now so the hot table
    # needs no later migration.
    last_message_seq = models.PositiveIntegerField(default=0)
    founder_last_read_seq = models.PositiveIntegerField(default=0)
    investor_last_read_seq = models.PositiveIntegerField(default=0)
    extracted_up_to_seq = models.PositiveIntegerField(default=0)

    class Meta(BaseModel.Meta):
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(fields=["startup", "investor"], name="deals_unique_startup_investor"),
            models.CheckConstraint(
                condition=~models.Q(founder=models.F("investor")), name="deals_founder_not_investor"
            ),
        ]
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=["investor", "status"]),
            models.Index(fields=["founder", "status"]),
        ]

    def __str__(self) -> str:
        return f"Deal {self.pk} ({self.status})"


class SenderKind(models.TextChoices):
    FOUNDER = "founder", "Founder"
    INVESTOR = "investor", "Investor"
    ORCHESTRATOR = "orchestrator", "Orchestrator"
    SYSTEM = "system", "System"


MODERATION_FIELDS = frozenset({"moderation_hidden_at", "moderation_reason", "updated_at"})


class DealMessage(BaseModel):
    """One shared chat message. Immutable: only the moderation fields ever change and rows are never deleted."""

    deal = models.ForeignKey(Deal, on_delete=models.PROTECT, related_name="messages")
    sender = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )  # null for orchestrator and system messages
    sender_kind = models.CharField(max_length=12, choices=SenderKind.choices)
    body = models.TextField()
    seq = models.PositiveIntegerField()
    client_id = models.UUIDField(null=True, blank=True)
    meta = models.JSONField(default=dict, blank=True)
    moderation_hidden_at = models.DateTimeField(null=True, blank=True)
    moderation_reason = models.TextField(null=True, blank=True)

    class Meta(BaseModel.Meta):
        ordering: ClassVar[tuple[str, ...]] = ("seq",)
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(fields=["deal", "seq"], name="deals_message_unique_seq"),
            models.UniqueConstraint(
                fields=["deal", "sender", "client_id"],
                condition=models.Q(client_id__isnull=False),
                name="deals_message_unique_client_id",
            ),
            models.CheckConstraint(
                condition=GreaterThanOrEqual(Length("body"), 1), name="deals_message_body_not_empty"
            ),
        ]

    @property
    def hidden(self) -> bool:
        return self.moderation_hidden_at is not None

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            fields = kwargs.get("update_fields")
            if fields is None or not set(fields) <= MODERATION_FIELDS:
                raise ValueError("Deal messages are immutable; only the moderation fields can change.")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ValueError("Deal messages cannot be deleted.")


class TermState(models.TextChoices):
    PENDING = "pending", "Pending"
    UNDER_DISCUSSION = "under_discussion", "Under discussion"
    CONFIRMED = "confirmed", "Confirmed"


class Proposer(models.TextChoices):
    FOUNDER = "founder", "Founder"
    INVESTOR = "investor", "Investor"
    ORCHESTRATOR = "orchestrator", "Orchestrator"


class Term(BaseModel):
    """One shared deal term (UIFR7.2). `confirmed` is set only by NEGO-F05 when both parties agreed this version."""

    deal = models.ForeignKey(Deal, on_delete=models.CASCADE, related_name="terms")
    key = models.CharField(max_length=40)
    value = models.JSONField()
    state = models.CharField(max_length=20, choices=TermState.choices, default=TermState.PENDING)
    proposed_by = models.CharField(max_length=12, choices=Proposer.choices)
    version = models.PositiveIntegerField(default=1)
    founder_agreed_version = models.PositiveIntegerField(null=True, blank=True)
    investor_agreed_version = models.PositiveIntegerField(null=True, blank=True)
    discussion_count = models.PositiveIntegerField(default=0)
    discussion_started_at = models.DateTimeField(null=True, blank=True)
    last_changed_at = models.DateTimeField(auto_now_add=True)

    class Meta(BaseModel.Meta):
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(fields=["deal", "key"], name="deals_term_unique_key")
        ]


class Direction(models.TextChoices):
    MIN = "min", "At least"
    MAX = "max", "At most"


class PrivatePosition(BaseModel):
    """A party's confidential limit for one numeric term (SEC-3). Read only through `deals.positions`.

    `min` = "I need at least this"; `max` = "I can accept at most this". Never register this model in the admin.
    """

    deal = models.ForeignKey(Deal, on_delete=models.CASCADE, related_name="positions")
    party = models.CharField(max_length=10, choices=Party.choices)
    term_key = models.CharField(max_length=40)
    limit_value = models.DecimalField(max_digits=20, decimal_places=4)
    direction = models.CharField(max_length=3, choices=Direction.choices)

    class Meta(BaseModel.Meta):
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(fields=["deal", "party", "term_key"], name="deals_position_unique")
        ]

    def __repr__(self) -> str:
        return f"<PrivatePosition {self.party} {self.term_key}>"

    __str__ = __repr__


class AgentRun(BaseModel):
    """One run of a party's private deal agent (NEGO-F08). Bookkeeping for limits; never shown to the other party."""

    class Trigger(models.TextChoices):
        ON_DEMAND = "on_demand", "On demand"
        AUTO = "auto", "Automatic"

    class Status(models.TextChoices):
        QUEUED = "queued", "Queued"
        RUNNING = "running", "Running"
        SUCCEEDED = "succeeded", "Succeeded"
        FAILED = "failed", "Failed"

    deal = models.ForeignKey(Deal, on_delete=models.CASCADE, related_name="agent_runs")
    party = models.CharField(max_length=10, choices=Party.choices)
    trigger = models.CharField(max_length=10, choices=Trigger.choices)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.QUEUED)
    error_code = models.CharField(max_length=60, null=True, blank=True)
    focus = models.TextField(null=True, blank=True)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta(BaseModel.Meta):
        indexes: ClassVar[list[models.Index]] = [models.Index(fields=["deal", "party", "status"])]


class AgentOutput(BaseModel):
    """What a party's agent produced. Private to the party (SEC-3): read only through `deals.agent.outputs_for_party`.
    Never register in the admin."""

    class Kind(models.TextChoices):
        ANALYSIS = "analysis", "Analysis"
        FLAG = "flag", "Flag"
        SUGGESTION = "suggestion", "Suggestion"
        DEADLOCK_NOTE = "deadlock_note", "Deadlock note"

    class Status(models.TextChoices):
        SHOWN = "shown", "Shown"
        USED = "used", "Used"
        DISMISSED = "dismissed", "Dismissed"

    deal = models.ForeignKey(Deal, on_delete=models.CASCADE, related_name="agent_outputs")
    party = models.CharField(max_length=10, choices=Party.choices)
    run = models.ForeignKey(AgentRun, null=True, blank=True, on_delete=models.SET_NULL, related_name="outputs")
    kind = models.CharField(max_length=14, choices=Kind.choices)
    content = models.JSONField()
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.SHOWN)
    used_at = models.DateTimeField(null=True, blank=True)
    ai_generated = models.BooleanField(default=False)
    ai_model = models.CharField(max_length=100, null=True, blank=True)
    ai_prompt_version = models.CharField(max_length=100, null=True, blank=True)

    class Meta(BaseModel.Meta):
        indexes: ClassVar[list[models.Index]] = [models.Index(fields=["deal", "party", "kind"])]


class DealDeadlockEpisode(BaseModel):
    """One stretch in which a term is stuck (NEGO-F10). Bookkeeping only: never exposed by an endpoint, and `result` is
    one bit that must not reach audit entries, logs or notifications."""

    class ClosedReason(models.TextChoices):
        CONFIRMED = "confirmed", "Confirmed"
        VALUE_CHANGED = "value_changed", "Value changed"
        REMOVED = "removed", "Removed"

    class Result(models.TextChoices):
        OVERLAP = "overlap", "Overlap"
        NO_OVERLAP = "no_overlap", "No overlap"

    deal = models.ForeignKey(Deal, on_delete=models.CASCADE, related_name="deadlock_episodes")
    term_key = models.CharField(max_length=40)
    number = models.PositiveIntegerField()
    opened_at = models.DateTimeField()
    closed_at = models.DateTimeField(null=True, blank=True)
    closed_reason = models.CharField(max_length=14, choices=ClosedReason.choices, null=True, blank=True)
    nudged_at = models.DateTimeField(null=True, blank=True)
    checked_at = models.DateTimeField(null=True, blank=True)
    result = models.CharField(max_length=10, choices=Result.choices, null=True, blank=True)

    class Meta(BaseModel.Meta):
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(fields=["deal", "term_key", "number"], name="deals_episode_unique_number"),
            models.UniqueConstraint(
                fields=["deal", "term_key"],
                condition=models.Q(closed_at__isnull=True),
                name="deals_episode_one_open",
            ),
        ]


class DealSummary(BaseModel):
    """The versioned Deal Summary both parties confirm (NEGO-F12, §8.5.4). Shared data; never holds positions."""

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        CONFIRMED = "confirmed", "Confirmed"
        SUPERSEDED = "superseded", "Superseded"

    class ReviewStatus(models.TextChoices):
        NOT_RUN = "not_run", "Not run"
        PENDING = "pending", "Pending"
        COMPLETE = "complete", "Complete"
        LLM_UNAVAILABLE = "llm_unavailable", "LLM unavailable"

    class SupersededReason(models.TextChoices):
        NEW_VERSION = "new_version", "New version"
        TERMS_CHANGED = "terms_changed", "Terms changed"
        CHANGES_REQUESTED = "changes_requested", "Changes requested"
        REOPENED = "reopened", "Reopened"

    deal = models.ForeignKey(Deal, on_delete=models.CASCADE, related_name="summaries")
    version = models.PositiveIntegerField()
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.DRAFT)
    terms = models.JSONField(default=dict)
    term_sources = models.JSONField(default=dict)
    unconfirmed_terms = models.JSONField(default=list)
    conflicts = models.JSONField(default=list)
    fees = models.JSONField(null=True, blank=True)
    fee_rates = models.JSONField(default=dict)
    source_hash = models.TextField()
    founder_confirmed_at = models.DateTimeField(null=True, blank=True)
    investor_confirmed_at = models.DateTimeField(null=True, blank=True)
    review_status = models.CharField(max_length=16, choices=ReviewStatus.choices, default=ReviewStatus.NOT_RUN)
    review_findings = models.JSONField(default=list)
    created_by_party = models.CharField(max_length=10, choices=Party.choices)
    superseded_reason = models.CharField(max_length=20, choices=SupersededReason.choices, null=True, blank=True)
    changes_message = models.TextField(null=True, blank=True)
    changes_requested_by = models.CharField(max_length=10, choices=Party.choices, null=True, blank=True)

    class Meta(BaseModel.Meta):
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(fields=["deal", "version"], name="deals_summary_unique_version"),
            models.UniqueConstraint(
                fields=["deal"], condition=models.Q(status="draft"), name="deals_summary_one_draft"
            ),
        ]


class DealOffer(BaseModel):
    """Structured investment offer / counteroffer with automatic proportional equity calculation."""

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        ACCEPTED = "accepted", "Accepted"
        REJECTED = "rejected", "Rejected"
        COUNTERED = "countered", "Countered"
        SUPERSEDED = "superseded", "Superseded"

    deal = models.ForeignKey(Deal, on_delete=models.CASCADE, related_name="offers")
    version = models.PositiveIntegerField()
    proposed_by = models.CharField(max_length=10, choices=Party.choices)
    investment_amount_minor = models.BigIntegerField()
    currency = models.CharField(max_length=3, default="USD")
    auto_calculated_equity_pct = models.DecimalField(max_digits=7, decimal_places=4, null=True, blank=True)
    equity_pct = models.DecimalField(max_digits=7, decimal_places=4)
    is_custom_equity = models.BooleanField(default=False)
    note = models.TextField(blank=True, default="")
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING, db_index=True)
    responded_by = models.CharField(max_length=10, choices=Party.choices, null=True, blank=True)
    responded_at = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.TextField(blank=True, default="")

    class Meta(BaseModel.Meta):
        ordering: ClassVar[tuple[str, ...]] = ("-version",)
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(fields=["deal", "version"], name="deals_offer_unique_version"),
            models.CheckConstraint(
                condition=models.Q(investment_amount_minor__gte=1),
                name="deals_offer_positive_amount",
            ),
        ]
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=["deal", "status"]),
        ]
