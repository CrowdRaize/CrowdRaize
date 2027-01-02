from typing import Any, ClassVar

from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from crowdraise.accounts.models import User
from crowdraise.ledger.models import Posting
from crowdraise.marketplace import browse, buying, refunds, review, schema_subset, services
from crowdraise.marketplace import constants as c
from crowdraise.marketplace.access import USABLE
from crowdraise.marketplace.models import (
    AgentListing,
    AgentListingVersion,
    AgentPackage,
    AgentRun,
    Category,
    CreditTopUp,
    Delivery,
    HostedAgentDefinition,
    MarketplaceRefund,
    Purchase,
    Review,
)

# --- Input --------------------------------------------------------------------------------------------------------


@extend_schema_field(OpenApiTypes.OBJECT)
class SubsetSchemaField(serializers.JSONField):
    """A JSON Schema inside `schema_subset`."""

    def to_internal_value(self, data: Any) -> Any:
        try:
            schema_subset.validate(data)
        except schema_subset.SchemaSubsetError as exc:
            raise serializers.ValidationError(str(exc)) from exc
        return data


class StrictSerializer(serializers.Serializer[Any]):
    """Refuses unknown fields, so a misspelt one is not silently ignored."""

    def to_internal_value(self, data: Any) -> dict[str, Any]:
        if isinstance(data, dict):
            unknown = set(data) - set(self.fields)
            if unknown:
                raise serializers.ValidationError({str(name): ["Unknown field."] for name in sorted(unknown, key=str)})
        result: dict[str, Any] = super().to_internal_value(data)
        return result


class SampleResultSerializer(StrictSerializer):
    text = serializers.CharField(required=False, max_length=c.SAMPLE_TEXT_MAX)
    image_document = serializers.UUIDField(required=False, help_text="A clean PNG or JPEG upload of kind `other`.")

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        if not attrs:
            raise serializers.ValidationError("Add a text or an image.")
        return attrs


class HostedDefinitionInputSerializer(StrictSerializer):
    system_prompt = serializers.CharField(min_length=c.PROMPT_MIN, max_length=c.PROMPT_MAX)
    tools = serializers.ListField(child=serializers.ChoiceField(choices=c.TOOLS), max_length=len(c.TOOLS))
    model = serializers.ChoiceField(choices=HostedAgentDefinition.Model.choices)
    max_tokens_per_run = serializers.IntegerField(min_value=c.RUN_TOKENS_MIN, max_value=c.RUN_TOKENS_MAX)

    def validate_tools(self, value: list[str]) -> list[str]:
        if len(set(value)) != len(value):
            raise serializers.ValidationError("Each tool can be listed once.")
        return value


class ListingInputSerializer(StrictSerializer):
    """Price limits, the delivery rules and file checks need the whole listing, so they are in `services`."""

    title = serializers.CharField(min_length=c.TITLE_MIN, max_length=c.TITLE_MAX)
    category = serializers.ChoiceField(choices=Category.choices)
    delivery = serializers.ChoiceField(choices=Delivery.choices)
    description = serializers.CharField(required=False, allow_blank=True, max_length=c.DESCRIPTION_MAX)
    inputs_schema = SubsetSchemaField(required=False)
    outputs_schema = SubsetSchemaField(required=False)
    sample_results = serializers.ListField(child=SampleResultSerializer(), required=False, max_length=c.SAMPLES_MAX)
    price_minor = serializers.IntegerField(
        required=False,
        min_value=0,
        max_value=c.MAX_PRICE_MINOR,
        help_text="0 (free), or `MKT_MIN_PRICE_MINOR` to 1,000,000 cents.",
    )
    per_run_fee_minor = serializers.IntegerField(
        required=False,
        min_value=0,
        max_value=c.MAX_RUN_FEE_MINOR,
        help_text="0, or 10 to 100,000 cents. Hosted agents only.",
    )
    currency = serializers.ChoiceField(choices=[c.CURRENCY], required=False)
    hosted = HostedDefinitionInputSerializer(required=False, help_text="Hosted agents only; replaced as a whole.")
    package_document = serializers.UUIDField(
        required=False, help_text="Portable agents only: a clean upload of kind `agent_package`."
    )


class ListingPatchSerializer(ListingInputSerializer):
    title = serializers.CharField(required=False, min_length=c.TITLE_MIN, max_length=c.TITLE_MAX)
    category = serializers.ChoiceField(required=False, choices=Category.choices)
    delivery = serializers.ChoiceField(required=False, choices=Delivery.choices)
    version = serializers.IntegerField(min_value=1, help_text="The `version` you read; 409 when it has changed since.")


# --- Output -------------------------------------------------------------------------------------------------------


class PublishedVersionSerializer(serializers.ModelSerializer[AgentListingVersion]):
    class Meta:
        model = AgentListingVersion
        fields: tuple[str, ...] = ("version", "price_minor", "per_run_fee_minor", "currency", "published_at")
        read_only_fields: tuple[str, ...] = fields


class SellerListingCardSerializer(serializers.ModelSerializer[AgentListing]):
    published_version = PublishedVersionSerializer(
        read_only=True, allow_null=True, help_text="What buyers see now; null when nothing is on sale."
    )

    class Meta:
        model = AgentListing
        fields: tuple[str, ...] = (
            "id", "title", "category", "delivery", "status", "price_minor", "per_run_fee_minor", "currency",
            "review_reason", "published_version", "rating_avg", "rating_count", "run_count", "version", "created_at",
            "updated_at",
        )  # fmt: skip
        read_only_fields: tuple[str, ...] = fields


class SampleResultViewSerializer(serializers.Serializer[Any]):
    text = serializers.CharField(required=False)
    image_document = serializers.UUIDField(required=False)


class HostedDefinitionSerializer(serializers.ModelSerializer[HostedAgentDefinition]):
    tools = serializers.ListField(child=serializers.ChoiceField(choices=c.TOOLS), read_only=True)

    class Meta:
        model = HostedAgentDefinition
        fields = ("system_prompt", "tools", "model", "max_tokens_per_run")
        read_only_fields = fields


class PackageSerializer(serializers.ModelSerializer[AgentPackage]):
    document = serializers.UUIDField(source="document_id", read_only=True)
    filename = serializers.CharField(source="document.filename", read_only=True)
    size_bytes = serializers.IntegerField(source="document.size", read_only=True)
    scan_status = serializers.CharField(source="document.scan_status", read_only=True)

    class Meta:
        model = AgentPackage
        fields = ("document", "filename", "size_bytes", "sha256", "scan_status")
        read_only_fields = fields


class SellerListingSerializer(SellerListingCardSerializer):
    """The seller's own view: the only one that shows the system prompt and the package."""

    inputs_schema = serializers.DictField(read_only=True, allow_null=True)
    outputs_schema = serializers.DictField(read_only=True, allow_null=True)
    sample_results = SampleResultViewSerializer(many=True, read_only=True)
    hosted = serializers.SerializerMethodField()
    package = serializers.SerializerMethodField()
    has_unpublished_changes = serializers.SerializerMethodField(
        help_text="The listing differs from what buyers see (always true while nothing is on sale)."
    )

    class Meta(SellerListingCardSerializer.Meta):
        fields = (
            *SellerListingCardSerializer.Meta.fields,
            "description", "inputs_schema", "outputs_schema", "sample_results", "hosted", "package",
            "has_unpublished_changes",
        )  # fmt: skip
        read_only_fields = fields

    @extend_schema_field(HostedDefinitionSerializer(allow_null=True))
    def get_hosted(self, listing: AgentListing) -> Any:
        hosted = services.hosted_of(listing)
        return None if hosted is None else HostedDefinitionSerializer(hosted).data

    @extend_schema_field(PackageSerializer(allow_null=True))
    def get_package(self, listing: AgentListing) -> Any:
        package = services.package_of(listing)
        return None if package is None else PackageSerializer(package).data

    def get_has_unpublished_changes(self, listing: AgentListing) -> bool:
        return services.has_unpublished_changes(listing)


# --- MKT-F02: Admin review ----------------------------------------------------------------------------------------


class SellerSummarySerializer(serializers.ModelSerializer[User]):
    class Meta:
        model = User
        fields = ("id", "full_name", "status")
        read_only_fields = fields


class AdminListingCardSerializer(SellerListingCardSerializer):
    seller = SellerSummarySerializer(read_only=True)

    class Meta(SellerListingCardSerializer.Meta):
        fields = (*SellerListingCardSerializer.Meta.fields, "seller", "submitted_at")
        read_only_fields = fields


class PublishedVersionContentSerializer(PublishedVersionSerializer):
    content = serializers.DictField(
        read_only=True, help_text="The snapshot buyers have, with the same field names as the listing."
    )
    package_document = serializers.UUIDField(source="package_document_id", read_only=True, allow_null=True)

    class Meta(PublishedVersionSerializer.Meta):
        fields = (*PublishedVersionSerializer.Meta.fields, "content", "package_document", "sha256")
        read_only_fields = fields


class AdminListingSerializer(SellerListingSerializer):
    """Everything a reviewer compares: the submitted listing beside the version on sale."""

    seller = SellerSummarySerializer(read_only=True)
    published_version = PublishedVersionContentSerializer(read_only=True, allow_null=True)

    class Meta(SellerListingSerializer.Meta):
        fields = (*SellerListingSerializer.Meta.fields, "seller", "submitted_at")
        read_only_fields = fields


class DecisionSerializer(StrictSerializer):
    decision = serializers.ChoiceField(choices=review.DECISIONS)
    reason = serializers.CharField(
        required=False,
        allow_blank=True,
        default="",
        max_length=c.REASON_MAX,
        help_text="10 to 2,000 characters, required to reject or suspend. The seller sees it.",
    )
    version = serializers.IntegerField(
        required=False,
        min_value=1,
        help_text="The listing's `version` you reviewed. Send it, so a listing changed since then is not approved.",
    )


# --- MKT-F03: browsing --------------------------------------------------------------------------------------------


class ListingCardSerializer(serializers.Serializer[Any]):
    id = serializers.UUIDField()
    title = serializers.CharField()
    category = serializers.CharField()
    delivery = serializers.CharField()
    price_minor = serializers.IntegerField()
    per_run_fee_minor = serializers.IntegerField()
    currency = serializers.CharField()
    display = serializers.CharField(allow_null=True, help_text="Show this instead of the prices when it is set.")
    rating_avg = serializers.DecimalField(max_digits=3, decimal_places=2)
    rating_count = serializers.IntegerField()
    run_count = serializers.IntegerField()
    seller_name = serializers.CharField()


class ListingPageSerializer(serializers.Serializer[Any]):
    results = ListingCardSerializer(many=True)
    next_cursor = serializers.CharField(allow_null=True)


class SampleViewSerializer(serializers.Serializer[Any]):
    text = serializers.CharField(allow_null=True)
    image_url = serializers.CharField(allow_null=True, help_text="Works for 5 minutes.")


class SellerProfileSerializer(serializers.Serializer[Any]):
    id = serializers.UUIDField()
    name = serializers.CharField()
    headline = serializers.CharField()
    listing_count = serializers.IntegerField()


class ViewerSerializer(serializers.Serializer[Any]):
    owns = serializers.BooleanField()
    purchase_id = serializers.UUIDField(allow_null=True)
    can_buy = serializers.BooleanField()
    reason = serializers.CharField(
        allow_null=True,
        help_text="`own_listing`, `already_purchased`, `country_required`, `country_not_supported`, `state_required`.",
    )


class ReviewSerializer(serializers.ModelSerializer[Review]):
    author = serializers.SerializerMethodField()

    class Meta:
        model = Review
        fields = ("id", "rating", "text", "author", "created_at", "edited_at")
        read_only_fields = fields

    def get_author(self, review: Review) -> str:
        return review.buyer.full_name or "A buyer"


class ReviewPageSerializer(serializers.Serializer[Any]):
    results = ReviewSerializer(many=True)
    next_cursor = serializers.CharField(allow_null=True)


class ListingDetailSerializer(ListingCardSerializer):
    description = serializers.CharField()
    inputs_schema = serializers.DictField()
    outputs_schema = serializers.DictField()
    samples = SampleViewSerializer(many=True)
    version = serializers.IntegerField()
    published_at = serializers.DateTimeField()
    seller = SellerProfileSerializer()
    reviews = ReviewPageSerializer()
    viewer = ViewerSerializer()


# --- MKT-F04 and F05: buying and downloading ----------------------------------------------------------------------


class BuySerializer(StrictSerializer):
    startup_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    method = serializers.ChoiceField(choices=buying.METHODS, required=False, default=buying.CARD)


class CheckoutSerializer(serializers.ModelSerializer[Purchase]):
    purchase_id = serializers.UUIDField(source="id", read_only=True)
    checkout_url = serializers.SerializerMethodField(help_text="Null when nothing has to be paid.")

    class Meta:
        model = Purchase
        fields: tuple[str, ...] = ("purchase_id", "status", "checkout_url")
        read_only_fields: tuple[str, ...] = fields

    def get_checkout_url(self, purchase: Purchase) -> str | None:
        return purchase.checkout_url or None


class PurchaseSerializer(CheckoutSerializer):
    title = serializers.CharField(source="listing_version.content.title", read_only=True)
    category = serializers.CharField(source="listing_version.content.category", read_only=True)
    delivery = serializers.CharField(source="listing_version.content.delivery", read_only=True)
    version = serializers.IntegerField(source="listing_version.version", read_only=True)
    latest_version = serializers.IntegerField(
        source="listing.published_version.version", read_only=True, allow_null=True, default=None
    )
    listing_id = serializers.UUIDField(read_only=True)
    startup_id = serializers.UUIDField(read_only=True, allow_null=True)
    has_access = serializers.SerializerMethodField()
    review_id = serializers.UUIDField(source="review.pk", read_only=True, allow_null=True, default=None)

    class Meta(CheckoutSerializer.Meta):
        fields: tuple[str, ...] = (
            "id",
            "listing_id",
            "title",
            "category",
            "delivery",
            "version",
            "latest_version",
            "startup_id",
            "status",
            "has_access",
            "charged",
            "amount_minor",
            "currency",
            "checkout_url",
            "payment_started_at",
            "paid_at",
            "refundable_until",
            "first_downloaded_at",
            "review_id",
            "created_at",
        )
        read_only_fields: tuple[str, ...] = fields

    def get_has_access(self, purchase: Purchase) -> bool:
        return purchase.status in USABLE and purchase.access_revoked_at is None


class PurchaseDetailSerializer(PurchaseSerializer):
    """What the page of one bought agent needs, from the version that was bought (and that runs)."""

    description = serializers.CharField(source="listing_version.content.description", read_only=True)
    inputs_schema = serializers.DictField(source="listing_version.content.inputs_schema", read_only=True)
    outputs_schema = serializers.DictField(source="listing_version.content.outputs_schema", read_only=True)
    per_run_fee_minor = serializers.SerializerMethodField(help_text="What the next run costs; 0 during the pilot.")
    refund = serializers.SerializerMethodField(help_text="Null until a refund was asked for.")
    open_dispute_id = serializers.SerializerMethodField()

    class Meta(PurchaseSerializer.Meta):
        fields = (
            *PurchaseSerializer.Meta.fields,
            "description", "inputs_schema", "outputs_schema", "per_run_fee_minor", "refund", "open_dispute_id",
        )  # fmt: skip
        read_only_fields = fields

    def get_per_run_fee_minor(self, purchase: Purchase) -> int:
        return purchase.listing_version.per_run_fee_minor if browse.charging_enabled() else 0

    @extend_schema_field(serializers.DictField(allow_null=True))
    def get_refund(self, purchase: Purchase) -> Any:
        refund = purchase.refunds.first()
        return None if refund is None else RefundSerializer(refund).data

    @extend_schema_field(serializers.UUIDField(allow_null=True))
    def get_open_dispute_id(self, purchase: Purchase) -> Any:
        dispute = refunds.open_dispute(purchase)
        return None if dispute is None else str(dispute.pk)


class DownloadSerializer(serializers.Serializer[Any]):
    url = serializers.CharField()
    expires_at = serializers.DateTimeField()
    filename = serializers.CharField()
    sha256 = serializers.CharField()
    version = serializers.IntegerField()


# --- MKT-F06: credits ---------------------------------------------------------------------------------------------


class BalanceSerializer(serializers.Serializer[Any]):
    currency = serializers.CharField()
    amount_minor = serializers.IntegerField()
    reserved_minor = serializers.IntegerField(help_text="Held by runs that are still going.")
    available_minor = serializers.IntegerField()


class CreditsSerializer(serializers.Serializer[Any]):
    balances = BalanceSerializer(many=True)
    charging_enabled = serializers.BooleanField(help_text="False during the pilot: nothing is sold or spent.")


class TopUpInputSerializer(serializers.Serializer[Any]):
    amount_minor = serializers.IntegerField(min_value=c.MIN_TOP_UP_MINOR, max_value=c.MAX_TOP_UP_MINOR)
    currency = serializers.ChoiceField(choices=[c.CURRENCY], default=c.CURRENCY)


class TopUpSerializer(serializers.ModelSerializer[CreditTopUp]):
    top_up_id = serializers.UUIDField(source="id", read_only=True)

    class Meta:
        model = CreditTopUp
        fields = ("top_up_id", "checkout_url")
        read_only_fields = fields


class CreditHistorySerializer(serializers.ModelSerializer[Posting]):
    TYPES: ClassVar[dict[str, str]] = {"credit_top_up": "top_up", "agent_run": "agent_run", "poc_site": "poc"}

    type = serializers.SerializerMethodField(help_text="top_up, agent_run or poc.")
    is_reversal = serializers.SerializerMethodField(help_text="True when an earlier line was undone.")
    reference_id = serializers.UUIDField(source="entry.ref_id", read_only=True)

    class Meta:
        model = Posting
        fields = ("id", "type", "is_reversal", "amount_minor", "reference_id", "created_at")
        read_only_fields = fields

    def get_type(self, row: Posting) -> str:
        return self.TYPES.get(row.entry.ref_type, "other")

    def get_is_reversal(self, row: Posting) -> bool:
        return row.entry.reverses_id is not None


# --- MKT-F07: hosted runs -----------------------------------------------------------------------------------------


class ErrorSerializer(serializers.Serializer[Any]):
    code = serializers.CharField()
    message = serializers.CharField()


class RunInputSerializer(serializers.Serializer[Any]):
    inputs = serializers.DictField(help_text="Values for the listing's `inputs_schema`.")


class RunStartedSerializer(serializers.ModelSerializer[AgentRun]):
    run_id = serializers.UUIDField(source="id", read_only=True)

    class Meta:
        model = AgentRun
        fields: tuple[str, ...] = ("run_id", "job_id")
        read_only_fields: tuple[str, ...] = fields


class RunRowSerializer(serializers.ModelSerializer[AgentRun]):
    version = serializers.IntegerField(source="listing_version.version", read_only=True)
    error = serializers.SerializerMethodField(help_text="`{code, message}` of a failed run, else null.")

    class Meta:
        model = AgentRun
        fields: tuple[str, ...] = (
            "id",
            "purchase_id",
            "job_id",
            "version",
            "status",
            "fee_minor",
            "currency",
            "charge_status",
            "error",
            "created_at",
            "started_at",
            "finished_at",
        )
        read_only_fields: tuple[str, ...] = fields

    @extend_schema_field(ErrorSerializer(allow_null=True))
    def get_error(self, run: AgentRun) -> dict[str, str] | None:
        from crowdraise.marketplace.runs import ERRORS

        return {"code": run.error_code, "message": ERRORS[run.error_code]} if run.error_code else None


class RunSerializer(RunRowSerializer):
    ai_generated = serializers.SerializerMethodField()

    class Meta(RunRowSerializer.Meta):
        fields = (*RunRowSerializer.Meta.fields, "inputs", "outputs", "ai_generated")
        read_only_fields = fields

    def get_ai_generated(self, run: AgentRun) -> bool:
        return run.outputs is not None


# --- MKT-F08: reviews ---------------------------------------------------------------------------------------------


class RatingField(serializers.IntegerField):
    def to_internal_value(self, data: Any) -> int:
        if isinstance(data, bool) or not isinstance(data, int):  # 4.0 and "4" are refused too
            raise serializers.ValidationError("A whole number from 1 to 5.")
        value: int = super().to_internal_value(data)
        return value


class ReviewPatchSerializer(StrictSerializer):
    rating = RatingField(min_value=1, max_value=5, required=False)
    text = serializers.CharField(max_length=c.REVIEW_TEXT_MAX, allow_blank=True, required=False)


class ReviewInputSerializer(StrictSerializer):
    purchase_id = serializers.UUIDField()
    rating = RatingField(min_value=1, max_value=5)
    text = serializers.CharField(max_length=c.REVIEW_TEXT_MAX, allow_blank=True, required=False, default="")


# --- MKT-F09: seller earnings -------------------------------------------------------------------------------------


class FiguresSerializer(serializers.Serializer[Any]):
    currency = serializers.CharField()
    gross_minor = serializers.IntegerField(help_text="What buyers paid for agents and runs.")
    fees_minor = serializers.IntegerField(help_text="CrowdRaise's share of it, without refunded sales.")
    refunded_minor = serializers.IntegerField(help_text="What went back to buyers.")
    net_minor = serializers.IntegerField(help_text="Gross without refunds and fees.")


class EarningsTotalSerializer(FiguresSerializer):
    paid_out_minor = serializers.IntegerField()
    held_minor = serializers.IntegerField(help_text="Kept back while a buyer disputes a purchase.")
    pending_minor = serializers.IntegerField(
        help_text="Still to be paid. Negative after a refund of a sale that was already paid out."
    )


class ListingEarningsSerializer(FiguresSerializer):
    listing_id = serializers.UUIDField()
    title = serializers.CharField()
    run_count = serializers.IntegerField()


class EarningsSerializer(serializers.Serializer[Any]):
    totals = EarningsTotalSerializer(many=True)
    listings = ListingEarningsSerializer(many=True)
    next_payout_at = serializers.DateTimeField()
    min_payout_minor = serializers.IntegerField(help_text="Less than this waits for a later week.")


# --- MKT-F10: refunds ---------------------------------------------------------------------------------------------


class RefundInputSerializer(StrictSerializer):
    reason = serializers.CharField(max_length=c.HIDE_REASON_MAX)


class RefundSerializer(serializers.ModelSerializer[MarketplaceRefund]):
    refund_id = serializers.UUIDField(source="pk", read_only=True)
    status = serializers.SerializerMethodField()

    class Meta:
        model = MarketplaceRefund
        fields = ("refund_id", "purchase_id", "status", "amount_minor", "currency", "created_at", "completed_at")
        read_only_fields = fields

    @extend_schema_field(serializers.ChoiceField(choices=["pending", "succeeded"]))
    def get_status(self, refund: MarketplaceRefund) -> str:
        """A failed refund is still owed: an admin sends it again, so the buyer sees it as pending."""
        return "succeeded" if refund.status == "succeeded" else "pending"
