"""Serializers for the onboarding endpoints. Most request bodies are validated by the services (they collect every
field error into one `validation_error`); the serializers here describe the shapes for OpenAPI and check basic types."""

from typing import Any

from rest_framework import serializers

from crowdraise.onboarding import constants

LinksField = serializers.DictField(child=serializers.URLField(), required=False)


class _Basics(serializers.Serializer[Any]):
    full_name = serializers.CharField(required=False)
    country = serializers.CharField(required=False, help_text="ISO-3166 alpha-2")
    state = serializers.CharField(required=False, allow_blank=True, help_text="USPS code; required when country is US")
    phone = serializers.CharField(required=False, allow_null=True)
    date_of_birth = serializers.DateField(required=False, allow_null=True, help_text="YYYY-MM-DD, age 18 or more")


class FounderFields(_Basics):
    headline = serializers.CharField(required=False, max_length=120)
    background = serializers.CharField(required=False, max_length=2000)
    skills = serializers.ListField(child=serializers.CharField(), required=False)
    education = serializers.ListField(child=serializers.DictField(), required=False)
    startup_history = serializers.ListField(child=serializers.DictField(), required=False, allow_null=True)
    links = serializers.DictField(required=False)


class InvestorFields(_Basics):
    background = serializers.CharField(required=False, max_length=2000)
    investor_type = serializers.ChoiceField(choices=constants.INVESTOR_TYPES, required=False)
    industries = serializers.ListField(child=serializers.ChoiceField(choices=constants.INDUSTRIES), required=False)
    stages = serializers.ListField(child=serializers.ChoiceField(choices=constants.STAGES), required=False)
    ticket_min_minor = serializers.IntegerField(required=False, allow_null=True)
    ticket_max_minor = serializers.IntegerField(required=False, allow_null=True)
    currency = serializers.CharField(required=False)
    risk_appetite = serializers.ChoiceField(choices=constants.RISK_APPETITES, required=False)
    portfolio_history = serializers.ListField(child=serializers.DictField(), required=False)


class EngineerFields(_Basics):
    headline = serializers.CharField(required=False, max_length=120)
    background = serializers.CharField(required=False, max_length=2000)
    skills = serializers.ListField(child=serializers.CharField(), required=False)
    links = serializers.DictField(required=False)


def _response(fields: type[serializers.Serializer[Any]], role: str, name: str) -> type[serializers.Serializer[Any]]:
    return type(
        name,
        (serializers.Serializer,),
        {
            "role": serializers.ChoiceField(choices=[role]),
            "profile": fields(),
            "completeness_pct": serializers.IntegerField(min_value=0, max_value=100),
            "missing_fields": serializers.ListField(child=serializers.CharField()),
        },
    )


FounderProfileResponse = _response(FounderFields, "founder", "FounderProfileResponse")
InvestorProfileResponse = _response(InvestorFields, "investor", "InvestorProfileResponse")
EngineerProfileResponse = _response(EngineerFields, "engineer", "EngineerProfileResponse")


class StepSerializer(serializers.Serializer[Any]):
    key = serializers.CharField()
    status = serializers.ChoiceField(choices=["pending", "completed", "skipped"])


class WizardStateSerializer(serializers.Serializer[Any]):
    steps = StepSerializer(many=True)
    current_step = serializers.CharField(allow_blank=True)
    progress_pct = serializers.IntegerField()
    next_step = serializers.CharField(allow_null=True)


class PreferencesSerializer(serializers.Serializer[Any]):
    industries = serializers.ListField(child=serializers.CharField())
    stages = serializers.ListField(child=serializers.CharField())
    ticket_min_minor = serializers.IntegerField(allow_null=True)
    ticket_max_minor = serializers.IntegerField(allow_null=True)
    currency = serializers.CharField()
    risk_appetite = serializers.CharField(allow_null=True)
    updated_at = serializers.DateTimeField(allow_null=True)


class RoleOptionSerializer(serializers.Serializer[Any]):
    value = serializers.CharField()
    label = serializers.CharField()  # type: ignore[assignment]  # the API field is named "label"
    description = serializers.CharField()


class RoleQuestionSerializer(serializers.Serializer[Any]):
    key = serializers.CharField()
    question = serializers.CharField()
    options = RoleOptionSerializer(many=True)


class RoleOptionsSerializer(serializers.Serializer[Any]):
    chosen = serializers.BooleanField()
    role = serializers.CharField(allow_null=True)
    questions = RoleQuestionSerializer(many=True)


class ChooseRoleSerializer(serializers.Serializer[Any]):
    role = serializers.ChoiceField(choices=constants.CHOOSABLE_ROLES)
