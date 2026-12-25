from django.urls import URLPattern, URLResolver, path

from crowdraise.auth import admin_views, mfa_views, views

urlpatterns: list[URLPattern | URLResolver] = [
    path("auth/register", views.RegisterView.as_view(), name="auth-register"),
    path("auth/login", views.LoginView.as_view(), name="auth-login"),
    path("auth/login/mfa", mfa_views.LoginMfaView.as_view(), name="auth-login-mfa"),
    path("auth/mfa/enroll", mfa_views.MfaEnrollView.as_view(), name="auth-mfa-enroll"),
    path("auth/mfa/enroll/confirm", mfa_views.MfaEnrollConfirmView.as_view(), name="auth-mfa-enroll-confirm"),
    path("auth/mfa/recovery-codes", mfa_views.RecoveryCodesView.as_view(), name="auth-mfa-recovery-codes"),
    path("auth/verify-email", views.VerifyEmailView.as_view(), name="auth-verify-email"),
    path("auth/verify-email/resend", views.ResendVerificationView.as_view(), name="auth-verify-email-resend"),
    path("auth/password/reset", views.PasswordResetView.as_view(), name="auth-password-reset"),
    path("auth/password/reset/confirm", views.PasswordResetConfirmView.as_view(), name="auth-password-reset-confirm"),
    path("auth/password/change", views.PasswordChangeView.as_view(), name="auth-password-change"),
    path("auth/social/complete-role", views.SocialCompleteRoleView.as_view(), name="auth-social-complete-role"),
    path("auth/social/<str:provider>", views.SocialSignInView.as_view(), name="auth-social"),
    path("auth/deactivate", views.DeactivateView.as_view(), name="auth-deactivate"),
    path("admin/users/<uuid:user_id>/suspend", admin_views.AdminSuspendView.as_view(), name="admin-user-suspend"),
    path(
        "admin/users/<uuid:user_id>/reactivate", admin_views.AdminReactivateView.as_view(), name="admin-user-reactivate"
    ),
    path("auth/admin-invite/accept", views.AcceptAdminInviteView.as_view(), name="auth-admin-invite-accept"),
    path("admin/admins", admin_views.AdminListCreateView.as_view(), name="admin-admins"),
    path("admin/admins/<uuid:user_id>", admin_views.AdminDetailView.as_view(), name="admin-admin-detail"),
    path(
        "admin/admins/<uuid:user_id>/deactivate",
        admin_views.AdminDeactivateView.as_view(),
        name="admin-admin-deactivate",
    ),
    path(
        "admin/admins/<uuid:user_id>/resend-invite",
        admin_views.AdminResendInviteView.as_view(),
        name="admin-admin-resend-invite",
    ),
    path("auth/token/refresh", views.RefreshView.as_view(), name="auth-token-refresh"),
    path("auth/logout", views.LogoutView.as_view(), name="auth-logout"),
    path("auth/logout-all", views.LogoutAllView.as_view(), name="auth-logout-all"),
    path("auth/me", views.MeView.as_view(), name="auth-me"),
    path("auth/sessions", views.SessionListView.as_view(), name="auth-sessions"),
    path("auth/sessions/<uuid:family_id>", views.SessionDetailView.as_view(), name="auth-session-detail"),
]
