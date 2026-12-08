from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Notification


class NotificationListAPI(APIView):
    def get(self, request):
        items = Notification.objects.filter(user=request.user)[:50]
        data = [
            {"id": n.id, "kind": n.kind, "title": n.title, "message": n.message, "is_read": n.is_read, "created_at": n.created_at}
            for n in items
        ]
        return Response({"unread": Notification.objects.filter(user=request.user, is_read=False).count(), "results": data})


class NotificationReadAPI(APIView):
    def post(self, request, pk):
        updated = Notification.objects.filter(pk=pk, user=request.user).update(is_read=True)
        return Response({"updated": bool(updated)}, status=200 if updated else 404)
