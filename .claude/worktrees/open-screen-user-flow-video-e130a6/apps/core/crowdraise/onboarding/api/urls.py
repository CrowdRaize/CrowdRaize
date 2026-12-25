from django.urls import path

from crowdraise.onboarding.api import accreditation, admin, documents, eligibility, interview, profile, verification

urlpatterns = [
    path("onboarding/profile", profile.ProfileView.as_view(), name="onboarding-profile"),
    path("users/<uuid:user_id>/profile", profile.PublicFounderProfileView.as_view(), name="public-founder-profile"),
    path("onboarding/role", profile.RoleStepView.as_view(), name="onboarding-role"),
    path("onboarding/state", profile.WizardStateView.as_view(), name="onboarding-state"),
    path("onboarding/steps/cv/skip", profile.SkipCvView.as_view(), name="onboarding-cv-skip"),
    path("onboarding/steps/<str:key>/complete", profile.CompleteStepView.as_view(), name="onboarding-step-complete"),
    path("onboarding/preferences", profile.PreferencesView.as_view(), name="onboarding-preferences"),
    path("onboarding/interview", interview.InterviewView.as_view(), name="onboarding-interview"),
    path("onboarding/interview/current", interview.CurrentInterviewView.as_view(), name="onboarding-interview-current"),
    path(
        "onboarding/interview/<str:interview_id>",
        interview.InterviewDetailView.as_view(),
        name="onboarding-interview-detail",
    ),
    path(
        "onboarding/interview/<str:interview_id>/finish",
        interview.FinishInterviewView.as_view(),
        name="onboarding-interview-finish",
    ),
    path("onboarding/documents", documents.DocumentsView.as_view(), name="onboarding-documents"),
    path(
        "onboarding/documents/<uuid:document_id>/complete",
        documents.DocumentCompleteView.as_view(),
        name="onboarding-document-complete",
    ),
    path("onboarding/documents/<str:document_id>/cv-map", documents.CvMapView.as_view(), name="onboarding-cv-map"),
    path("onboarding/cv/<str:extraction_id>", documents.CvDetailView.as_view(), name="onboarding-cv"),
    path("onboarding/cv/<str:extraction_id>/apply", documents.CvApplyView.as_view(), name="onboarding-cv-apply"),
    path("onboarding/eligibility", eligibility.EligibilityView.as_view(), name="onboarding-eligibility"),
    path("onboarding/verification", verification.VerificationView.as_view(), name="onboarding-verification"),
    path(
        "onboarding/verification/continue",
        verification.VerificationContinueView.as_view(),
        name="onboarding-verification-continue",
    ),
    path("admin/verifications", admin.VerificationListView.as_view(), name="admin-verifications"),
    path("admin/verifications/<str:case_id>", admin.VerificationDetailView.as_view(), name="admin-verification"),
    path(
        "admin/verifications/<str:case_id>/documents/<str:kind>",
        admin.DocumentView.as_view(),
        name="admin-verification-document",
    ),
    path(
        "admin/verifications/<str:case_id>/decision", admin.DecisionView.as_view(), name="admin-verification-decision"
    ),
    path("onboarding/accreditation", accreditation.AccreditationView.as_view(), name="onboarding-accreditation"),
    path("webhooks/accreditation", accreditation.AccreditationWebhookView.as_view(), name="webhook-accreditation"),
]
