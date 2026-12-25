from typing import Any

from rest_framework import serializers

from crowdraise.accounts.models import Role, User
from crowdraise.startups.models import Startup
from crowdraise.startups.pitch import next_action

READ_FIELDS = (
    "id", "name", "slug", "tagline", "industry", "stage", "status", "funding_ask_minor", "currency",
    "equity_offered_pct", "live_demo_url", "moderation_state", "published_at", "version", "created_at",
    "updated_at", "is_owner",
)  # fmt: skip


class StartupSerializer(serializers.ModelSerializer[Startup]):
    equity_offered_pct = serializers.SerializerMethodField()
    is_owner = serializers.SerializerMethodField()
    moderation_case_id = serializers.SerializerMethodField()
    progress_pct = serializers.SerializerMethodField()
    next_action = serializers.SerializerMethodField()

    class Meta:
        model = Startup
        fields = (*READ_FIELDS, "moderation_case_id", "progress_pct", "next_action")
        read_only_fields = fields

    def get_equity_offered_pct(self, obj: Startup) -> str | None:
        return None if obj.equity_offered_pct is None else f"{obj.equity_offered_pct:.2f}"

    def _is_owner(self, obj: Startup) -> bool:
        user = self.context["request"].user
        return bool(obj.owner_id == user.pk)

    def get_is_owner(self, obj: Startup) -> bool:
        return self._is_owner(obj)

    def get_moderation_case_id(self, obj: Startup) -> str | None:
        return str(obj.moderation_case_id) if obj.moderation_case_id and self._is_owner(obj) else None

    def get_progress_pct(self, obj: Startup) -> int:
        return int(getattr(getattr(obj, "pitch_session", None), "progress_pct", 0))

    def get_next_action(self, obj: Startup) -> str:
        return next_action(obj.status)

    def to_representation(self, instance: Startup) -> dict[str, Any]:
        data: dict[str, Any] = super().to_representation(instance)
        from crowdraise.startups import issuer

        if not self._is_owner(instance):
            data.pop("moderation_case_id", None)
            if getattr(self.context["request"].user, "role", None) == Role.ADMIN:
                data["issuer"] = issuer.issuer_view(instance)
        else:
            data["issuer"] = issuer.issuer_view(instance)
            data["form_d_due_at"], data["form_d_reference"], data["form_d_filed_at"] = (
                issuer.form_d_view(instance)[k] for k in ("due_at", "reference", "filed_at")
            )
            data["form_d"] = issuer.form_d_view(instance)
        return data


class StartupCreateSerializer(serializers.Serializer[Any]):
    name = serializers.CharField(max_length=200)
    tagline = serializers.CharField(max_length=500, required=False, allow_blank=True)
    industry = serializers.CharField()
    stage = serializers.CharField()
    currency = serializers.CharField(required=False)


class StartupPatchSerializer(serializers.Serializer[Any]):
    version = serializers.IntegerField(min_value=1)
    name = serializers.CharField(max_length=200, required=False)
    tagline = serializers.CharField(max_length=500, required=False, allow_blank=True)
    industry = serializers.CharField(required=False)
    stage = serializers.CharField(required=False)

    def to_internal_value(self, data: Any) -> dict[str, Any]:
        unknown = set(data) - set(self.fields)
        if unknown:
            raise serializers.ValidationError({k: ["This field cannot be changed here."] for k in sorted(unknown)})
        return super().to_internal_value(data)  # type: ignore[no-any-return]


__all__ = ["StartupCreateSerializer", "StartupPatchSerializer", "StartupSerializer", "User"]


class PitchTurnSerializer(serializers.Serializer[Any]):
    message = serializers.CharField(max_length=20000, trim_whitespace=False)
    step = serializers.CharField(required=False)


class PitchEditSerializer(serializers.Serializer[Any]):
    text = serializers.CharField(max_length=20000, required=False, trim_whitespace=False)
    structured = serializers.DictField(required=False)


class PublishSerializer(serializers.Serializer[Any]):
    reviewed_flagged = serializers.BooleanField(required=False, default=False)

    def to_internal_value(self, data: Any) -> dict[str, Any]:
        unknown = set(data) - set(self.fields)
        if unknown:
            raise serializers.ValidationError({k: ["This field is not accepted."] for k in sorted(unknown)})
        return super().to_internal_value(data)  # type: ignore[no-any-return]


class IssuerPatchSerializer(serializers.Serializer[Any]):
    legal_entity_name = serializers.CharField(required=False, allow_blank=True)
    entity_state = serializers.CharField(required=False, allow_blank=True)
    ein = serializers.CharField(required=False, allow_blank=True)

    def to_internal_value(self, data: Any) -> dict[str, Any]:
        unknown = set(data) - set(self.fields)
        if unknown:
            raise serializers.ValidationError({k: ["This field cannot be changed here."] for k in sorted(unknown)})
        return super().to_internal_value(data)  # type: ignore[no-any-return]


class FormDSerializer(serializers.Serializer[Any]):
    reference = serializers.CharField(max_length=200)
    filed_at = serializers.DateField()
