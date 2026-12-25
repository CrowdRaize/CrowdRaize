"""The append-only, hash-chained audit log. Rows are written only by `crowdraise.audit.services.record`."""

from typing import Any

from django.db import models


class AuditLog(models.Model):
    """One audit entry. The key is the gapless `seq` (not a UUID): verification depends on contiguity.

    A database trigger (migration 0002) rejects UPDATE, DELETE and TRUNCATE; the overrides below only fail earlier
    with a clearer error in Python.
    """

    seq = models.BigIntegerField(primary_key=True)
    ts = models.DateTimeField()
    actor_id = models.UUIDField(null=True)
    actor_role = models.CharField(max_length=32)
    action = models.CharField(max_length=100, db_index=True)
    target_type = models.CharField(max_length=64, db_index=True)
    target_id = models.CharField(max_length=64, db_index=True)
    data = models.JSONField(default=dict)
    prev_hash = models.CharField(max_length=64)
    hash = models.CharField(max_length=64, unique=True)

    class Meta:
        ordering = ("seq",)
        constraints = [models.CheckConstraint(condition=models.Q(seq__gte=1), name="audit_auditlog_seq_positive")]

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise RuntimeError("audit log is append-only")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise RuntimeError("audit log is append-only")
