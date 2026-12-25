from django.urls import path

from crowdraise.audit import views

urlpatterns = [
    path("admin/audit", views.AuditListView.as_view(), name="audit-list"),
    path("admin/audit/verify", views.AuditVerifyView.as_view(), name="audit-verify"),
    path("admin/audit/export", views.AuditExportView.as_view(), name="audit-export"),
]
