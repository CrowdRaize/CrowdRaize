from typing import Any

from django.utils import timezone
from rest_framework import serializers

from crowdraise.mentor import memory
from crowdraise.mentor.models import KnowledgeDoc, MentorActionItem, MentorMessage
from crowdraise.mentor.services import SCOPE


class PersonSerializer(serializers.Serializer[Any]):
    id = serializers.UUIDField()
    full_name = serializers.CharField()


class KnowledgeDocSerializer(serializers.ModelSerializer[KnowledgeDoc]):
    failure_code = serializers.SerializerMethodField()
    created_by = PersonSerializer(allow_null=True)

    class Meta:
        model = KnowledgeDoc
        fields = (
            "id",
            "title",
            "source",
            "topic",
            "status",
            "failure_code",
            "chunk_count",
            "curated",
            "created_by",
            "created_at",
            "indexed_at",
        )

    def get_failure_code(self, obj: KnowledgeDoc) -> str | None:
        return obj.failure_code or None


class ReasonSerializer(serializers.Serializer[Any]):
    reason = serializers.CharField(min_length=5, max_length=500, help_text="Why; kept in the audit log.")


class KnowledgeDocCreateSerializer(ReasonSerializer):
    document_id = serializers.UUIDField(help_text="A clean upload of kind `kb_source` that you own.")
    title = serializers.CharField(min_length=2, max_length=200)
    source = serializers.CharField(  # type: ignore[assignment]  # name fixed by the API
        max_length=500, help_text="Where it comes from: a label, publication or URL."
    )
    topic = serializers.ChoiceField(choices=KnowledgeDoc.Topic.values)


class QuestionSerializer(serializers.Serializer[Any]):
    content = serializers.CharField(max_length=2000, trim_whitespace=True, help_text="The question, 1-2000 characters.")


class StepSerializer(serializers.Serializer[Any]):
    text = serializers.CharField()
    measurable_outcome = serializers.CharField()
    item_id = serializers.UUIDField()
    linked_existing = serializers.BooleanField(help_text="True when the step is an action item you already had.")


class CitationSerializer(serializers.Serializer[Any]):
    type = serializers.ChoiceField(choices=["chunk", "web"])
    ref = serializers.CharField()
    title = serializers.CharField()
    url = serializers.CharField(required=False)
    snippet = serializers.CharField()


class MessageSerializer(serializers.ModelSerializer[MentorMessage]):
    steps = StepSerializer(many=True)
    citations = CitationSerializer(many=True)
    confidence = serializers.FloatField(allow_null=True)
    advisory_scope = serializers.SerializerMethodField()

    class Meta:
        model = MentorMessage
        fields = (
            "id",
            "role",
            "content",
            "steps",
            "route",
            "confidence",
            "citations",
            "ai_generated",
            "ai_model",
            "ai_prompt_version",
            "advisory_scope",
            "created_at",
        )

    def get_advisory_scope(self, obj: MentorMessage) -> str | None:
        return SCOPE if obj.ai_generated else None


class ExchangeSerializer(serializers.Serializer[Any]):
    user_message = MessageSerializer()
    message = MessageSerializer()


class ActionItemSerializer(serializers.ModelSerializer[MentorActionItem]):
    source_message = serializers.UUIDField(source="source_message_id")
    age_days = serializers.SerializerMethodField()

    class Meta:
        model = MentorActionItem
        fields = (
            "id",
            "text",
            "measurable_outcome",
            "status",
            "source_message",
            "completed_at",
            "created_at",
            "status_changed_at",
            "age_days",
        )

    def get_age_days(self, obj: MentorActionItem) -> int | None:
        return memory.age_days(obj, timezone.now()) if obj.status == MentorActionItem.Status.OPEN else None


class ItemStatusSerializer(serializers.Serializer[Any]):
    status = serializers.ChoiceField(choices=MentorActionItem.Status.values)

    def to_internal_value(self, data: Any) -> Any:
        unknown = set(data) - set(self.fields) if isinstance(data, dict) else set()
        if unknown:
            raise serializers.ValidationError({str(key): ["Unknown field."] for key in sorted(unknown, key=str)})
        return super().to_internal_value(data)
