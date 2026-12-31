from django.urls import path

from crowdraise.mentor.api import views

urlpatterns = [
    path("admin/kb/documents", views.KnowledgeDocListView.as_view(), name="admin-kb-documents"),
    path("admin/kb/documents/<uuid:kb_document_id>", views.KnowledgeDocDetailView.as_view(), name="admin-kb-document"),
    path("mentor/<str:startup_id>/messages", views.MessageView.as_view(), name="mentor-messages"),
    path("mentor/<str:startup_id>/history", views.HistoryView.as_view(), name="mentor-history"),
    path("mentor/<str:startup_id>/action-items", views.ActionItemListView.as_view(), name="mentor-items"),
    path(
        "mentor/<str:startup_id>/action-items/<uuid:item_id>",
        views.ActionItemView.as_view(),
        name="mentor-item",
    ),
]
