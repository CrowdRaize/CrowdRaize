"""MATCH API URLs."""

from django.urls import path

from .views import MatchingFeedView, MatchingPreferencesView, MatchingScoreDetailView, MatchingSearchView

urlpatterns = [
    path("matching/preferences", MatchingPreferencesView.as_view(), name="matching-preferences"),
    path("matching/feed", MatchingFeedView.as_view(), name="matching-feed"),
    path("matching/search", MatchingSearchView.as_view(), name="matching-search"),
    path("matching/startups/<uuid:startup_id>/score", MatchingScoreDetailView.as_view(), name="matching-startup-score"),
]
