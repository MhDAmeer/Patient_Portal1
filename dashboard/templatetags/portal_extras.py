from datetime import date, datetime

from django import template
from django.utils.dateparse import parse_date, parse_datetime

register = template.Library()

_OK = {"CONNECTED", "APPROVED", "RELEASED", "FINAL", "COMPLETED", "CONFIRMED", "NORMAL", "ACTIVE", "VERIFIED"}
_WARN = {
    "ADMIN_APPROVAL_PENDING", "OTP_VERIFICATION_PENDING", "OTP_VERIFIED", "DETAILS_VERIFICATION_PENDING",
    "REVIEW_REQUIRED", "REQUESTED", "PENDING", "IN_PROGRESS", "COLLECTED", "PROCESSING", "LOW", "HIGH", "ABNORMAL",
}
_BAD = {"REJECTED", "CRITICAL", "CANCELLED", "DECLINED", "REVOKED", "DISCONNECTED"}


def _key(value):
    return str(value or "").strip().upper().replace(" ", "_")


@register.filter
def badge(value):
    """CSS modifier for a status badge."""
    key = _key(value)
    if key in _OK:
        return "ok"
    if key in _WARN:
        return "warn"
    if key in _BAD:
        return "bad"
    return "info"


@register.filter
def label(value):
    return str(value or "").replace("_", " ").title()


@register.filter
def lis_dt(value):
    """Parse an ISO date/datetime string from the LIS so Django's |date filter can format it."""
    if not value:
        return None
    if isinstance(value, (datetime, date)):
        return value
    text = str(value)
    return parse_datetime(text) or parse_date(text)
