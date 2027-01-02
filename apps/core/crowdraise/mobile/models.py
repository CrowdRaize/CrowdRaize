from typing import ClassVar

from django.conf import settings
from django.db import models

from crowdraise.platform.fields import EncryptedTextField
from crowdraise.platform.models import BaseModel


class Device(BaseModel):
    """A phone that receives pushes, as long as the session that registered it lasts."""

    class Platform(models.TextChoices):
        ANDROID = "android", "Android"
        IOS = "ios", "iOS"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="devices")
    session_id = models.UUIDField(help_text="The sign-in (`fam` claim). A signed-out phone gets no pushes.")
    platform = models.CharField(max_length=8, choices=Platform.choices)
    fcm_token = EncryptedTextField()
    token_hash = models.CharField(max_length=64, unique=True)  # SHA-256, for lookups
    app_version = models.CharField(max_length=32)
    locale = models.CharField(max_length=20, blank=True)
    last_seen = models.DateTimeField()
    revoked_at = models.DateTimeField(null=True)

    class Meta(BaseModel.Meta):
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.CheckConstraint(
                condition=models.Q(platform__in=["android", "ios"]), name="mobile_device_platform_valid"
            )
        ]
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=["user", "-last_seen"], condition=models.Q(revoked_at=None), name="mobile_device_live")
        ]
