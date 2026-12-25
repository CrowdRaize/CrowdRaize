from django.urls import path

from crowdraise.contracts.api import views

urlpatterns = [
    path("contracts/<uuid:contract_id>/terminate", views.TerminateView.as_view(), name="contract-terminate"),
    path(
        "contracts/<uuid:contract_id>/terminate/<uuid:request_id>/agree",
        views.AgreeTerminationView.as_view(),
        name="contract-terminate-agree",
    ),
    path("contracts", views.ContractListCreateView.as_view(), name="contract-list"),
    path("contracts/<str:contract_id>/history", views.ContractHistoryView.as_view(), name="contract-history"),
    path("contracts/<str:contract_id>", views.ContractDetailView.as_view(), name="contract-detail"),
]
