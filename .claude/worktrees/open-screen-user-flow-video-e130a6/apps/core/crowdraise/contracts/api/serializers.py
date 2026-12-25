from typing import Any

from rest_framework import serializers

from crowdraise.accounts.models import Role, User
from crowdraise.contracts import constants as c
from crowdraise.contracts import detail_fields, selectors
from crowdraise.contracts.models import Contract, ContractHold, ContractTransition, TerminationRequest
from crowdraise.contracts.transitions import EVENT_LABELS


class ContractQuerySerializer(serializers.Serializer[Any]):
    founder_id = serializers.UUIDField(required=False)
    investor_id = serializers.UUIDField(required=False)

    def parse_statuses(self, query_params: Any) -> list[str]:
        values: list[str] = []
        for raw in query_params.getlist("status"):
            values.extend(v.strip() for v in raw.split(",") if v.strip())
        unknown = [v for v in values if v not in c.STATES]
        if unknown:
            raise serializers.ValidationError({"status": [f"Unknown status: {unknown[0]}."]})
        return values


class ContractCreateSerializer(serializers.Serializer[Any]):
    deal_id = serializers.UUIDField()
    reason = serializers.CharField(min_length=10, max_length=2000)


def _user_ref(user: User) -> dict[str, Any]:
    return {"id": str(user.pk), "full_name": user.full_name}


class ContractSummarySerializer(serializers.Serializer[Any]):
    """List item (`ContractSummary`). Needs `context['user']`."""

    def to_representation(self, instance: Contract) -> dict[str, Any]:
        user: User = self.context["user"]
        party = selectors.party_of(user, instance)
        counterpart = None
        if party is not None:
            other = instance.investor if party == "founder" else instance.founder
            counterpart = {
                "id": str(other.pk),
                "full_name": other.full_name,
                "role": "investor" if party == "founder" else "founder",
            }
        return {
            "id": str(instance.pk),
            "deal_id": str(instance.deal_id),
            "title": instance.title,
            "status": instance.status,
            "status_version": instance.status_version,
            "on_hold": instance.on_hold,
            "hold_source": instance.hold_source or None,
            "funding_mode": instance.funding_mode,
            "currency": instance.currency,
            "amount_minor": instance.terms_snapshot.get("investment_amount"),
            "startup": {"id": str(instance.startup_id), "name": instance.startup.name},
            "counterpart": counterpart,
            "countdowns": {"cooling_off_ends_at": _iso(instance.cooling_off_ends_at)},
            "created_at": _iso(instance.created_at),
            "updated_at": _iso(instance.updated_at),
        }


class OpenDisputeSerializer(serializers.Serializer[Any]):
    id = serializers.UUIDField()
    kind = serializers.CharField()
    subject_type = serializers.CharField()
    status = serializers.CharField()


class ContractDetailSerializer(ContractSummarySerializer):
    open_dispute = OpenDisputeSerializer(read_only=True, allow_null=True)
    pending_termination = serializers.SerializerMethodField()

    def get_fields(self) -> dict[str, Any]:
        fields = super().get_fields()
        for name, (_fn, field) in detail_fields.registered().items():  # MILE-A15: fields other modules add
            fields[name] = field()
        return fields

    def get_pending_termination(self, instance: Contract) -> dict[str, Any] | None:
        request = TerminationRequest.objects.filter(contract=instance, status="pending").first()
        return PendingTerminationSerializer(request, context={"contract": instance}).data if request else None

    def to_representation(self, instance: Contract) -> dict[str, Any]:
        from crowdraise.disputes.services import summary

        data = super().to_representation(instance)
        data.update(
            {
                "founder": _user_ref(instance.founder),
                "investor": _user_ref(instance.investor),
                "summary_version": instance.summary_version,
                "version": instance.version,
                "clauses": instance.clauses or [],
                "terms_snapshot": instance.terms_snapshot,
                "template_key": instance.template_key,
                "template_version": instance.template_version,
                "term_end_date": instance.term_end_date.isoformat() if instance.term_end_date else None,
                "cooling_off_days": instance.cooling_off_days,
                "cooling_off_started_at": _iso(instance.cooling_off_started_at),
                "esign_envelope_id": instance.esign_envelope_id,
                "countdowns": {
                    "cooling_off_ends_at": _iso(instance.cooling_off_ends_at),
                    "cooling_off_started_at": _iso(instance.cooling_off_started_at),
                    "cooling_off_days": instance.cooling_off_days,
                },
                "pending_termination": self.get_pending_termination(instance),
                "open_dispute": summary(instance.pk),
            }
        )
        if self.context["user"].role == Role.ADMIN:
            data["hold_reason"] = instance.hold_reason
            data["holds"] = [
                {
                    "source": hold.source,
                    "reason": hold.reason,
                    "set_at": _iso(hold.set_at),
                    "cleared_at": _iso(hold.cleared_at),
                }
                for hold in ContractHold.objects.filter(contract=instance).order_by("-set_at", "-id")
            ]
            data["review_report"] = instance.review_report
        for name, (fn, _field) in detail_fields.registered().items():
            data[name] = fn(instance)
        return data


class ContractTransitionSerializer(serializers.Serializer[Any]):
    """History item. `actor_id` is shown only to the actor themselves and to admins. Needs `context['user']`."""

    def to_representation(self, instance: ContractTransition) -> dict[str, Any]:
        user: User = self.context["user"]
        visible = instance.actor_id is not None and (user.role == Role.ADMIN or instance.actor_id == user.pk)
        data = {
            "id": str(instance.pk),
            "from_status": instance.from_status,
            "to_status": instance.to_status,
            "event": instance.event,
            "label": EVENT_LABELS.get(instance.event, instance.event.replace("_", " ").capitalize()),
            "actor_kind": instance.actor_kind,
            "actor_id": str(instance.actor_id) if visible else None,
            "reason": instance.reason,
            "status_version": instance.status_version,
            "created_at": _iso(instance.created_at),
        }
        if instance.event in ("hold_set", "hold_cleared"):
            data["label"] = "Placed on hold" if instance.event == "hold_set" else "Hold cleared"
            data["source"] = instance.detail.get("source")
        return data


def _iso(value: Any) -> str | None:
    return value.strftime("%Y-%m-%dT%H:%M:%SZ") if value else None


def _error(code: str, message: str) -> dict[str, Any]:
    return {"error": {"code": code, "message": message, "details": {}}}


ERROR_EXAMPLES = {
    "illegal_transition": _error("illegal_transition", "A contract in DRAFT cannot take the event completed."),
    "version_conflict": _error("version_conflict", "This record was changed by someone else. Reload and try again."),
    "invalid_transition_payload": _error("invalid_transition_payload", "The transition payload is incomplete."),
    "contract_exists": _error("contract_exists", "This deal already has a contract."),
    "deal_not_agreed": _error("deal_not_agreed", "The deal has no confirmed summary yet."),
    "summary_invalid": _error("summary_invalid", "The confirmed summary cannot become a contract."),
    "unsupported_currency": _error("unsupported_currency", "Only USD contracts are supported."),
    "not_found": _error("not_found", "Not found."),
    "forbidden_role": _error("forbidden_role", "You don't have access to contracts."),
}


class PendingTerminationSerializer(serializers.ModelSerializer[TerminationRequest]):
    requested_by = serializers.UUIDField(source="requested_by_id")
    requested_by_role = serializers.SerializerMethodField()

    def get_requested_by_role(self, instance: TerminationRequest) -> str:
        contract = self.context["contract"]
        return "founder" if instance.requested_by_id == contract.founder_id else "investor"

    class Meta:
        model = TerminationRequest
        fields: tuple[str, ...] = ("id", "requested_by", "requested_by_role", "reason", "created_at", "expires_at")


class TerminationSerializer(PendingTerminationSerializer):
    contract_id = serializers.UUIDField()

    class Meta(PendingTerminationSerializer.Meta):
        fields = (
            *PendingTerminationSerializer.Meta.fields,
            "contract_id",
            "status",
            "founder_agreed_at",
            "investor_agreed_at",
        )


class TerminationInput(serializers.Serializer[Any]):
    reason = serializers.CharField(min_length=10, max_length=2000)
