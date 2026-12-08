from accounts.ratelimit import client_ip

from .models import AuditLog


def log(request, action, *, user=None, actor="", target="", **detail):
    """Write an audit entry. `request` may be None for system or webhook events."""
    if user is None and request is not None and getattr(request, "user", None) and request.user.is_authenticated:
        user = request.user
    ip = client_ip(request) if request is not None else None
    if ip == "unknown":
        ip = None
    return AuditLog.objects.create(
        user=user,
        actor=actor or (user.email if user else "anonymous"),
        action=action,
        target=target[:120],
        ip_address=ip or None,
        detail=detail,
    )


# Friendly labels for the "Recent activity" list shown to patients.
USER_VISIBLE_ACTIONS = {
    "LOGIN": "Signed in",
    "PASSWORD_CHANGED": "Password changed",
    "EMAIL_VERIFIED": "Email verified",
    "LIS_DETAILS_MATCHED": "Patient details verified",
    "LIS_OTP_VERIFIED": "Email code verified",
    "LIS_APPROVAL_SUBMITTED": "LIS approval requested",
    "LIS_APPROVED": "LIS connection approved",
    "LIS_REJECTED": "LIS connection not approved",
    "LIS_DISCONNECTED": "LIS account disconnected",
    "LIS_REVOKED": "Laboratory ended a connection",
    "APPOINTMENT_BOOKED": "Appointment booked",
    "PROFILE_UPDATED": "Profile updated",
}
