from django.conf import settings

from notifications.models import Notification
from patient_links.services import connection_status, get_current_link, request_links


def portal(request):
    """Template context shared by every page: LIS status, unread notifications, mock-mode flag."""
    ctx = {"lis_mock_mode": settings.LIS_MOCK_ENABLED}
    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated:
        links = request_links(request)
        status, _ = connection_status(user, links)
        notes = Notification.objects.filter(user=user)
        ctx.update(
            lis_status=status,
            lis_connected=status == "CONNECTED",
            lis_links=links,
            lis_current=get_current_link(request),
            unread_count=notes.filter(is_read=False).count(),
            recent_notifications=notes[:5],
        )
    return ctx
