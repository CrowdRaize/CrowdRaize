from typing import Any

from rest_framework import serializers

from crowdraise.integrations import constants as c
from crowdraise.integrations.models import Integration


class OAuthStartSerializer(serializers.Serializer[Any]):
    provider = serializers.ChoiceField(choices=list(c.PROVIDERS))
    startup_id = serializers.UUIDField()


class ResourceIdsSerializer(serializers.Serializer[Any]):
    resource_ids = serializers.ListField(
        child=serializers.CharField(min_length=1, max_length=200), min_length=1, max_length=c.MAX_RESOURCES
    )

    def validate_resource_ids(self, value: list[str]) -> list[str]:
        if len(set(value)) != len(value):
            raise serializers.ValidationError("Resource ids must be unique.")
        return value


class IntegrationSerializer(serializers.ModelSerializer[Integration]):
    startup_id = serializers.UUIDField(read_only=True)

    class Meta:
        model = Integration
        fields = (
            "id",
            "startup_id",
            "provider",
            "status",
            "account_name",
            "account_ref",
            "scopes",
            "resources",
            "last_synced_at",
            "last_error",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields


class ResourceSerializer(serializers.Serializer[Any]):
    id = serializers.CharField()
    name = serializers.CharField()
    type = serializers.CharField()
    selected = serializers.BooleanField()
