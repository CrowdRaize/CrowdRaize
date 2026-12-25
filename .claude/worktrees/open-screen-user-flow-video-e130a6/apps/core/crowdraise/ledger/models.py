from typing import ClassVar

from django.db import models

from crowdraise.ledger import constants as c
from crowdraise.platform.models import BaseModel


class LedgerAccount(BaseModel):
    """Where money sits at the payment provider, from CrowdRaise's point of view. Insert-only (DB trigger)."""

    kind = models.CharField(max_length=30, choices=[(k, k) for k in c.ACCOUNT_KINDS])
    owner_type = models.CharField(max_length=20, choices=[(o, o) for o in c.OWNER_TYPES])
    owner_id = models.UUIDField(null=True, blank=True)
    currency = models.CharField(max_length=3)

    class Meta(BaseModel.Meta):
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(
                fields=["kind", "owner_type", "owner_id", "currency"],
                condition=models.Q(owner_id__isnull=False),
                name="ledger_account_unique_owned",
            ),
            models.UniqueConstraint(
                fields=["kind", "owner_type", "currency"],
                condition=models.Q(owner_id__isnull=True),
                name="ledger_account_unique_platform",
            ),
            models.CheckConstraint(condition=models.Q(currency__regex=r"^[A-Z]{3}$"), name="ledger_account_currency"),
            models.CheckConstraint(
                condition=models.Q(owner_type="platform") | models.Q(owner_id__isnull=False),
                name="ledger_account_owner_present",
            ),
            models.CheckConstraint(condition=models.Q(kind__in=c.ACCOUNT_KINDS), name="ledger_account_kind_valid"),
        ]

    def __str__(self) -> str:
        return f"{self.kind}:{self.owner_type}:{self.owner_id or '-'}:{self.currency}"


class JournalEntry(BaseModel):
    """One balanced movement of money. Append-only; corrections are reversing entries."""

    kind = models.CharField(max_length=40)
    ref_type = models.CharField(max_length=40)
    ref_id = models.UUIDField(null=True, blank=True)
    currency = models.CharField(max_length=3)
    idempotency_key = models.CharField(max_length=200, unique=True)
    contract_id = models.UUIDField(null=True, blank=True, db_index=True)
    created_by = models.UUIDField(null=True, blank=True)
    memo = models.CharField(max_length=c.MEMO_MAX, blank=True)
    reverses = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True, related_name="reversals")

    class Meta(BaseModel.Meta):
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=["ref_type", "ref_id"], name="ledger_entry_ref_idx"),
        ]

    def __str__(self) -> str:
        return f"JournalEntry {self.pk} ({self.kind})"


class Posting(BaseModel):
    """One line of an entry: positive = debit, negative = credit, never 0."""

    entry = models.ForeignKey(JournalEntry, on_delete=models.PROTECT, related_name="postings")
    account = models.ForeignKey(LedgerAccount, on_delete=models.PROTECT, related_name="postings")
    amount_minor = models.BigIntegerField()
    currency = models.CharField(max_length=3)

    class Meta(BaseModel.Meta):
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.CheckConstraint(condition=~models.Q(amount_minor=0), name="ledger_posting_nonzero"),
        ]
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=["account", "id"], name="ledger_posting_account_idx"),
            models.Index(fields=["entry"], name="ledger_posting_entry_idx"),
        ]

    def __str__(self) -> str:
        return f"Posting {self.pk} ({self.amount_minor})"
