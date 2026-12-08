import hashlib
import hmac
import logging

from django.conf import settings
from django.contrib import messages

from .client import LISApiError, LISError

logger = logging.getLogger(__name__)

# Friendly text for LIS error codes (the LIS never sends patient data in errors).
ERROR_TEXT = {
    "PORTAL_DISABLED": "This laboratory has switched off the patient portal.",
    "RATE_LIMITED": "Too many attempts. Please try again later.",
    "TOO_MANY_CODES": "Too many codes requested. Please try again in an hour.",
    "FACILITY_NOT_ALLOWED": "You can only book at the facility where you are registered.",
    "SLOT_TAKEN": "That time was just taken. Please choose another slot.",
    "START_IN_PAST": "That time has already passed. Please choose another slot.",
    "INVALID_INPUT": "Some details were not accepted. Please check and try again.",
    "NOT_FOUND": "That record could not be found.",
}
GENERIC = "The laboratory system is temporarily unavailable. Please try again shortly."


def pseudonym(user):
    """Stable, non-reversible id sent as X-Portal-User (the LIS uses it only for its verify rate limit)."""
    digest = hmac.new(settings.SECRET_KEY.encode(), f"portal-user:{user.pk}".encode(), hashlib.sha256).hexdigest()
    return f"u_{digest[:20]}"


def describe_error(request, exc, link=None):
    """Friendly message for an LIS failure. Revokes the local link when the LIS says it is no longer connected."""
    if isinstance(exc, LISApiError):
        if exc.code == "PATIENT_NOT_LINKED":
            link = link or getattr(request, "lis_link", None)
            if link is not None:
                from patient_links.services import revoke_link  # local import: avoids a circular import

                if revoke_link(link, by="LIS", reason="LIS no longer allows access", request=request):
                    return "Your laboratory connection was ended by the laboratory. Contact them to reconnect."
            return "Your laboratory connection is not active."
        if exc.code in ERROR_TEXT:
            return ERROR_TEXT[exc.code]
    return GENERIC


def lis_call(request, fn, *args, default=None, **kwargs):
    """Call the LIS and degrade gracefully: one friendly warning per request, `default` returned on failure."""
    try:
        return fn(*args, **kwargs)
    except LISError as exc:
        logger.warning("LIS call failed: %s", type(exc).__name__)
        if not getattr(request, "_lis_warned", False):
            messages.warning(request, describe_error(request, exc))
            request._lis_warned = True
        return default


def newest(items, key, limit=5):
    return sorted(items, key=lambda i: i.get(key) or "", reverse=True)[:limit]
