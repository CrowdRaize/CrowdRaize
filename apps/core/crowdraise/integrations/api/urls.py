from django.urls import path

from crowdraise.integrations.api import views

urlpatterns = [
    path("startups/<str:startup_id>/progress", views.StartupProgressView.as_view(), name="startup-progress"),
    path(
        "startups/<str:startup_id>/progress/live", views.StartupProgressLiveView.as_view(), name="startup-progress-live"
    ),
    path("integrations/oauth/start", views.OAuthStartView.as_view(), name="integration-oauth-start"),
    path("integrations/oauth/callback", views.OAuthCallbackView.as_view(), name="integration-oauth-callback"),
    path("integrations/connections", views.ConnectionListView.as_view(), name="integration-list"),
    path(
        "integrations/connections/<str:integration_id>", views.ConnectionDetailView.as_view(), name="integration-detail"
    ),
    path(
        "integrations/connections/<str:integration_id>/sync",
        views.ConnectionSyncView.as_view(),
        name="integration-sync",
    ),
    path(
        "integrations/connections/<str:integration_id>/resources",
        views.ConnectionResourcesView.as_view(),
        name="integration-resources",
    ),
]

internal_urlpatterns = [
    path("integrations/grants/redeem", views.GrantRedeemView.as_view(), name="integration-grant-redeem"),
]
