from typing import ClassVar

from django.conf import settings
from django.db import models

from crowdraise.integrations import constants as c
from crowdraise.platform.fields import EncryptedTextField
from crowdraise.platform.models import BaseModel


class Integration(BaseModel):
    """A founder's read-only connection of one startup to Jira or Notion. Tokens are encrypted and never shown."""

    startup = models.ForeignKey("startups.Startup", on_delete=models.PROTECT, related_name="integrations")
    founder = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    provider = models.CharField(max_length=10, choices=[(p, p) for p in c.PROVIDERS])
    enc_access_token = EncryptedTextField(blank=True, default="")
    enc_refresh_token = EncryptedTextField(blank=True, default="")
    token_expires_at = models.DateTimeField(null=True, blank=True)
    scopes = models.JSONField(default=list, blank=True)
    account_ref = models.CharField(max_length=100, blank=True)
    account_name = models.CharField(max_length=200, blank=True)
    resources = models.JSONField(default=list, blank=True)
    status = models.CharField(max_length=10, choices=[(s, s) for s in c.STATUSES], default=c.CONNECTED)
    last_synced_at = models.DateTimeField(null=True, blank=True)
    last_error = models.CharField(max_length=300, blank=True)
    consecutive_failures = models.PositiveSmallIntegerField(default=0)

    class Meta(BaseModel.Meta):
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(fields=["startup", "provider"], name="uniq_integration_startup_provider"),
        ]

    def __repr__(self) -> str:
        return f"<Integration {self.pk} {self.provider} {self.status}>"

    __str__ = __repr__


class OAuthState(BaseModel):
    """CSRF + PKCE state of one connect attempt: single use, 10 minutes."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    startup = models.ForeignKey("startups.Startup", on_delete=models.CASCADE, related_name="+")
    provider = models.CharField(max_length=10)
    state = models.CharField(max_length=64, unique=True)
    code_verifier = EncryptedTextField()
    expires_at = models.DateTimeField()
    consumed_at = models.DateTimeField(null=True, blank=True)


class McpGrant(BaseModel):
    """A 60-second single-use grant the AI service redeems for one sync. Only the SHA-256 hash is stored."""

    integration = models.ForeignKey(Integration, on_delete=models.CASCADE, related_name="grants")
    token_hash = models.CharField(max_length=64, unique=True)
    expires_at = models.DateTimeField()
    consumed_at = models.DateTimeField(null=True, blank=True)


class ProgressSnapshot(BaseModel):
    """Normalised progress read from Jira or Notion. The newest per (startup, provider) is the current one."""

    startup = models.ForeignKey("startups.Startup", on_delete=models.CASCADE, related_name="progress_snapshots")
    integration = models.ForeignKey(Integration, on_delete=models.CASCADE, related_name="snapshots")
    provider = models.CharField(max_length=10)
    items = models.JSONField(default=list)
    metrics = models.JSONField(default=dict)
    fetched_at = models.DateTimeField()
    trigger = models.CharField(max_length=10)
    content_hash = models.CharField(max_length=64)

    class Meta(BaseModel.Meta):
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=["startup", "provider", "-fetched_at"], name="snapshot_startup_provider_idx")
        ]
