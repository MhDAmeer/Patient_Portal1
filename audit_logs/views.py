from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.contrib import messages
from django.db.models import Count
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from patient_links.forms import GmailAccountLimitForm
from patient_links.models import DEFAULT_LAB_CONNECT_LIMIT, GmailAccountLimit, LinkRequest, PatientLink

from .models import AuditLog


@login_required
def audit_requests(request):
    """Read-only monitoring for portal staff. Approval decisions are made only in the LIS."""
    if not request.user.is_staff:
        raise PermissionDenied
    q = request.GET.get("q", "").strip()
    selected = request.GET.get("status", "")
    qs = LinkRequest.objects.select_related("user")
    if selected:
        qs = qs.filter(status=selected)
    if q:
        qs = qs.filter(user__email__icontains=q)
    counts = dict(LinkRequest.objects.values_list("status").annotate(n=Count("id")))
    page = Paginator(qs, 25).get_page(request.GET.get("page"))
    return render(
        request,
        "audit_logs/audit.html",
        {
            "tab": "requests",
            "page": page,
            "q": q,
            "selected": selected,
            "statuses": LinkRequest.Status.choices,
            "counts": counts,
        },
    )


@login_required
def audit_logs(request):
    if not request.user.is_staff:
        raise PermissionDenied
    q = request.GET.get("q", "").strip()
    qs = AuditLog.objects.all()
    if q:
        qs = qs.filter(actor__icontains=q) | qs.filter(action__icontains=q)
    page = Paginator(qs, 25).get_page(request.GET.get("page"))
    return render(
        request,
        "audit_logs/audit.html",
        {"tab": "logs", "page": page, "q": q, "selected": "", "statuses": [], "counts": {}},
    )


@login_required
@require_http_methods(["GET", "POST"])
def gmail_limits(request):
    if not request.user.is_staff:
        raise PermissionDenied

    existing = None
    if request.method == "POST":
        email = request.POST.get("gmail", "").strip()
        existing = GmailAccountLimit.objects.filter(gmail__iexact=email).first()
        form = GmailAccountLimitForm(request.POST, instance=existing)
        if form.is_valid():
            limit = form.save()
            messages.success(request, f"Account limit saved for {limit.gmail}.")
            return redirect("audit:gmail_limits")
    else:
        form = GmailAccountLimitForm()

    limits = list(GmailAccountLimit.objects.order_by("gmail"))
    in_flight = (
        LinkRequest.Status.OTP_VERIFICATION_PENDING,
        LinkRequest.Status.OTP_VERIFIED,
        LinkRequest.Status.ADMIN_APPROVAL_PENDING,
        LinkRequest.Status.REVIEW_REQUIRED,
    )
    for limit in limits:
        limit.account_count = PatientLink.objects.filter(
            user__email__iexact=limit.gmail,
            status=PatientLink.Status.ACTIVE,
        ).count() + LinkRequest.objects.filter(
            user__email__iexact=limit.gmail,
            status__in=in_flight,
        ).count()

    return render(
        request,
        "audit_logs/gmail_limits.html",
        {"form": form, "limits": limits, "default_limit": DEFAULT_LAB_CONNECT_LIMIT},
    )


def audit_dashboard(request):
    return redirect("audit:requests")
