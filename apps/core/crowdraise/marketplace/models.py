from typing import ClassVar

from django.conf import settings
from django.contrib.postgres.indexes import GinIndex
from django.contrib.postgres.search import SearchVectorField
from django.db import models

from crowdraise.marketplace import constants as c
from crowdraise.platform.models import BaseModel, VersionedModel


class ListingStatus(models.TextChoices):
    DRAFT = "draft", "Draft"
    PENDING_REVIEW = "pending_review", "Pending review"
    PUBLISHED = "published", "Published"
    REJECTED = "rejected", "Rejected"
    SUSPENDED = "suspended", "Suspended"
    UNPUBLISHED = "unpublished", "Unpublished"


class Category(models.TextChoices):
    SOCIAL_MEDIA = "social_media", "Social media"
    OUTREACH = "outreach", "Outreach"
    CUSTOMER_SUPPORT = "customer_support", "Customer support"
    CONTENT_GENERATION = "content_generation", "Content generation"
    OTHER = "other", "Other"


class Delivery(models.TextChoices):
    PORTABLE = "portable", "Portable"
    HOSTED = "hosted", "Hosted"


class AgentListing(VersionedModel):
    """The seller's working copy. Buyers only ever see `published_version`, which is on sale unless the listing is
    `suspended`; unpublishing clears it. `version` here only guards against lost updates: it is not the number of
    the published snapshot."""

    seller = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="agent_listings")
    title = models.CharField(max_length=c.TITLE_MAX)
    category = models.CharField(max_length=20, choices=Category.choices)
    description = models.TextField(blank=True, default="")
    inputs_schema = models.JSONField(null=True, blank=True)
    outputs_schema = models.JSONField(null=True, blank=True)
    sample_results = models.JSONField(default=list, blank=True)  # [{"text"?, "image_document"?}]
    delivery = models.CharField(max_length=10, choices=Delivery.choices)
    price_minor = models.BigIntegerField(default=0)
    per_run_fee_minor = models.BigIntegerField(default=0)
    currency = models.CharField(max_length=3, default=c.CURRENCY)
    status = models.CharField(max_length=16, choices=ListingStatus.choices, default=ListingStatus.DRAFT, db_index=True)
    review_reason = models.TextField(blank=True, default="")
    submitted_at = models.DateTimeField(null=True, blank=True)  # the last submission; orders the review queue
    # What buyers search and sort by (MKT-F03), copied from the version on approval. The fields above are the seller's
    # working copy and may differ.
    live_category = models.CharField(max_length=20, blank=True, default="")
    live_delivery = models.CharField(max_length=10, blank=True, default="")
    live_price_minor = models.BigIntegerField(default=0)
    first_published_at = models.DateTimeField(null=True, blank=True)
    search_vector = SearchVectorField(null=True, editable=False)
    published_version = models.ForeignKey(
        "marketplace.AgentListingVersion", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    rating_avg = models.DecimalField(max_digits=3, decimal_places=2, null=True, blank=True)
    rating_count = models.PositiveIntegerField(default=0)
    run_count = models.PositiveIntegerField(default=0)

    class Meta(VersionedModel.Meta):
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.CheckConstraint(
                condition=models.Q(status__in=ListingStatus.values), name="marketplace_listing_status_valid"
            ),
            models.CheckConstraint(
                condition=models.Q(price_minor__gte=0, price_minor__lte=c.MAX_PRICE_MINOR),
                name="marketplace_listing_price_range",
            ),
            models.CheckConstraint(
                condition=models.Q(per_run_fee_minor=0)
                | models.Q(
                    delivery="hosted",
                    per_run_fee_minor__gte=c.MIN_RUN_FEE_MINOR,
                    per_run_fee_minor__lte=c.MAX_RUN_FEE_MINOR,
                ),
                name="marketplace_listing_run_fee_range",
            ),
        ]
        indexes: ClassVar[list[models.Index]] = [
            GinIndex(fields=["search_vector"], name="mkt_listing_search"),
            models.Index(
                fields=["live_price_minor", "id"],
                name="mkt_listing_price",
                condition=models.Q(published_version__isnull=False),
            ),
            models.Index(
                fields=["-rating_avg", "-rating_count", "-id"],
                name="mkt_listing_rating",
                condition=models.Q(published_version__isnull=False),
            ),
            models.Index(
                fields=["-first_published_at", "-id"],
                name="mkt_listing_newest",
                condition=models.Q(published_version__isnull=False),
            ),
            models.Index(
                fields=["-run_count", "-id"],
                name="mkt_listing_popular",
                condition=models.Q(published_version__isnull=False),
            ),
        ]


class HostedAgentDefinition(BaseModel):
    class Model(models.TextChoices):
        STANDARD = "standard", "Standard"
        FAST = "fast", "Fast"

    listing = models.OneToOneField(AgentListing, on_delete=models.CASCADE, related_name="hosted")
    system_prompt = models.TextField()
    tools = models.JSONField(default=list, blank=True)
    model = models.CharField(max_length=10, choices=Model.choices)
    max_tokens_per_run = models.PositiveIntegerField()


class AgentPackage(BaseModel):
    listing = models.OneToOneField(AgentListing, on_delete=models.CASCADE, related_name="package")
    document = models.ForeignKey("files.Document", on_delete=models.PROTECT, related_name="+")
    sha256 = models.CharField(max_length=64)


class AgentListingVersion(BaseModel):
    """What a buyer bought (MKT-A2). Rows are created on approval (MKT-F02) and a database trigger refuses updates."""

    listing = models.ForeignKey(AgentListing, on_delete=models.PROTECT, related_name="versions")
    version = models.PositiveIntegerField()
    content = models.JSONField()  # `services.content_of(listing)`; includes the hosted system prompt
    package_document = models.ForeignKey(
        "files.Document", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    sha256 = models.CharField(max_length=64, blank=True, default="")
    price_minor = models.BigIntegerField()
    per_run_fee_minor = models.BigIntegerField()
    currency = models.CharField(max_length=3, default=c.CURRENCY)
    published_at = models.DateTimeField()

    class Meta(BaseModel.Meta):
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(fields=["listing", "version"], name="marketplace_listing_version_unique")
        ]


class PurchaseStatus(models.TextChoices):
    PENDING = "pending", "Pending"
    PAID = "paid", "Paid"
    DELIVERED = "delivered", "Delivered"
    REFUNDED = "refunded", "Refunded"
    EXPIRED = "expired", "Expired"


class Purchase(BaseModel):
    """One buyer's right to use a version they bought (MKT-F04). Only a verified payment, or a free checkout, makes it
    `paid`. Reading it as the buyer goes through `access.require`."""

    buyer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="agent_purchases")
    listing = models.ForeignKey(AgentListing, on_delete=models.PROTECT, related_name="purchases")
    listing_version = models.ForeignKey(AgentListingVersion, on_delete=models.PROTECT, related_name="purchases")
    startup = models.ForeignKey(
        "startups.Startup", null=True, blank=True, on_delete=models.PROTECT, related_name="agent_purchases"
    )
    status = models.CharField(max_length=10, choices=PurchaseStatus.choices, default=PurchaseStatus.PENDING)
    charged = models.BooleanField(default=False)  # False when nothing was asked: the pilot, or a free agent
    amount_minor = models.BigIntegerField(default=0)  # fixed at checkout, like the version
    fee_minor = models.BigIntegerField(default=0)
    processing_cost_minor = models.BigIntegerField(default=0)
    currency = models.CharField(max_length=3, default=c.CURRENCY)
    method = models.CharField(max_length=10, blank=True, default="")
    attempt = models.PositiveIntegerField(default=0)
    payment_request_ref = models.CharField(max_length=100, blank=True, default="")
    checkout_url = models.CharField(max_length=1000, blank=True, default="")
    checkout_at = models.DateTimeField()  # the last checkout; an unpaid one expires a week later
    payment_started_at = models.DateTimeField(null=True, blank=True)  # a bank debit on its way
    charge_id = models.CharField(max_length=100, blank=True, default="", db_index=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    refundable_until = models.DateTimeField(null=True, blank=True)
    access_revoked_at = models.DateTimeField(null=True, blank=True)
    first_downloaded_at = models.DateTimeField(null=True, blank=True)  # MKT-F05
    download_count = models.PositiveIntegerField(default=0)

    class Meta(BaseModel.Meta):
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(
                fields=["buyer", "listing", "startup"],
                condition=~models.Q(status__in=["refunded", "expired"]),
                nulls_distinct=False,  # no startup is one choice, not many
                name="marketplace_purchase_one_active",
            ),
            models.CheckConstraint(
                condition=models.Q(status__in=PurchaseStatus.values), name="marketplace_purchase_status_valid"
            ),
            models.CheckConstraint(
                condition=models.Q(amount_minor__gte=0, fee_minor__gte=0, fee_minor__lte=models.F("amount_minor")),
                name="marketplace_purchase_amounts",
            ),
        ]
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=["status", "checkout_at"], name="mkt_purchase_pending"),
        ]


class CreditAccount(BaseModel):
    """A row to lock before spending (MKT-A14). It has no balance: that is the sum of the postings."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="credit_accounts")
    currency = models.CharField(max_length=3, default=c.CURRENCY)

    class Meta(BaseModel.Meta):
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(fields=["user", "currency"], name="marketplace_credit_account_unique"),
        ]


class TopUpStatus(models.TextChoices):
    PENDING = "pending", "Pending"
    PAID = "paid", "Paid"
    FAILED = "failed", "Failed"
    EXPIRED = "expired", "Expired"
    REVERSED = "reversed", "Reversed"


class CreditTopUp(BaseModel):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="credit_top_ups")
    amount_minor = models.BigIntegerField()
    currency = models.CharField(max_length=3, default=c.CURRENCY)
    status = models.CharField(max_length=10, choices=TopUpStatus.choices, default=TopUpStatus.PENDING)
    processing_cost_minor = models.BigIntegerField(default=0)
    payment_request_ref = models.CharField(max_length=100, blank=True, default="")
    checkout_url = models.CharField(max_length=1000, blank=True, default="")
    charge_id = models.CharField(max_length=100, blank=True, default="", db_index=True)
    paid_at = models.DateTimeField(null=True, blank=True)

    class Meta(BaseModel.Meta):
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.CheckConstraint(condition=models.Q(amount_minor__gt=0), name="marketplace_top_up_positive"),
        ]


class ReservationStatus(models.TextChoices):
    HELD = "held", "Held"
    CAPTURED = "captured", "Captured"
    CANCELLED = "cancelled", "Cancelled"


class CreditReservation(BaseModel):
    """Credits set aside for something that may still fail (MKT-A15)."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="credit_reservations")
    currency = models.CharField(max_length=3, default=c.CURRENCY)
    amount_minor = models.BigIntegerField()
    ref_type = models.CharField(max_length=40)
    ref_id = models.UUIDField()
    status = models.CharField(max_length=10, choices=ReservationStatus.choices, default=ReservationStatus.HELD)

    class Meta(BaseModel.Meta):
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(fields=["ref_type", "ref_id"], name="marketplace_reservation_one_per_ref"),
            models.CheckConstraint(condition=models.Q(amount_minor__gt=0), name="marketplace_reservation_positive"),
        ]
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=["user", "currency"], condition=models.Q(status="held"), name="mkt_reservation_held"),
        ]


class RunStatus(models.TextChoices):
    QUEUED = "queued", "Queued"
    RUNNING = "running", "Running"
    SUCCEEDED = "succeeded", "Succeeded"
    FAILED = "failed", "Failed"


class ChargeStatus(models.TextChoices):
    NOT_CHARGED = "not_charged", "Not charged"
    CHARGED = "charged", "Charged"
    REFUNDED = "refunded", "Refunded"


class AgentRun(BaseModel):
    """One run of a hosted agent (MKT-F07). Inputs and outputs are the buyer's: never log or show them to others."""

    purchase = models.ForeignKey(Purchase, on_delete=models.PROTECT, related_name="runs")
    listing_version = models.ForeignKey(AgentListingVersion, on_delete=models.PROTECT, related_name="runs")
    job_id = models.UUIDField(null=True, blank=True)
    inputs = models.JSONField()
    outputs = models.JSONField(null=True, blank=True)
    status = models.CharField(max_length=10, choices=RunStatus.choices, default=RunStatus.QUEUED)
    fee_minor = models.BigIntegerField(default=0)  # 0 when this run is free; fixed when it is queued
    currency = models.CharField(max_length=3, default=c.CURRENCY)
    charge_status = models.CharField(max_length=12, choices=ChargeStatus.choices, default=ChargeStatus.NOT_CHARGED)
    reservation = models.OneToOneField(
        CreditReservation, null=True, blank=True, on_delete=models.PROTECT, related_name="run"
    )
    error_code = models.CharField(max_length=60, blank=True, default="")
    usage = models.JSONField(default=dict, blank=True)  # {"input_tokens", "output_tokens"}
    model = models.CharField(max_length=100, blank=True, default="")
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta(BaseModel.Meta):
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=["purchase", "-created_at"], name="mkt_run_purchase"),
        ]


class Review(BaseModel):
    """One buyer's rating of a purchase they used (MKT-F08). A hidden one counts for nothing (MKT-F13)."""

    listing = models.ForeignKey(AgentListing, on_delete=models.PROTECT, related_name="reviews")
    purchase = models.OneToOneField(Purchase, on_delete=models.PROTECT, related_name="review")
    buyer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="agent_reviews")
    rating = models.PositiveSmallIntegerField()
    text = models.TextField(blank=True, default="")
    edited_at = models.DateTimeField(null=True, blank=True)
    hidden_at = models.DateTimeField(null=True, blank=True)
    hidden_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    hidden_reason = models.CharField(max_length=c.HIDE_REASON_MAX, blank=True, default="")

    class Meta(BaseModel.Meta):
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.CheckConstraint(condition=models.Q(rating__gte=1, rating__lte=5), name="marketplace_review_rating"),
        ]
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=["listing", "-created_at"], name="mkt_review_listing"),
        ]


class SellerAccount(BaseModel):
    """A row to lock while a payout is fixed (MKT-F09). The balance is the postings on `marketplace_payable`."""

    seller = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="seller_accounts")
    currency = models.CharField(max_length=3, default=c.CURRENCY)

    class Meta(BaseModel.Meta):
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(fields=["seller", "currency"], name="marketplace_seller_account_unique"),
        ]


class SellerPayoutStatus(models.TextChoices):
    PENDING = "pending", "Pending"
    TRANSFERRED = "transferred", "Transferred"
    FAILED = "failed", "Failed"


class SellerPayout(BaseModel):
    """A week's earnings on their way to the seller: first a transfer, then MILE's bank payout (MKT-F09)."""

    seller = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="seller_payouts")
    period_start = models.DateField()  # the Monday of the week it was made in
    amount_minor = models.BigIntegerField()
    currency = models.CharField(max_length=3, default=c.CURRENCY)
    status = models.CharField(max_length=12, choices=SellerPayoutStatus.choices, default=SellerPayoutStatus.PENDING)
    transfer_ref = models.CharField(max_length=100, blank=True, default="")
    attempts = models.PositiveSmallIntegerField(default=0)
    key_version = models.PositiveSmallIntegerField(default=0)  # bumped after a definite provider failure
    last_error = models.CharField(max_length=200, blank=True, default="")
    transferred_at = models.DateTimeField(null=True, blank=True)

    class Meta(BaseModel.Meta):
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(
                fields=["seller", "currency", "period_start"], name="marketplace_seller_payout_one_per_week"
            ),
            models.CheckConstraint(condition=models.Q(amount_minor__gt=0), name="marketplace_seller_payout_positive"),
        ]


class RefundStatus(models.TextChoices):
    PENDING = "pending", "Pending"
    SUCCEEDED = "succeeded", "Succeeded"
    FAILED = "failed", "Failed"  # an Admin confirms the next try through a MoneyRetryRequest


class RefundCause(models.TextChoices):
    BUYER_REQUEST = "buyer_request", "Buyer request"
    DISPUTE = "dispute", "Dispute"
    ADMIN = "admin", "Admin"


class MarketplaceRefund(BaseModel):
    """The full price going back to the buyer (MKT-F10). Access has ended before this row exists."""

    purchase = models.ForeignKey(Purchase, on_delete=models.PROTECT, related_name="refunds")
    amount_minor = models.BigIntegerField()  # 0 for a free purchase
    currency = models.CharField(max_length=3, default=c.CURRENCY)
    status = models.CharField(max_length=10, choices=RefundStatus.choices, default=RefundStatus.PENDING)
    cause = models.CharField(max_length=14, choices=RefundCause.choices)
    reason = models.TextField(blank=True, default="")
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    provider_ref = models.CharField(max_length=100, blank=True, default="", db_index=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    key_version = models.PositiveSmallIntegerField(default=0)
    last_error = models.CharField(max_length=200, blank=True, default="")
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta(BaseModel.Meta):
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(
                fields=["purchase"], condition=~models.Q(status="failed"), name="marketplace_refund_one_per_purchase"
            ),
        ]


class DecisionStatus(models.TextChoices):
    PENDING = "pending", "Pending"
    APPLIED = "applied", "Applied"


class PurchaseDecision(BaseModel):
    """What an Admin decided on a purchase dispute (MKT-F13); one per dispute, so a repeat changes nothing."""

    dispute = models.OneToOneField("disputes.Dispute", on_delete=models.PROTECT, related_name="purchase_decision")
    purchase = models.ForeignKey(Purchase, on_delete=models.PROTECT, related_name="decisions")
    outcome = models.CharField(max_length=20)
    status = models.CharField(max_length=10, choices=DecisionStatus.choices, default=DecisionStatus.PENDING)
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    reason = models.TextField()
