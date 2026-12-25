from typing import Any

from rest_framework import serializers

from crowdraise.files.models import Document


class PresignRequestSerializer(serializers.Serializer[Any]):
    kind = serializers.ChoiceField(
        choices=[choice for choice in Document.Kind.choices if choice[0] not in {"contract_pdf", "signed_contract"}]
    )
    filename = serializers.CharField(max_length=1024)
    size = serializers.IntegerField()
    mime = serializers.CharField(max_length=127)


class PresignResponseSerializer(serializers.Serializer[Any]):
    document_id = serializers.UUIDField()
    upload_url = serializers.URLField()
    fields = serializers.DictField(child=serializers.CharField())  # type: ignore[assignment]  # name fixed by the API
    expires_at = serializers.DateTimeField()


class DocumentSerializer(serializers.ModelSerializer[Document]):
    class Meta:
        model = Document
        fields = ("id", "kind", "filename", "mime", "size", "sha256", "upload_status", "scan_status", "created_at")
        read_only_fields = fields


class DownloadSerializer(serializers.Serializer[Any]):
    url = serializers.URLField()
    expires_at = serializers.DateTimeField()
