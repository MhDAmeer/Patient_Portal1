from django.contrib import messages
from django.contrib.auth import login, logout, update_session_auth_hash
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_required
from django.contrib.sessions.models import Session
from django.shortcuts import redirect, render
from django.urls import reverse_lazy
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from audit_logs import services as audit
from notifications.services import notify

from .forms import (
    LoginForm,
    OTPForm,
    PortalPasswordChangeForm,
    PortalPasswordResetForm,
    PortalSetPasswordForm,
    RegisterForm,
)
from .models import OneTimeCode, User, UserSession
from .ratelimit import hit, rate_limited
from .services import OTP_ERRORS, check_code, issue_code, mask_email, revoke_sessions

EMAIL_VERIFY = OneTimeCode.Purpose.EMAIL_VERIFY
MFA = OneTimeCode.Purpose.MFA


def _flash_issue(request, result, email):
    if result == "sent":
        messages.success(request, f"A code was sent to {mask_email(email)}.")
    elif result == "throttled":
        messages.warning(request, "Please wait a moment before requesting another code.")
    else:
        messages.error(request, "We could not send the email. Please try again shortly.")


def _safe_next(request):
    target = request.POST.get("next") or request.GET.get("next") or ""
    ok = url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()}, require_https=request.is_secure())
    return target if ok else ""


def _finish_login(request, user):
    target = request.session.pop("login_next", "") or ""
    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    audit.log(request, "LOGIN", user=user)
    return redirect(target or "dashboard:index")


# ---------------------------------------------------------------- Registration & email verification
@rate_limited("register", 10, 3600)
def register(request):
    if request.user.is_authenticated:
        return redirect("dashboard:index")
    form = RegisterForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        user = User.objects.filter(email=d["email"]).first()
        if user and user.is_active:
            form.add_error("email", "An account with this email already exists. Try logging in.")
        else:
            if user is None:
                user = User.objects.create_user(d["email"], d["password1"], full_name=d["full_name"])
            else:  # unverified account: allow the registrant to restart
                user.full_name = d["full_name"]
                user.set_password(d["password1"])
                user.save()
            audit.log(request, "REGISTERED", user=user)
            _flash_issue(request, issue_code(user, EMAIL_VERIFY), user.email)
            request.session["pending_verify_user"] = user.pk
            return redirect("accounts:verify_email")
    return render(request, "accounts/register.html", {"form": form})


@rate_limited("verify_email", 15, 900)
def verify_email(request):
    uid = request.session.get("pending_verify_user")
    user = User.objects.filter(pk=uid, is_active=False).first() if uid else None
    if not user:
        return redirect("accounts:login")
    form = OTPForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        result = check_code(user, EMAIL_VERIFY, form.cleaned_data["code"])
        if result == "ok":
            user.is_active = True
            user.is_email_verified = True
            user.save(update_fields=["is_active", "is_email_verified"])
            request.session.pop("pending_verify_user", None)
            audit.log(request, "EMAIL_VERIFIED", user=user)
            notify(user, "ACCOUNT", "Welcome to Patient Portal", "Your email is verified and your account is active.")
            messages.success(request, "Email verified. You are now signed in.")
            return _finish_login(request, user)
        form.add_error(None, OTP_ERRORS[result])
    record = OneTimeCode.objects.filter(user=user, purpose=EMAIL_VERIFY).first()
    return render(
        request,
        "accounts/verify_email.html",
        {"form": form, "masked_email": mask_email(user.email), "seconds_left": record.otp_seconds_left if record else 0},
    )


@require_POST
@rate_limited("verify_resend", 10, 3600)
def resend_verification(request):
    uid = request.session.get("pending_verify_user")
    user = User.objects.filter(pk=uid, is_active=False).first() if uid else None
    if not user:
        return redirect("accounts:login")
    _flash_issue(request, issue_code(user, EMAIL_VERIFY), user.email)
    return redirect("accounts:verify_email")


# ---------------------------------------------------------------- Login / logout / MFA
@rate_limited("login_ip", 30, 900)
def login_view(request):
    if request.user.is_authenticated:
        return redirect("dashboard:index")
    form = LoginForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        email, password = form.cleaned_data["email"], form.cleaned_data["password"]
        if not hit(f"rl:login_email:{email}", 8, 900):
            return render(request, "errors/429.html", status=429)
        user = User.objects.filter(email=email).first()
        if not (user and user.check_password(password)):
            audit.log(request, "LOGIN_FAILED", actor=email)
            form.add_error(None, "Invalid email or password.")
        elif not user.is_active:
            if user.is_email_verified:
                form.add_error(None, "This account is disabled. Please contact support.")
            else:  # correct password but email not yet verified
                request.session["pending_verify_user"] = user.pk
                _flash_issue(request, issue_code(user, EMAIL_VERIFY), user.email)
                return redirect("accounts:verify_email")
        else:
            request.session["login_next"] = _safe_next(request)
            if user.mfa_enabled:
                request.session["mfa_user"] = user.pk
                _flash_issue(request, issue_code(user, MFA), user.email)
                return redirect("accounts:mfa")
            return _finish_login(request, user)
    return render(request, "accounts/login.html", {"form": form, "next": _safe_next(request)})


@rate_limited("mfa", 20, 900)
def mfa_verify(request):
    uid = request.session.get("mfa_user")
    user = User.objects.filter(pk=uid, is_active=True).first() if uid else None
    if not user:
        return redirect("accounts:login")
    form = OTPForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        result = check_code(user, MFA, form.cleaned_data["code"])
        if result == "ok":
            request.session.pop("mfa_user", None)
            return _finish_login(request, user)
        audit.log(request, "MFA_FAILED", user=user)
        form.add_error(None, OTP_ERRORS[result])
    record = OneTimeCode.objects.filter(user=user, purpose=MFA).first()
    return render(
        request,
        "accounts/mfa.html",
        {"form": form, "masked_email": mask_email(user.email), "seconds_left": record.otp_seconds_left if record else 0},
    )


@require_POST
@rate_limited("mfa_resend", 10, 3600)
def mfa_resend(request):
    uid = request.session.get("mfa_user")
    user = User.objects.filter(pk=uid, is_active=True).first() if uid else None
    if not user:
        return redirect("accounts:login")
    _flash_issue(request, issue_code(user, MFA), user.email)
    return redirect("accounts:mfa")


@require_POST
def logout_view(request):
    if request.user.is_authenticated:
        audit.log(request, "LOGOUT")
        UserSession.objects.filter(session_key=request.session.session_key).delete()
    logout(request)
    return redirect("dashboard:home")


# ---------------------------------------------------------------- Password reset (Django built-ins)
@method_decorator(rate_limited("pw_reset", 5, 3600), name="dispatch")
class ForgotPasswordView(auth_views.PasswordResetView):
    template_name = "accounts/forgot_password.html"
    email_template_name = "accounts/emails/password_reset.txt"
    html_email_template_name = "accounts/emails/password_reset.html"
    subject_template_name = "accounts/emails/password_reset_subject.txt"
    form_class = PortalPasswordResetForm
    success_url = reverse_lazy("accounts:password_reset_done")


class ResetConfirmView(auth_views.PasswordResetConfirmView):
    template_name = "accounts/password_reset_confirm.html"
    form_class = PortalSetPasswordForm
    success_url = reverse_lazy("accounts:password_reset_complete")

    def form_valid(self, form):
        response = super().form_valid(form)
        revoke_sessions(form.user)
        audit.log(self.request, "PASSWORD_RESET", user=form.user)
        notify(form.user, "SECURITY", "Password reset", "Your password was reset and all sessions were signed out.")
        return response


# ---------------------------------------------------------------- Security page
@login_required
@rate_limited("security", 20, 900, by_user=True)
def security(request):
    user = request.user
    action = request.POST.get("action") if request.method == "POST" else None
    pw_form = PortalPasswordChangeForm(user, request.POST if action == "change_password" else None)

    if action == "change_password" and pw_form.is_valid():
        pw_form.save()
        update_session_auth_hash(request, user)
        revoke_sessions(user, keep_key=request.session.session_key)
        audit.log(request, "PASSWORD_CHANGED", user=user)
        notify(user, "SECURITY", "Password changed", "Your password was changed and other devices were signed out.")
        messages.success(request, "Password updated. Other devices were signed out.")
        return redirect("accounts:security")

    if action == "toggle_mfa":
        if user.check_password(request.POST.get("password", "")):
            user.mfa_enabled = not user.mfa_enabled
            user.save(update_fields=["mfa_enabled"])
            audit.log(request, "MFA_ENABLED" if user.mfa_enabled else "MFA_DISABLED", user=user)
            state = "enabled" if user.mfa_enabled else "disabled"
            notify(user, "SECURITY", f"Two-step sign-in {state}", f"Email code verification at sign-in is now {state}.")
            messages.success(request, f"Two-step sign-in {state}.")
        else:
            messages.error(request, "Incorrect password.")
        return redirect("accounts:security")

    if action == "revoke_session":
        key = request.POST.get("session_key", "")
        if key and key != request.session.session_key:
            revoke_sessions(user, only_key=key)
            audit.log(request, "SESSION_REVOKED", user=user)
            messages.success(request, "Session signed out.")
        return redirect("accounts:security")

    if action == "revoke_others":
        revoke_sessions(user, keep_key=request.session.session_key)
        audit.log(request, "SESSION_REVOKED", user=user, scope="all_others")
        messages.success(request, "All other sessions were signed out.")
        return redirect("accounts:security")

    live_keys = Session.objects.filter(expire_date__gt=timezone.now()).values("session_key")
    sessions = UserSession.objects.filter(user=user, session_key__in=live_keys).order_by("-last_seen")
    return render(
        request,
        "accounts/security.html",
        {"pw_form": pw_form, "sessions": sessions, "current_key": request.session.session_key},
    )
