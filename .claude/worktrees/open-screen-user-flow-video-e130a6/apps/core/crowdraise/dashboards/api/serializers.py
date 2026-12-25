"""Response serializers (OpenAPI only; views return dicts built by services)."""

from typing import Any

from rest_framework import serializers


class MoneyMap(serializers.DictField):
    child = serializers.IntegerField()


class PitchViewsSerializer(serializers.Serializer[Any]):
    views = serializers.IntegerField()
    unique_viewers = serializers.IntegerField()
    window_days = serializers.IntegerField()


class FounderMetricsSerializer(serializers.Serializer[Any]):
    total_raised = MoneyMap()
    held_balance = MoneyMap()
    released = MoneyMap()
    fees_deducted = MoneyMap()
    refunded = MoneyMap()
    committed = MoneyMap()
    active_contracts = serializers.IntegerField()
    active_investors = serializers.IntegerField()
    pending_offers = serializers.IntegerField()
    deals = serializers.DictField(child=serializers.IntegerField())
    pitch_views = PitchViewsSerializer(allow_null=True)


class FounderDashboardSerializer(serializers.Serializer[Any]):
    as_of = serializers.DateTimeField()
    metrics = FounderMetricsSerializer()
    startups = serializers.ListField(child=serializers.DictField())
    contracts = serializers.ListField(child=serializers.DictField())
    milestones_timeline = serializers.ListField(child=serializers.DictField())
    funding_series = serializers.ListField(child=serializers.DictField())
    activity = serializers.ListField(child=serializers.DictField())


class ActivityItemSerializer(serializers.Serializer[Any]):
    kind = serializers.CharField()
    text = serializers.CharField()
    at = serializers.DateTimeField()
    link = serializers.CharField()


class InvestorMetricsSerializer(serializers.Serializer[Any]):
    deployed = MoneyMap()
    released = MoneyMap()
    held_balance = MoneyMap()
    fees_paid = MoneyMap()
    refunded = MoneyMap()
    total_returns = MoneyMap()
    roi_pct = serializers.DictField(child=serializers.CharField())
    committed = MoneyMap()
    startups_count = serializers.IntegerField()
    active_contracts = serializers.IntegerField()
    deals = serializers.DictField(child=serializers.IntegerField())
    active_deals = serializers.IntegerField()
    awaiting_my_review = serializers.IntegerField()


class InvestorDashboardSerializer(serializers.Serializer[Any]):
    as_of = serializers.DateTimeField()
    metrics = InvestorMetricsSerializer()
    portfolio_health = serializers.DictField()
    investments = serializers.ListField(child=serializers.DictField())
