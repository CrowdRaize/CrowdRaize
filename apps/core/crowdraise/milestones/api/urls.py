from django.urls import path

from crowdraise.milestones.api import views

urlpatterns = [
    path("contracts/<str:contract_id>/milestones", views.ContractMilestonesView.as_view(), name="contract-milestones"),
    path("contracts/<str:contract_id>/statement", views.ContractStatementView.as_view(), name="contract-statement"),
    path("milestones/<str:milestone_id>/submit", views.MilestoneSubmitView.as_view(), name="milestone-submit"),
    path("milestones/<str:milestone_id>/approve", views.MilestoneApproveView.as_view(), name="milestone-approve"),
    path("milestones/<str:milestone_id>/reject", views.MilestoneRejectView.as_view(), name="milestone-reject"),
    path("payouts", views.PayoutListView.as_view(), name="payouts-list"),
    path("admin/payouts", views.AdminPayoutListView.as_view(), name="admin-payouts-list"),
    path("payouts/onboarding", views.PayoutOnboardingView.as_view(), name="payouts-onboarding"),
    path("payouts/account", views.PayoutAccountView.as_view(), name="payouts-account"),
    path(
        "admin/milestones/escalated",
        views.AdminEscalatedMilestonesView.as_view(),
        name="admin-milestones-escalated",
    ),
    path(
        "admin/milestones/<str:milestone_id>/decision",
        views.AdminMilestoneDecisionView.as_view(),
        name="admin-milestone-decision",
    ),
]
