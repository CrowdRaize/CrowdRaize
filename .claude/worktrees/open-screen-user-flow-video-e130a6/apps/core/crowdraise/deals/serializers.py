from typing import Any

from drf_spectacular.utils import OpenApiExample, extend_schema_field
from rest_framework import serializers

from crowdraise.deals import services, terms
from crowdraise.deals.messages import PREVIEW_CHARS, iso
from crowdraise.deals.models import Deal, DealStatus


class StartupBriefSerializer(serializers.Serializer[Any]):
    id = serializers.UUIDField()
    name = serializers.CharField()
    industry = serializers.CharField()
    stage = serializers.CharField()
    funding_ask_minor = serializers.IntegerField(allow_null=True, required=False)
    equity_offered_pct = serializers.CharField(allow_null=True, required=False)
    currency = serializers.CharField(required=False)


class PersonSerializer(serializers.Serializer[Any]):
    id = serializers.UUIDField()
    full_name = serializers.CharField()


class CounterpartSerializer(PersonSerializer):
    party = serializers.CharField()


class LastMessageSerializer(serializers.Serializer[Any]):
    seq = serializers.IntegerField()
    sender_kind = serializers.CharField()
    preview = serializers.CharField(allow_null=True)
    created_at = serializers.DateTimeField()


class DealSerializer(serializers.Serializer[Any]):
    """List item shape. The viewer is `context["user"]`."""

    id = serializers.UUIDField()
    status = serializers.CharField()
    version = serializers.IntegerField()
    my_party = serializers.SerializerMethodField()
    startup = serializers.SerializerMethodField()
    counterpart = serializers.SerializerMethodField()
    last_message = serializers.SerializerMethodField()
    unread_count = serializers.SerializerMethodField()
    latest_offer = serializers.SerializerMethodField()
    contract_id = serializers.UUIDField(allow_null=True)
    created_at = serializers.DateTimeField()
    updated_at = serializers.DateTimeField()

    def _party(self, deal: Deal) -> str:
        return str(services.party_of(self.context["user"], deal))

    def get_my_party(self, deal: Deal) -> str:
        return self._party(deal)

    def get_startup(self, deal: Deal) -> dict[str, Any]:
        s = deal.startup
        return {
            "id": s.pk,
            "name": s.name,
            "industry": s.industry,
            "stage": s.stage,
            "funding_ask_minor": s.funding_ask_minor,
            "equity_offered_pct": None if s.equity_offered_pct is None else f"{s.equity_offered_pct:.2f}",
            "currency": s.currency,
        }

    def get_latest_offer(self, deal: Deal) -> dict[str, Any] | None:
        from crowdraise.deals import offers

        row = offers.latest_offer(deal)
        return offers.shape_offer(row) if row is not None else None

    def get_counterpart(self, deal: Deal) -> dict[str, Any]:
        party = services.other_party(self._party(deal))
        person = deal.founder if party == "founder" else deal.investor
        return {"id": person.pk, "full_name": person.full_name, "party": party}

    @extend_schema_field(LastMessageSerializer(allow_null=True))
    def get_last_message(self, deal: Deal) -> dict[str, Any] | None:
        if deal.last_message_seq == 0 or deal.lm_created_at is None:  # type: ignore[attr-defined]
            return None
        hidden = deal.lm_hidden_at is not None  # type: ignore[attr-defined]
        return {
            "seq": deal.last_message_seq,
            "sender_kind": deal.lm_kind,  # type: ignore[attr-defined]
            "preview": None if hidden else str(deal.lm_body)[:PREVIEW_CHARS],  # type: ignore[attr-defined]
            "created_at": iso(deal.lm_created_at),  # type: ignore[attr-defined]
        }

    def get_unread_count(self, deal: Deal) -> int:
        return int(deal.unread)  # type: ignore[attr-defined]


class DealDetailSerializer(DealSerializer):
    founder = serializers.SerializerMethodField()
    investor = serializers.SerializerMethodField()
    abandoned_by = serializers.CharField(allow_null=True)
    abandoned_reason = serializers.CharField(allow_null=True)
    abandoned_at = serializers.DateTimeField(allow_null=True)
    last_message_seq = serializers.IntegerField()
    my_last_read_seq = serializers.SerializerMethodField()
    has_summary = serializers.SerializerMethodField()

    def get_founder(self, deal: Deal) -> dict[str, Any]:
        return {"id": deal.founder.pk, "full_name": deal.founder.full_name}

    def get_investor(self, deal: Deal) -> dict[str, Any]:
        return {"id": deal.investor.pk, "full_name": deal.investor.full_name}

    def get_my_last_read_seq(self, deal: Deal) -> int:
        return int(deal.my_read_seq)  # type: ignore[attr-defined]

    def get_has_summary(self, deal: Deal) -> bool:
        """False until a Deal Summary has been drafted, so clients skip the summary request (it would 404)."""
        return bool(deal.summaries.exists())


class DealCreateSerializer(serializers.Serializer[Any]):
    startup_id = serializers.UUIDField()


class DealOfferCreateSerializer(serializers.Serializer[Any]):
    investment_amount_minor = serializers.IntegerField(min_value=1)
    equity_pct = serializers.CharField(required=False, allow_null=True, allow_blank=True)
    note = serializers.CharField(required=False, allow_blank=True, max_length=1000, default="")


class DealOfferRespondSerializer(serializers.Serializer[Any]):
    action = serializers.ChoiceField(choices=["accept", "reject", "counter"])
    rejection_reason = serializers.CharField(required=False, allow_blank=True, max_length=500, default="")
    investment_amount_minor = serializers.IntegerField(required=False, allow_null=True, min_value=1)
    equity_pct = serializers.CharField(required=False, allow_null=True, allow_blank=True)
    note = serializers.CharField(required=False, allow_blank=True, max_length=1000, default="")


class AbandonSerializer(serializers.Serializer[Any]):
    reason = serializers.CharField(trim_whitespace=True, min_length=10, max_length=500)


class DealListQuerySerializer(serializers.Serializer[Any]):
    role = serializers.ChoiceField(choices=["founder", "investor"], required=False)
    status = serializers.CharField(required=False)

    def validate_status(self, value: str) -> list[str]:
        statuses = [part.strip() for part in value.split(",") if part.strip()]
        unknown = [s for s in statuses if s not in DealStatus.values]
        if unknown:
            raise serializers.ValidationError(f"Unknown status: {', '.join(unknown)}.")
        return statuses


_ID = "3f0c1f0e-7a5e-4f43-9d52-1b1c0a1f8e11"
_ITEM = {
    "id": _ID,
    "status": "open",
    "version": 1,
    "my_party": "investor",
    "startup": {
        "id": "5a1d2c34-0000-4000-8000-000000000001",
        "name": "LedgerLite",
        "industry": "fintech",
        "stage": "mvp",
    },
    "counterpart": {"id": "5a1d2c34-0000-4000-8000-000000000002", "full_name": "Ada Founder", "party": "founder"},
    "last_message": None,
    "unread_count": 0,
    "contract_id": None,
    "created_at": "2026-12-07T10:00:00Z",
    "updated_at": "2026-12-07T10:00:00Z",
}
DEAL_EXAMPLE = OpenApiExample("Deal", value=_ITEM, response_only=True)
DEAL_DETAIL_EXAMPLE = OpenApiExample(
    "Deal detail",
    value={
        **_ITEM,
        "founder": {"id": "5a1d2c34-0000-4000-8000-000000000002", "full_name": "Ada Founder"},
        "investor": {"id": "5a1d2c34-0000-4000-8000-000000000003", "full_name": "Ivan Investor"},
        "abandoned_by": None,
        "abandoned_reason": None,
        "abandoned_at": None,
        "last_message_seq": 0,
        "my_last_read_seq": 0,
        "has_summary": False,
    },
    response_only=True,
)


class SendMessageSerializer(serializers.Serializer[Any]):
    body = serializers.CharField(trim_whitespace=True, min_length=1, max_length=4000)
    client_id = serializers.UUIDField()


class MessageSerializer(serializers.Serializer[Any]):
    """Documentation shape of one message (the views render it with `messages.render`)."""

    id = serializers.UUIDField()
    deal_id = serializers.UUIDField()
    seq = serializers.IntegerField()
    sender_kind = serializers.CharField()
    sender_id = serializers.UUIDField(allow_null=True)
    body = serializers.CharField(allow_null=True)
    client_id = serializers.UUIDField(allow_null=True)
    meta = serializers.DictField()
    hidden = serializers.BooleanField()
    created_at = serializers.DateTimeField()
    hidden_reason = serializers.CharField(required=False)


class HistorySerializer(serializers.Serializer[Any]):
    results = MessageSerializer(many=True)
    latest_seq = serializers.IntegerField()
    has_more_before = serializers.BooleanField()


class HistoryQuerySerializer(serializers.Serializer[Any]):
    after_seq = serializers.IntegerField(min_value=0, required=False)
    before_seq = serializers.IntegerField(min_value=0, required=False)
    limit = serializers.IntegerField(min_value=1, max_value=200, required=False, default=200)

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        if "after_seq" in attrs and "before_seq" in attrs:
            raise serializers.ValidationError("Use either after_seq or before_seq, not both.")
        return attrs


class TermWriteSerializer(serializers.Serializer[Any]):
    key = serializers.ChoiceField(choices=list(terms.TERM_KEYS))
    value = serializers.JSONField()
    base_version = serializers.IntegerField(min_value=1, required=False)


class TermSerializer(serializers.Serializer[Any]):
    """Documentation shape of one term (views render it with `term_service.shape`)."""

    key = serializers.CharField()
    label = serializers.CharField()  # type: ignore[assignment]
    value = serializers.JSONField()
    state = serializers.CharField()
    version = serializers.IntegerField()
    proposed_by = serializers.CharField()
    founder_agreed = serializers.BooleanField()
    investor_agreed = serializers.BooleanField()
    discussion_count = serializers.IntegerField()
    updated_at = serializers.DateTimeField()


class TermListSerializer(serializers.Serializer[Any]):
    terms = TermSerializer(many=True)
    deal_status = serializers.CharField()
    locked = serializers.BooleanField()


class AllowedTermsSerializer(serializers.Serializer[Any]):
    mode = serializers.CharField()
    instrument = serializers.CharField(allow_null=True)
    allowed_term_keys = serializers.ListField(child=serializers.CharField())
    source = serializers.CharField()  # type: ignore[assignment]


class AgreeSerializer(serializers.Serializer[Any]):
    version = serializers.IntegerField(min_value=1)


class PositionInSerializer(serializers.Serializer[Any]):
    term_key = serializers.CharField(max_length=40)
    limit_value = serializers.JSONField()
    direction = serializers.ChoiceField(choices=["min", "max"])


class PositionsWriteSerializer(serializers.Serializer[Any]):
    positions = PositionInSerializer(many=True, allow_empty=True)


class PositionOutSerializer(serializers.Serializer[Any]):
    term_key = serializers.CharField()
    limit_value = serializers.CharField()
    direction = serializers.CharField()
    updated_at = serializers.DateTimeField()


class PositionsSerializer(serializers.Serializer[Any]):
    positions = PositionOutSerializer(many=True)
    numeric_term_keys = serializers.ListField(child=serializers.CharField())


class AgentRunSerializer(serializers.Serializer[Any]):
    focus = serializers.CharField(required=False, allow_null=True, allow_blank=True, max_length=500)


class AgentOutputSerializer(serializers.Serializer[Any]):
    """Documentation shape of one agent output (views render it with `agent.shape`)."""

    id = serializers.UUIDField()
    run_id = serializers.UUIDField(allow_null=True)
    kind = serializers.CharField()
    content = serializers.DictField()
    status = serializers.CharField()
    ai_generated = serializers.BooleanField()
    ai_model = serializers.CharField(allow_null=True)
    ai_prompt_version = serializers.CharField(allow_null=True)
    advisory_scope = serializers.CharField()
    created_at = serializers.DateTimeField()
    used_at = serializers.DateTimeField(allow_null=True)


class AgentOutputQuerySerializer(serializers.Serializer[Any]):
    run_id = serializers.UUIDField(required=False)
    kind = serializers.ChoiceField(choices=["analysis", "flag", "suggestion", "deadlock_note"], required=False)
    status = serializers.ChoiceField(choices=["shown", "used", "dismissed"], required=False)


class TermSheetItemSerializer(serializers.Serializer[Any]):
    key = serializers.CharField()
    label = serializers.CharField()  # type: ignore[assignment]
    required = serializers.BooleanField()  # type: ignore[assignment]
    state = serializers.CharField()
    value = serializers.JSONField(allow_null=True)
    value_display = serializers.CharField()
    version = serializers.IntegerField(allow_null=True)
    founder_agreed = serializers.BooleanField()
    investor_agreed = serializers.BooleanField()
    rows = serializers.ListField(child=serializers.DictField(), required=False)


class TermSheetSectionSerializer(serializers.Serializer[Any]):
    title = serializers.CharField()
    items = TermSheetItemSerializer(many=True)


class TermSheetSerializer(serializers.Serializer[Any]):
    deal_id = serializers.CharField()
    generated_at = serializers.CharField()
    currency = serializers.CharField()
    sections = TermSheetSectionSerializer(many=True)
    completeness_pct = serializers.IntegerField()
    open_required_keys = serializers.ListField(child=serializers.CharField())


class SummarySerializer(serializers.Serializer[Any]):
    id = serializers.CharField()
    deal_id = serializers.CharField()
    version = serializers.IntegerField()
    status = serializers.CharField()
    terms = serializers.DictField()
    term_sources = serializers.DictField(child=serializers.CharField())
    unconfirmed_terms = serializers.ListField(child=serializers.DictField())
    conflicts = serializers.ListField(child=serializers.DictField())
    fees = serializers.DictField(allow_null=True)
    fee_rates = serializers.DictField(child=serializers.CharField())
    founder_confirmed = serializers.BooleanField()
    investor_confirmed = serializers.BooleanField()
    my_confirmed = serializers.BooleanField()
    review_status = serializers.CharField()
    review_findings = serializers.ListField(child=serializers.DictField())
    ai_generated = serializers.BooleanField()
    ai_filled_keys = serializers.ListField(child=serializers.CharField())
    created_by_party = serializers.CharField()
    superseded_reason = serializers.CharField(allow_null=True)
    created_at = serializers.CharField()
    ai_fill = serializers.CharField(required=False)


class SummaryQuerySerializer(serializers.Serializer[Any]):
    version = serializers.IntegerField(required=False, min_value=1)


class RequestChangesSerializer(serializers.Serializer[Any]):
    message = serializers.CharField(min_length=10, max_length=2000, trim_whitespace=True)
