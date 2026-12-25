from django.urls import path

from crowdraise.startups import views

urlpatterns = [
    path("startups", views.StartupListCreateView.as_view(), name="startup-list"),
    path("startups/<str:startup_id>", views.StartupDetailView.as_view(), name="startup-detail"),
    path("startups/<str:startup_id>/pitch", views.PitchView.as_view(), name="pitch"),
    path("startups/<str:startup_id>/pitch/steps/<str:key>", views.PitchStepView.as_view(), name="pitch-step"),
    path(
        "startups/<str:startup_id>/pitch/steps/<str:key>/force-complete",
        views.PitchForceCompleteView.as_view(),
        name="pitch-force-complete",
    ),
    path("startups/<str:startup_id>/context", views.ContextView.as_view(), name="context"),
    path("startups/<str:startup_id>/context/versions", views.ContextVersionsView.as_view(), name="context-versions"),
    path(
        "startups/<str:startup_id>/context/versions/<str:version>",
        views.ContextVersionView.as_view(),
        name="context-version",
    ),
    path("startups/<str:startup_id>/generate", views.GenerateView.as_view(), name="generate"),
    path("startups/<str:startup_id>/artifacts", views.ArtifactListView.as_view(), name="artifact-list"),
    path("startups/<str:startup_id>/artifacts/<str:kind>", views.ArtifactKindView.as_view(), name="artifact-request"),
    path("artifacts/<str:artifact_id>", views.ArtifactDetailView.as_view(), name="artifact-detail"),
    path("startups/<str:startup_id>/issuer", views.StartupIssuerView.as_view(), name="startup-issuer"),
    path("startups/<str:startup_id>/issuer/ein", views.StartupEinView.as_view(), name="startup-issuer-ein"),
    path("startups/<str:startup_id>/form-d", views.StartupFormDView.as_view(), name="startup-form-d"),
    path("artifacts/<str:artifact_id>/recheck", views.ArtifactRecheckView.as_view(), name="artifact-recheck"),
    path("artifacts/<str:artifact_id>/download", views.ArtifactDownloadView.as_view(), name="artifact-download"),
    path("startups/<str:startup_id>/publish", views.PublishView.as_view(), name="publish"),
    path("startups/<str:startup_id>/public", views.PublicPitchView.as_view(), name="public-pitch"),
]
