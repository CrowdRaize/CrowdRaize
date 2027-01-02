from typing import Any

from rest_framework import serializers

from crowdraise.mobile import versions
from crowdraise.mobile.models import Device


class VersionField(serializers.CharField):
    def __init__(self, **kwargs: Any) -> None:
        super().__init__(max_length=32, **kwargs)

    def to_internal_value(self, data: Any) -> str:
        value: str = super().to_internal_value(data)
        if versions.parse(value) is None:
            raise serializers.ValidationError("Use a version such as 1.4.2.")
        return value


class ConfigQuerySerializer(serializers.Serializer[Any]):
    platform = serializers.ChoiceField(choices=Device.Platform.choices)
    version = VersionField(help_text="The app's version, such as `1.4.2`.")


class MobileConfigSerializer(serializers.Serializer[Any]):
    update = serializers.ChoiceField(  # type: ignore[assignment]  # `Serializer.update`, which this one never uses
        choices=["none", "soft", "forced"],
        help_text="`forced` blocks the app; `soft` shows a banner that can be closed.",
    )
    min_supported_version = serializers.CharField()
    latest_version = serializers.CharField()
    store_url = serializers.CharField(help_text="Empty until the app is in the store.")
    feature_flags = serializers.DictField(child=serializers.BooleanField())
    web_url = serializers.CharField(help_text="The web app, for steps that are not in the mobile app.")
    link_hosts = serializers.ListField(
        child=serializers.CharField(),
        help_text="The app opens links from the API only on these hosts. `.example.com` covers its subdomains.",
    )


class DeviceSerializer(serializers.Serializer[Any]):
    platform = serializers.ChoiceField(choices=Device.Platform.choices)
    fcm_token = serializers.CharField(max_length=4096, write_only=True)
    app_version = VersionField()
    locale = serializers.RegexField(r"\A[A-Za-z]{2,3}([-_][A-Za-z0-9]{2,8})*\Z", max_length=20, required=False)


class DeviceIdSerializer(serializers.Serializer[Any]):
    id = serializers.UUIDField()
