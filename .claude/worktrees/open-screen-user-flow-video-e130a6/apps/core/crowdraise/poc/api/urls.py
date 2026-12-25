"""URL routes for crowdraise.poc under /api/v1/ (POC-F03+)."""

from django.urls import path

from crowdraise.poc.api import views

urlpatterns = [
    path("startups/<str:startup_id>/members", views.StartupMembersView.as_view(), name="startup-members"),
    path(
        "startups/<str:startup_id>/members/<str:user_id>",
        views.StartupMemberDetailView.as_view(),
        name="startup-member-detail",
    ),
    path("startups/<str:startup_id>/poc", views.StartupPocView.as_view(), name="startup-poc"),
    path("pocs/<str:poc_id>/versions", views.PocVersionListView.as_view(), name="poc-version-list"),
    path("pocs/<str:poc_id>/versions/<str:v>", views.PocVersionDetailView.as_view(), name="poc-version-detail"),
    path(
        "pocs/<str:poc_id>/versions/<str:v>/publish",
        views.PocVersionPublishView.as_view(),
        name="poc-version-publish",
    ),
    path("pocs/<str:poc_id>/live", views.PocLiveView.as_view(), name="poc-live"),
    path("pocs/<str:poc_id>/restore", views.PocRestoreView.as_view(), name="poc-restore"),
    path("pocs/<str:poc_id>/upgrade", views.PocUpgradeView.as_view(), name="poc-upgrade"),
    path("pocs/<str:poc_id>/upgrade/renew", views.PocUpgradeRenewView.as_view(), name="poc-upgrade-renew"),
    path("pocs/<str:poc_id>/check", views.PocCheckView.as_view(), name="poc-check"),
    path("pocs/<str:poc_id>/undo", views.PocUndoView.as_view(), name="poc-undo"),
    path("pocs/<str:poc_id>/preview-link", views.PocPreviewLinkView.as_view(), name="poc-preview-link"),
    path("pocs/<str:poc_id>/edits/visual", views.PocVisualEditView.as_view(), name="poc-visual-edit"),
    path("pocs/<str:poc_id>/edits/chat", views.PocChatEditView.as_view(), name="poc-chat-edit"),
    path(
        "pocs/<str:poc_id>/edits/chat/<str:preview_id>/accept",
        views.PocChatEditAcceptView.as_view(),
        name="poc-chat-edit-accept",
    ),
    path(
        "pocs/<str:poc_id>/edits/chat/<str:preview_id>/reject",
        views.PocChatEditRejectView.as_view(),
        name="poc-chat-edit-reject",
    ),
]
