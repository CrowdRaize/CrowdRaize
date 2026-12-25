from typing import Any

from rest_framework import serializers

from crowdraise.notifications.catalog import CATALOG
from crowdraise.notifications.models import Notification


class NotificationSerializer(serializers.ModelSerializer[Notification]):
    class Meta:
        model = Notification
        fields = ("id", "type", "payload", "title", "body", "path", "read_at", "created_at")
        read_only_fields = fields


class UnreadCountSerializer(serializers.Serializer[Any]):
    count = serializers.IntegerField()


class ReadAllSerializer(serializers.Serializer[Any]):
    updated = serializers.IntegerField()


class PreferenceItemSerializer(serializers.Serializer[Any]):
    event_type = serializers.CharField()
    title = serializers.CharField()
    category = serializers.CharField()
    category_title = serializers.CharField()
    channels = serializers.ListField(child=serializers.CharField())
    mandatory = serializers.BooleanField()
    in_app = serializers.BooleanField()
    email = serializers.BooleanField()
    push = serializers.BooleanField()


class PreferencesResponseSerializer(serializers.Serializer[Any]):
    preferences = PreferenceItemSerializer(many=True)


class PreferenceInputSerializer(serializers.Serializer[Any]):
    event_type = serializers.ChoiceField(choices=sorted(CATALOG))
    in_app = serializers.BooleanField()
    email = serializers.BooleanField()
    push = serializers.BooleanField()


class PreferencesRequestSerializer(serializers.Serializer[Any]):
    preferences = PreferenceInputSerializer(many=True, allow_empty=False)
