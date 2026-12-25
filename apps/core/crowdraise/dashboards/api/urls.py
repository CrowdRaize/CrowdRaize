from django.urls import path

from crowdraise.dashboards.api import views

urlpatterns = [
    path("dashboards/founder", views.FounderDashboardView.as_view(), name="dashboard-founder"),
    path("dashboards/investor", views.InvestorDashboardView.as_view(), name="dashboard-investor"),
]
