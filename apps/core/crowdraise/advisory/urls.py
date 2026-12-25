from django.urls import path

from crowdraise.advisory import views

urlpatterns = [
    path("startups/<str:startup_id>/feasibility", views.FeasibilityView.as_view(), name="feasibility"),
    path("advisory/sessions", views.SessionListCreateView.as_view(), name="advisory-sessions"),
    path("advisory/sessions/<str:session_id>", views.SessionDetailView.as_view(), name="advisory-session"),
    path(
        "advisory/sessions/<str:session_id>/messages",
        views.MessageCreateView.as_view(),
        name="advisory-messages",
    ),
]
