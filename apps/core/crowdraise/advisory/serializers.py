from typing import Any

from rest_framework import serializers

from crowdraise.advisory.models import AdvisoryMessage, AdvisorySession


class SessionCreateSerializer(serializers.Serializer[Any]):
    startup_id = serializers.UUIDField()
    mode = serializers.ChoiceField(choices=AdvisorySession.Mode.values)


class MessageCreateSerializer(serializers.Serializer[Any]):
    content = serializers.CharField(max_length=2000, help_text="The question, 1-2000 characters.")


class StartupRefSerializer(serializers.Serializer[Any]):
    id = serializers.UUIDField()
    name = serializers.CharField()


class SessionSerializer(serializers.ModelSerializer[AdvisorySession]):
    startup_id = serializers.UUIDField()
    startup = StartupRefSerializer()
    advisory_scope = serializers.SerializerMethodField()

    class Meta:
        model = AdvisorySession
        fields: tuple[str, ...] = (
            "id",
            "startup_id",
            "startup",
            "mode",
            "title",
            "created_at",
            "last_message_at",
            "advisory_scope",
        )

    def get_advisory_scope(self, obj: AdvisorySession) -> str:
        return "information_only"


class MessageSerializer(serializers.ModelSerializer[AdvisoryMessage]):
    confidence = serializers.DecimalField(max_digits=4, decimal_places=3, allow_null=True, coerce_to_string=False)

    class Meta:
        model = AdvisoryMessage
        fields = (
            "id",
            "role",
            "content",
            "route",
            "confidence",
            "citations",
            "ai_generated",
            "ai_model",
            "ai_prompt_version",
            "created_at",
        )


class SessionDetailSerializer(SessionSerializer):
    messages = MessageSerializer(many=True)
    messages_truncated = serializers.BooleanField()

    class Meta(SessionSerializer.Meta):
        fields = (*SessionSerializer.Meta.fields, "messages", "messages_truncated")
