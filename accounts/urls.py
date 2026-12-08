from django.contrib.auth import views as auth_views
from django.urls import path

from . import views

app_name = "accounts"

urlpatterns = [
    path("register/", views.register, name="register"),
    path("verify-email/", views.verify_email, name="verify_email"),
    path("verify-email/resend/", views.resend_verification, name="resend_verification"),
    path("login/", views.login_view, name="login"),
    path("login/verify/", views.mfa_verify, name="mfa"),
    path("login/verify/resend/", views.mfa_resend, name="mfa_resend"),
    path("logout/", views.logout_view, name="logout"),
    path("security/", views.security, name="security"),
    path("forgot-password/", views.ForgotPasswordView.as_view(), name="forgot_password"),
    path(
        "forgot-password/sent/",
        auth_views.PasswordResetDoneView.as_view(template_name="accounts/password_reset_done.html"),
        name="password_reset_done",
    ),
    path("reset/<uidb64>/<token>/", views.ResetConfirmView.as_view(), name="password_reset_confirm"),
    path(
        "reset/done/",
        auth_views.PasswordResetCompleteView.as_view(template_name="accounts/password_reset_complete.html"),
        name="password_reset_complete",
    ),
]
