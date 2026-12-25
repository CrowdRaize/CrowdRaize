"""MATCH-F02 models: persisted MatchScore per (investor, startup)."""

from typing import ClassVar

from django.conf import settings
from django.contrib.postgres.indexes import GinIndex
from django.contrib.postgres.search import SearchVectorField
from django.db import models

from crowdraise.platform.models import BaseModel


class MatchScore(BaseModel):
    """Persisted deterministic fit score for an (investor, startup) pair."""

    investor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="match_scores",
    )
    startup = models.ForeignKey(
        "startups.Startup",
        on_delete=models.CASCADE,
        related_name="match_scores",
    )
    score = models.PositiveSmallIntegerField()
    breakdown = models.JSONField(default=dict)
    neutral_factors = models.JSONField(default=list)
    weights_version = models.CharField(max_length=10)
    prefs_hash = models.CharField(max_length=64)
    startup_hash = models.CharField(max_length=64)
    computed_at = models.DateTimeField()
    notified_type = models.CharField(max_length=30, blank=True, default="")
    notified_at = models.DateTimeField(null=True, blank=True)

    class Meta(BaseModel.Meta):
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(fields=["investor", "startup"], name="matching_score_unique_pair"),
            models.CheckConstraint(
                condition=models.Q(score__gte=0, score__lte=100),
                name="matching_score_0_100",
            ),
        ]
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=["investor", "-score"], name="matching_inv_score_idx"),
            models.Index(fields=["startup"], name="matching_startup_idx"),
        ]

    def __str__(self) -> str:
        return f"MatchScore(investor={self.investor_id}, startup={self.startup_id}, score={self.score})"


class StartupSearchDoc(BaseModel):
    """MATCH-F05 full-text search index document owned by MATCH (one row per startup)."""

    startup = models.OneToOneField(
        "startups.Startup",
        on_delete=models.CASCADE,
        related_name="search_doc",
    )
    search_vector = SearchVectorField()
    source_hash = models.CharField(max_length=64)

    class Meta(BaseModel.Meta):
        indexes: ClassVar[list[models.Index]] = [
            GinIndex(fields=["search_vector"], name="matching_search_gin_idx"),
        ]

    def __str__(self) -> str:
        return f"StartupSearchDoc(startup={self.startup_id})"
