import uuid

from django.contrib import messages
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from accounts.ratelimit import rate_limited
from audit_logs import services as audit
from lis_integration.client import LISApiError, LISError, get_client
from lis_integration.services import describe_error, lis_call
from notifications.services import notify
from patient_links.decorators import lis_connected

from .models import Appointment


@lis_connected
def appointment_list(request):
    now = timezone.now()
    mine = Appointment.objects.filter(user=request.user)
    open_states = [s for s in Appointment.Status.values if s in ("REQUESTED", "CONFIRMED", "CHECKED_IN", "IN_PROGRESS")]
    upcoming = mine.filter(start__gte=now, status__in=open_states).order_by("start")
    past = mine.exclude(pk__in=upcoming.values("pk")).order_by("-start")[:20]
    return render(request, "appointments/appointments.html", {"upcoming": upcoming, "past": past})


@lis_connected
@rate_limited("appt_book", 15, 3600, by_user=True)
def book(request):
    """Book an appointment at a facility of the connected lab. Booked slots are CONFIRMED immediately by the LIS."""
    link, client = request.lis_link, get_client()
    facilities = lis_call(request, client.list_facilities, link.tenant_slug, default=[])
    fid = request.POST.get("facility") or request.GET.get("facility", "")
    sid = request.POST.get("service") or request.GET.get("service", "")
    facility = next((f for f in facilities if str(f.get("facility_id")) == fid), None)
    services = facility.get("services", []) if facility else []
    service = next((s for s in services if str(s.get("service_id")) == sid), None)
    slots = lis_call(request, client.list_slots, link.tenant_slug, fid, sid, default=[]) if facility and service else []

    if request.method == "POST" and facility and service:
        slot = next((s for s in slots if s.get("start") == request.POST.get("slot")), None)
        start = parse_datetime(slot["start"]) if slot else None
        if not slot or not start:
            messages.error(request, "Please choose one of the available time slots.")
        else:
            payload = {
                "portal_user_id": request.user.pk, "lis_patient_id": link.lis_patient_id,
                "facility_id": fid, "service_id": sid, "start": slot["start"],
            }
            if slot.get("slot_id"):
                payload["slot_id"] = slot["slot_id"]
            key = request.POST.get("key", "")
            try:
                key = str(uuid.UUID(key))
            except ValueError:
                key = str(uuid.uuid4())
            try:
                data = client.book_appointment(link.tenant_slug, payload, idempotency_key=key)
            except LISError as exc:
                messages.error(request, describe_error(request, exc, link))
                if isinstance(exc, LISApiError) and exc.code == "PATIENT_NOT_LINKED":
                    return redirect("links:status")
            else:
                reference = str(data.get("lis_reference") or "")
                appt, created = Appointment.objects.update_or_create(
                    tenant_slug=link.tenant_slug, lis_reference=reference,
                    defaults={
                        "user": request.user, "lab_name": link.lab_name, "facility_id": fid,
                        "facility_name": facility.get("name", ""), "service_id": sid, "service_name": service.get("name", ""),
                        "start": parse_datetime(data.get("start") or slot["start"]) or start,
                        "end": parse_datetime(data.get("end") or slot.get("end") or ""),
                        "status": data.get("status") if data.get("status") in Appointment.Status.values else "CONFIRMED",
                    },
                ) if reference else (Appointment.objects.create(
                    user=request.user, tenant_slug=link.tenant_slug, lab_name=link.lab_name, facility_id=fid,
                    facility_name=facility.get("name", ""), service_id=sid, service_name=service.get("name", ""),
                    start=start, status="CONFIRMED"), True)
                if created:
                    audit.log(request, "APPOINTMENT_BOOKED", target=str(appt.pk))
                    notify(request.user, "APPOINTMENT", "Appointment confirmed",
                           f"{appt.service_name} at {appt.facility_name} is confirmed.", "/appointments/")
                messages.success(request, "Your appointment is confirmed. To change it, please contact the laboratory.")
                return redirect("appointments:list")

    return render(request, "appointments/book_appointment.html", {
        "facilities": facilities, "facility": facility, "services": services, "service": service,
        "slots": slots, "fid": fid, "sid": sid, "key": uuid.uuid4(), "link": link,
    })
