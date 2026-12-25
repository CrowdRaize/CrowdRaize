from django.urls import path

from . import views

urlpatterns = [
    path("disputes", views.Raise.as_view()),
    path("disputes/<uuid:pk>", views.Detail.as_view()),
    path("contracts/<uuid:pk>/withdraw", views.Withdraw.as_view()),
    path("contracts/<uuid:pk>/disputes", views.History.as_view()),
]
