from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Appointment


class AppointmentListAPI(APIView):
    def get(self, request):
        rows = Appointment.objects.filter(user=request.user).order_by("-start")[:100]
        return Response(
            [
                {"id": a.id, "facility": a.facility_name, "service": a.service_name, "start": a.start, "status": a.status}
                for a in rows
            ]
        )
