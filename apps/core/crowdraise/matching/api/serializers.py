"""MATCH-F03 serializers."""

from rest_framework import serializers


class MatchingPreferencesInputSerializer(serializers.Serializer[dict[str, object]]):
    industries = serializers.ListField(child=serializers.CharField(), required=True)
    stages = serializers.ListField(child=serializers.CharField(), required=True)
    ticket_min_minor = serializers.IntegerField(allow_null=True, required=True)
    ticket_max_minor = serializers.IntegerField(allow_null=True, required=True)
    currency = serializers.CharField(required=True)
    risk_appetite = serializers.CharField(allow_null=True, required=True)


class MatchingPreferencesResponseSerializer(serializers.Serializer[dict[str, object]]):
    industries = serializers.ListField(child=serializers.CharField())
    stages = serializers.ListField(child=serializers.CharField())
    ticket_min_minor = serializers.IntegerField(allow_null=True)
    ticket_max_minor = serializers.IntegerField(allow_null=True)
    currency = serializers.CharField()
    risk_appetite = serializers.CharField(allow_null=True)
    profile_completeness_pct = serializers.IntegerField()
    profile_complete = serializers.BooleanField()
    missing_fields = serializers.ListField(child=serializers.CharField())


class StartupCardSerializer(serializers.Serializer[dict[str, object]]):
    startup_id = serializers.UUIDField()
    name = serializers.CharField()
    tagline = serializers.CharField()
    industry = serializers.CharField()
    stage = serializers.CharField()
    funding_ask_minor = serializers.IntegerField(allow_null=True)
    currency = serializers.CharField()
    equity_offered_pct = serializers.CharField(allow_null=True)
    score = serializers.IntegerField()
    match_pct = serializers.IntegerField()
    has_live_poc = serializers.BooleanField()
    published_at = serializers.DateTimeField(allow_null=True)
    founder = serializers.DictField(required=False)


class DiscoveryMetaSerializer(serializers.Serializer[dict[str, object]]):
    disclaimer = serializers.CharField()
    advisory_scope = serializers.CharField()
    ai_generated = serializers.BooleanField()
    profile_completeness_pct = serializers.IntegerField()
    profile_complete = serializers.BooleanField()
    scores_refreshing = serializers.BooleanField()
    accreditation_status = serializers.CharField()
    total_is_capped = serializers.BooleanField(required=False)


class MatchingFeedResponseSerializer(serializers.Serializer[dict[str, object]]):
    results = StartupCardSerializer(many=True)
    next_cursor = serializers.CharField(allow_null=True)
    meta = DiscoveryMetaSerializer()


class MatchingSearchResponseSerializer(serializers.Serializer[dict[str, object]]):
    results = StartupCardSerializer(many=True)
    next_cursor = serializers.CharField(allow_null=True)
    total_estimate = serializers.IntegerField()
    meta = DiscoveryMetaSerializer()


class ScoreDetailResponseSerializer(serializers.Serializer[dict[str, object]]):
    startup_id = serializers.UUIDField()
    score = serializers.IntegerField()
    breakdown = serializers.DictField(child=serializers.FloatField())
    weights = serializers.DictField(child=serializers.IntegerField())
    weights_version = serializers.CharField()
    neutral_factors = serializers.ListField(child=serializers.CharField())
    reasons = serializers.ListField(child=serializers.CharField())
    profile_completeness_pct = serializers.IntegerField()
    profile_complete = serializers.BooleanField()
    disclaimer = serializers.CharField()
    advisory_scope = serializers.CharField()
    ai_generated = serializers.BooleanField()
