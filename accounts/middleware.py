from django.utils import timezone

from .models import UserSession
from .ratelimit import client_ip


class SessionTrackingMiddleware:
    """Records signed-in sessions so users can review and revoke them."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        user = getattr(request, "user", None)
        key = request.session.session_key if hasattr(request, "session") else None
        if user is not None and user.is_authenticated and key:
            now = timezone.now()
            record, created = UserSession.objects.get_or_create(
                session_key=key,
                defaults={
                    "user": user,
                    "ip_address": (client_ip(request) if client_ip(request) != "unknown" else None),
                    "user_agent": request.META.get("HTTP_USER_AGENT", "")[:255],
                },
            )
            if not created and (now - record.last_seen).total_seconds() > 60:
                UserSession.objects.filter(pk=record.pk).update(last_seen=now)
        return response
