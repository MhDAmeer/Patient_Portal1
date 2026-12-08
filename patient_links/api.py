import hashlib
import hmac
import json
import logging
import time

from django.conf import settings
from django.db import IntegrityError
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from appointments.models import Appointment
from audit_logs import services as audit
from notifications.services import notify

from . import services
from .models import PatientLink, ProcessedEvent

logger = logging.getLogger(__name__)


class ConnectionStatusAPI(APIView):
    def get(self, request):
        links = services.get_active_links(request.user)
        status, req = services.connection_status(request.user, links)
        data = {
            "status": status,
            "labs": [{"id": link.pk, "name": link.display_name, "mrn_masked": link.mrn_masked} for link in links],
        }
        if req and not links and status != "NOT_CONNECTED":
            data["request"] = {"patient_name": req.patient_name, "mrn_masked": req.mrn_masked, "submitted_at": req.submitted_at}
        return Response(data)


def _valid_signature(request, raw_body):
    """HMAC-SHA256 over '<timestamp>.<raw body>' with a fresh timestamp (replay protection)."""
    secret = settings.LIS_EVENT_SECRET
    if not secret:
        return False
    timestamp = request.headers.get("X-LIS-Timestamp", "")
    signature = request.headers.get("X-LIS-Signature", "")
    try:
        if abs(time.time() - int(timestamp)) > settings.LIS_WEBHOOK_TOLERANCE_SECONDS:
            return False
    except ValueError:
        return False
    expected = "sha256=" + hmac.new(secret.encode(), timestamp.encode() + b"." + raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)


def _s(value):
    return str(value or "").strip()


class LISEventWebhook(APIView):
    """Signed events from the LIS (guide section 8). Answers 2xx for repeats and 5xx only for transient failures."""

    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = []  # authenticity is the signature; throttling would drop genuine retries

    def post(self, request):
        raw = request.body
        if not settings.LIS_EVENT_SECRET:
            return Response({"error": {"code": "NOT_CONFIGURED", "message": "Events are not enabled."}}, status=503)
        if not _valid_signature(request, raw):
            audit.log(request, "LIS_WEBHOOK_REJECTED", actor="unknown")
            return Response({"error": {"code": "INVALID_SIGNATURE", "message": "Invalid signature."}}, status=401)
        try:
            body = json.loads(raw)
            event = body["event"]
            if not isinstance(body, dict):
                raise TypeError
        except (ValueError, KeyError, TypeError):
            return Response({"error": {"code": "INVALID_INPUT", "message": "Malformed payload."}}, status=400)

        tenant = _s(request.headers.get("X-LIS-Tenant")) or _s(body.get("tenant_slug"))
        event_id = _s(request.headers.get("X-LIS-Event-Id")) or _s(body.get("event_id"))
        if event == "ping":
            return Response({"status": "ok"})
        if event_id and ProcessedEvent.objects.filter(event_id=event_id).exists():
            return Response({"status": "ok", "duplicate": True})

        try:
            handler = {
                "connection_decision": self._decision,
                "connection_revoked": self._revoked,
                "report_released": self._report,
                "appointment_status": self._appointment,
            }.get(event)
            if handler is None:
                return Response({"error": {"code": "INVALID_INPUT", "message": "Unknown event."}}, status=400)
            handler(request, body, tenant)
        except services.DecisionError as exc:
            return Response({"error": {"code": "REJECTED", "message": str(exc)}}, status=exc.http_status)

        if event_id:
            try:
                ProcessedEvent.objects.create(event_id=event_id[:128], tenant_slug=tenant[:64], event_type=event[:40])
            except IntegrityError:
                pass
        return Response({"status": "ok"})

    @staticmethod
    def _decision(request, body, tenant):
        services.apply_decision(
            request, body.get("request_reference"), body.get("decision"), _s(body.get("admin_id")),
            _s(body.get("reason")), _s(body.get("lis_patient_id")), tenant,
        )

    @staticmethod
    def _revoked(request, body, tenant):
        services.handle_connection_revoked(
            tenant, body.get("request_reference"), _s(body.get("lis_patient_id")), _s(body.get("admin_id")), _s(body.get("reason")),
        )

    @staticmethod
    def _report(request, body, tenant):
        for link in PatientLink.objects.filter(
            tenant_slug=tenant, lis_patient_id=_s(body.get("lis_patient_id")), status=PatientLink.Status.ACTIVE
        ).select_related("user"):
            notify(link.user, "REPORT", "New report available", "A new laboratory report has been released.", "/reports/", email=True)

    @staticmethod
    def _appointment(request, body, tenant):
        new_status = _s(body.get("status")).upper()
        if new_status not in {s for s, _ in Appointment.Status.choices}:
            return
        appt = Appointment.objects.filter(tenant_slug=tenant, lis_reference=_s(body.get("lis_reference"))).select_related("user").first()
        if appt and appt.status != new_status:
            appt.status = new_status
            appt.save(update_fields=["status", "updated_at"])
            label = new_status.replace("_", " ").lower()
            notify(appt.user, "APPOINTMENT", f"Appointment {label}", f"Your appointment for {appt.service_name} is {label}.", "/appointments/")
