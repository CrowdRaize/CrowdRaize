from django.urls import path

from crowdraise.files import views

urlpatterns = [
    path("files/presign", views.PresignView.as_view(), name="file-presign"),
    path("files/<uuid:document_id>/complete", views.CompleteView.as_view(), name="file-complete"),
    path("files/<uuid:document_id>/download", views.DownloadView.as_view(), name="file-download"),
    path("files/<uuid:document_id>", views.DocumentView.as_view(), name="file-detail"),
]
