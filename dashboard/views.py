from django.contrib.auth.decorators import login_required
from django.db.models import Count
from django.shortcuts import redirect, render
from django.utils import timezone

from appointments.models import Appointment
from audit_logs import services as audit
from audit_logs.models import AuditLog
from lis_integration.client import get_client
from lis_integration.services import lis_call, newest
from patient_links.models import LinkRequest, PatientLink
from patient_links.services import connection_status, get_current_link, request_links
from accounts.models import User


def home(request):
    if request.user.is_authenticated:
        return redirect("dashboard:index")
    return render(request, "home.html")


@login_required
def index(request):
    user = request.user
    if user.is_staff:
        counts = dict(LinkRequest.objects.values_list("status").annotate(total=Count("id")))
        return render(
            request,
            "dashboard/admin_dashboard.html",
            {
                "patient_count": User.objects.filter(is_staff=False).count(),
                "request_count": LinkRequest.objects.count(),
                "pending_count": counts.get("ADMIN_APPROVAL_PENDING", 0),
                "connected_count": PatientLink.objects.filter(status=PatientLink.Status.ACTIVE).count(),
                "connected_links": PatientLink.objects.filter(status=PatientLink.Status.ACTIVE)
                .select_related("user", "request")
                .order_by("-linked_at")[:10],
                "recent_requests": LinkRequest.objects.select_related("user")[:5],
                "recent_logs": AuditLog.objects.all()[:5],
            },
        )
    status, _ = connection_status(user, request_links(request))
    ctx = {
        "first_name": user.get_short_name(),
        "upcoming": Appointment.objects.filter(user=user, start__gte=timezone.now())
        .exclude(status__in=["CANCELLED", "DECLINED"])
        .order_by("start")[:3],
        "activity": AuditLog.objects.filter(user=user, action__in=audit.USER_VISIBLE_ACTIONS.keys())[:6],
        "activity_labels": audit.USER_VISIBLE_ACTIONS,
        "status": status,
    }
    link = get_current_link(request)
    if link:  # clinical data is fetched only for the approved, linked patient
        request.lis_link = link
        client, tenant, pid = get_client(), link.tenant_slug, link.lis_patient_id
        ctx["orders"] = newest(lis_call(request, client.list_orders, tenant, pid, default=[]), "ordered_at")
        ctx["results"] = newest(lis_call(request, client.list_results, tenant, pid, default=[]), "released_at")
        ctx["reports"] = newest(lis_call(request, client.list_reports, tenant, pid, default=[]), "issued_at")
        ctx["link"] = link
        ctx["links"] = request_links(request)
        audit.log(request, "CLINICAL_ACCESS", target="dashboard")
    return render(request, "dashboard/dashboard.html", ctx)
