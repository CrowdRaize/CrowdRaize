from typing import ClassVar

from django.db import models
from django.utils import timezone

from crowdraise.platform.models import BaseModel


class OutboxEvent(BaseModel):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        DISPATCHED = "dispatched", "Dispatched"
        FAILED = "failed", "Failed"

    type = models.CharField(max_length=100, db_index=True)
    payload = models.JSONField(default=dict)
    dedupe_key = models.CharField(max_length=200, unique=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    attempts = models.PositiveIntegerField(default=0)
    available_at = models.DateTimeField(default=timezone.now, db_index=True)
    dispatched_at = models.DateTimeField(null=True)
    last_error = models.TextField(blank=True)
    request_id = models.CharField(max_length=128, blank=True)

    class Meta(BaseModel.Meta):
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=["status", "available_at"], name="events_outbox_due_idx")
        ]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.CheckConstraint(
                condition=models.Q(status__in=["pending", "dispatched", "failed"]), name="events_outbox_status_valid"
            )
        ]


class HandlerRun(BaseModel):
    """Processed marker: one row per (event, handler). `succeeded` ends it; `failed` with attempts below the limit
    is a handler that will be retried, at the limit it is a permanent failure."""

    class Status(models.TextChoices):
        SUCCEEDED = "succeeded", "Succeeded"
        FAILED = "failed", "Failed"

    event = models.ForeignKey(OutboxEvent, on_delete=models.CASCADE, related_name="handler_runs")
    handler = models.CharField(max_length=200)
    status = models.CharField(max_length=12, choices=Status.choices)
    attempts = models.PositiveIntegerField(default=0)
    last_error = models.TextField(blank=True)

    class Meta(BaseModel.Meta):
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(fields=["event", "handler"], name="events_handlerrun_event_handler_uniq"),
            models.CheckConstraint(
                condition=models.Q(status__in=["succeeded", "failed"]), name="events_handlerrun_status_valid"
            ),
        ]
