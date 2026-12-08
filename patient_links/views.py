from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from accounts.forms import OTPForm
from accounts.ratelimit import rate_limited
from audit_logs import services as audit
from lis_integration.client import LISApiError, LISError

from . import services
from .forms import ConnectForm
from .models import LinkRequest

S = LinkRequest.Status

STATE_ROUTES = {
    S.OTP_VERIFICATION_PENDING: "links:otp",
    S.OTP_VERIFIED: "links:pending",
    S.ADMIN_APPROVAL_PENDING: "links:pending",
    S.REVIEW_REQUIRED: "links:review",
}

OTP_MESSAGES = {
    "invalid": "That code is not correct.",
    "dead": "Too many incorrect attempts. Please request a new code.",
    "none": "There is no active code. Please start again.",
    "restart": "That verification expired. Please start again.",
    "unavailable": "The laboratory system is unavailable. Please try again shortly.",
}


def _latest(user, *statuses):
    return LinkRequest.objects.filter(user=user, status__in=statuses).first()


@login_required
@rate_limited("lis_verify", 8, 900, by_user=True)
def connect(request):
    inflight = services.inflight_request(request.user)
    if inflight:
        return redirect(STATE_ROUTES[inflight.status])
    status, _ = services.connection_status(request.user)
    form = ConnectForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        try:
            outcome, req = services.start_verification(request, request.user, d["patient_name"], d["mrn"], d["dob"], d["gmail"])
        except LISApiError as exc:
            form.add_error(None, "Too many attempts. Please try again later." if exc.status == 429 else "We could not verify these details right now. Please try again shortly.")
        except LISError:
            form.add_error(None, "We could not reach the laboratory system. Please try again shortly.")
        else:
            if outcome == "NO_MATCH":
                form.add_error(None, "We couldn't verify these details. Please check them and try again.")
            elif outcome == "ALREADY_CONNECTED":
                messages.info(request, "That laboratory account is already connected.")
                return redirect("links:status")
            elif outcome == "ACCOUNT_LIMIT":
                form.add_error(None, "The patient connection limit for this portal account has been reached. Contact an administrator for help.")
            elif outcome == "NO_EMAIL":
                form.add_error(None, "The laboratory has no email address on file for you. Please contact them.")
            elif outcome == "REVIEW":
                return redirect("links:review")
            elif outcome == "OTP":
                messages.success(request, f"Details verified. The laboratory sent a code to {req.gmail_masked}.")
                return redirect("links:otp")
            else:  # matched but the code could not be sent: let the user retry from the code page
                messages.warning(request, "Details verified, but the code could not be sent yet. Use 'Resend code'.")
                return redirect("links:otp")
    return render(request, "patient_links/connect_lis.html", {"form": form, "link_status": status})


@login_required
@rate_limited("lis_otp", 15, 900, by_user=True)
def verify_otp(request):
    req = _latest(request.user, S.OTP_VERIFICATION_PENDING)
    if not req:
        return redirect("links:connect")
    form = OTPForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        result, left = services.verify_link_otp(request, request.user, form.cleaned_data["code"])
        if result == "ok":
            return redirect("links:pending")
        if result in ("restart", "none"):
            messages.error(request, OTP_MESSAGES[result])
            return redirect("links:connect")
        text = OTP_MESSAGES[result]
        if result == "invalid" and left:
            text += f" {left} attempt{'s' if left != 1 else ''} left."
        form.add_error(None, text)
        req.refresh_from_db()
    return render(request, "patient_links/verify_lis_otp.html", {"form": form, "req": req})


@login_required
@require_POST
@rate_limited("lis_otp_resend", 10, 3600, by_user=True)
def resend_otp(request):
    req = _latest(request.user, S.OTP_VERIFICATION_PENDING)
    if not req:
        return redirect("links:connect")
    result = services.send_link_otp(request, req)
    if result == "sent":
        messages.success(request, f"A new code was sent to {req.gmail_masked}.")
    elif result == "throttled":
        messages.warning(request, "Please wait a moment before requesting another code.")
    elif result == "limit":
        messages.error(request, "Too many codes requested. Please try again in an hour.")
    elif result in ("restart", "no_email"):
        req.delete()
        messages.error(request, "Please start the connection again.")
        return redirect("links:connect")
    else:
        messages.error(request, "The code could not be sent. Please try again shortly.")
    return redirect("links:otp")


@login_required
def pending(request):
    req = _latest(request.user, S.OTP_VERIFIED, S.ADMIN_APPROVAL_PENDING)
    if not req:
        return redirect("links:status")
    if req.status == S.OTP_VERIFIED and request.method == "POST":
        outcome = services.submit_for_approval(request, req)
        if outcome == "restart":
            return redirect("links:connect")
        if outcome == "review":
            return redirect("links:review")
        if outcome == "unavailable":
            messages.error(request, "The laboratory system is unavailable. Please try again shortly.")
        return redirect("links:pending")
    if req.status == S.ADMIN_APPROVAL_PENDING:
        req = services.refresh_request(req)  # picks up the decision even if the LIS event never arrived
        if req.status == S.CONNECTED:
            return redirect("links:success")
        if req.status == S.REJECTED:
            return redirect("links:rejected")
    return render(request, "patient_links/lis_pending_approval.html", {"req": req})


@login_required
def review(request):
    req = _latest(request.user, S.REVIEW_REQUIRED)
    if not req:
        return redirect("links:connect")
    return render(request, "patient_links/verify_patient_details.html", {"req": req})


@login_required
def status(request):
    links = services.request_links(request)
    current, _ = services.connection_status(request.user, links)
    history = LinkRequest.objects.filter(user=request.user)[:10]
    return render(request, "patient_links/lis_connection_status.html", {
        "current": current, "history": history, "links": links, "link": services.get_current_link(request),
    })


@login_required
def success(request):
    link = services.get_current_link(request)
    if not link:
        return redirect("links:connect")
    return render(request, "patient_links/lis_connection_success.html", {"link": link})


@login_required
def rejected(request):
    req = _latest(request.user, S.REJECTED)
    current, _ = services.connection_status(request.user)
    if not req or current != S.REJECTED:
        return redirect("links:connect")
    return render(request, "patient_links/lis_connection_rejected.html", {"req": req})


@login_required
@require_POST
def cancel(request):
    """Abandon a request that has not yet been sent to the LIS administrator."""
    req = _latest(request.user, S.OTP_VERIFICATION_PENDING, S.OTP_VERIFIED, S.REVIEW_REQUIRED)
    if req:
        audit.log(request, "LIS_REQUEST_CANCELLED", target=str(req.reference))
        req.delete()
        messages.info(request, "Request cancelled. You can start again at any time.")
    return redirect("links:connect")


@login_required
@require_POST
def disconnect(request):
    try:
        link_id = int(request.POST.get("link", ""))
    except ValueError:
        link_id = None
    if link_id and services.disconnect(request, request.user, link_id):
        messages.success(request, "The laboratory was disconnected from your portal account.")
    return redirect("links:status")


@login_required
@require_POST
def switch_lab(request):
    """Choose which connected laboratory the clinical pages show."""
    try:
        services.set_current_link(request, int(request.POST.get("link", "")))
    except ValueError:
        pass
    target = request.POST.get("next", "")
    if not url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        target = "/"
    return redirect(target)
