from rest_framework.permissions import BasePermission

from .services import get_current_link


class IsConnectedPatient(BasePermission):
    """Allows access only to signed-in users with an active, administrator-approved LIS link."""

    message = "Connect your LIS account to access this information."

    def has_permission(self, request, view):
        if not (request.user and request.user.is_authenticated):
            return False
        link = get_current_link(request._request)
        request.lis_link = link
        request._request.lis_link = link
        return link is not None
