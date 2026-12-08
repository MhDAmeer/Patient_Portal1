import logging

from django.conf import settings
from django.contrib.sessions.models import Session
from django.core.mail import EmailMultiAlternatives
from django.db import transaction
from django.template.loader import render_to_string

from .models import OneTimeCode, UserSession

logger = logging.getLogger(__name__)

OTP_ERRORS = {
    "invalid": "That code is not correct.",
    "expired": "That code has expired. Please request a new one.",
    "locked": "Too many incorrect attempts. Please request a new code.",
    "none": "There is no active code. Please request a new one.",
}


def mask_email(email):
    local, _, domain = email.partition("@")
    return f"{local[:2]}{'*' * max(len(local) - 2, 3)}@{domain}"


def send_plain_email(subject, body, to, highlighted_code=None):
    """Send an email with both a plain-text body and branded HTML alternative."""
    try:
        body_before, _, body_after = body.partition(highlighted_code) if highlighted_code else (body, "", "")
        email = EmailMultiAlternatives(subject, body, settings.DEFAULT_FROM_EMAIL, [to])
        email.attach_alternative(
            render_to_string(
                "accounts/emails/notification.html",
                {
                    "subject": subject,
                    "body_before": body_before,
                    "body_after": body_after,
                    "highlighted_code": highlighted_code,
                },
            ),
            "text/html",
        )
        email.send()
        return True
    except Exception:  # SMTP/network problems must not crash the request
        logger.exception("Email delivery failed")
        return False


def issue_code(user, purpose):
    """Create or refresh a one-time code and email it. Returns 'sent', 'throttled' or 'failed'."""
    with transaction.atomic():
        record, _ = OneTimeCode.objects.select_for_update().get_or_create(user=user, purpose=purpose)
        if not record.can_resend():
            return "throttled"
        code = record.issue_otp()
        record.save()
    minutes = settings.OTP_TTL_SECONDS // 60
    if purpose == OneTimeCode.Purpose.EMAIL_VERIFY:
        subject, intro = "Verify your Patient Portal account", "Use this code to verify your email address"
    else:
        subject, intro = "Your Patient Portal sign-in code", "Use this code to finish signing in"
    body = (
        f"Hello {user.get_short_name()},\n\n{intro}:\n\n    {code}\n\n"
        f"The code expires in {minutes} minutes. If this was not you, you can ignore this email."
    )
    return "sent" if send_plain_email(subject, body, user.email, highlighted_code=code) else "failed"


def check_code(user, purpose, code):
    with transaction.atomic():
        record = OneTimeCode.objects.select_for_update().filter(user=user, purpose=purpose).first()
        if not record:
            return "none"
        result = record.check_otp(code)
        record.save()
    return result


def revoke_sessions(user, keep_key=None, only_key=None):
    qs = UserSession.objects.filter(user=user)
    if keep_key:
        qs = qs.exclude(session_key=keep_key)
    if only_key:
        qs = qs.filter(session_key=only_key)
    keys = list(qs.values_list("session_key", flat=True))
    Session.objects.filter(session_key__in=keys).delete()
    qs.delete()
