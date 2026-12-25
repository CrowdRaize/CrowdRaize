from django.urls import path

from crowdraise.platform import internal, views

health_urlpatterns = [
    path("health/live", views.health_live, name="health-live"),
    path("health/ready", views.health_ready, name="health-ready"),
]

api_urlpatterns = [
    path("config", views.ConfigView.as_view(), name="config"),
]

internal_urlpatterns = [
    path("ping", internal.PingView.as_view(), name="internal-ping"),
    path("rt/authorize", internal.RealtimeAuthorizeView.as_view(), name="internal-rt-authorize"),
]
