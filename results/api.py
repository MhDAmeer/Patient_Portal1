from rest_framework.response import Response
from rest_framework.views import APIView

from lis_integration.client import LISError, get_client
from patient_links.decorators import log_access
from patient_links.permissions import IsConnectedPatient


class ResultListAPI(APIView):
    permission_classes = [IsConnectedPatient]

    def get(self, request):
        try:
            data = get_client().list_results(request.lis_link.tenant_slug, request.lis_link.lis_patient_id)
        except LISError:
            return Response({"detail": "Laboratory system unavailable."}, status=502)
        log_access(request, "api:results")
        return Response(data)
