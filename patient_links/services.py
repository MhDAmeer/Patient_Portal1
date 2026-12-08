"""LIS linking workflow (Patient Portal - LIS API v1).

Stage 1: all four details must match one active patient in one lab (LIS verify).
Stage 2: the LIS emails a one-time code to the email on its patient record; the patient types it here and the
         portal passes it to the LIS to check. The portal never generates or sees the code.
Stage 3: the lab's administrator approves in the LIS. The portal learns the decision from a signed event or by
         polling, asks the LIS to confirm it, and only then creates the PatientLink.
"""
import logging
import uuid
from datetime import timedelta

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils.crypto import salted_hmac
from django.utils import timezone

from accounts.services import mask_email
from audit_logs import services as audit
from lis_integration.client import MATCH, NO_MATCH, LISApiError, LISError, get_client
from lis_integration.services import pseudonym
from notifications.services import notify

from .models import DEFAULT_LAB_CONNECT_LIMIT, GmailAccountLimit, LinkRequest, PatientLink

logger = logging.getLogger(__name__)
S = LinkRequest.Status

IN_FLIGHT = (S.OTP_VERIFICATION_PENDING, S.OTP_VERIFIED, S.ADMIN_APPROVAL_PENDING, S.REVIEW_REQUIRED)


class DecisionError(Exception):
    def __init__(self, message, http_status=400):
        super().__init__(message)
        self.http_status = http_status


def mask_mrn(mrn):
    mrn = str(mrn)
    return "*" * max(len(mrn) - 3, 3) + mrn[-3:]


def _norm(value):
    return " ".join(str(value or "").split()).casefold()


def gmail_hash(email):
    return salted_hmac(
        "patient_links.gmail",
        str(email or "").strip().casefold(),
        secret=settings.SECRET_KEY,
        algorithm="sha256",
    ).hexdigest()


# ---------------------------------------------------------------- links and status
def get_active_links(user):
    return list(
        PatientLink.objects.filter(user=user, status=PatientLink.Status.ACTIVE)
        .select_related("request")
        .order_by("linked_at", "id")
    )


def request_links(request):
    """Active links of the signed-in user, loaded once per request."""
    cached = getattr(request, "_active_links", None)
    if cached is None:
        cached = get_active_links(request.user)
        request._active_links = cached
    return cached


def get_current_link(request):
    """The lab the user is currently looking at (their choice, else the first connected lab)."""
    links = request_links(request)
    if not links:
        return None
    chosen = request.session.get("lis_link_id")
    return next((link for link in links if link.pk == chosen), links[0])


def set_current_link(request, link_id):
    link = next((item for item in request_links(request) if item.pk == link_id), None)
    if link:
        request.session["lis_link_id"] = link.pk
    return link is not None


def connection_status(user, links=None):
    """Return (status, latest_request). CONNECTED only when an active, approved link exists."""
    if links is None:
        links = get_active_links(user)
    if links:
        return S.CONNECTED, LinkRequest.objects.filter(user=user, status=S.CONNECTED).first()
    req = LinkRequest.objects.filter(user=user).first()
    if req is None or req.status == S.CONNECTED:  # a stale CONNECTED without an active link is never trusted
        return S.NOT_CONNECTED, req
    return req.status, req


def inflight_request(user):
    return LinkRequest.objects.filter(user=user, status__in=IN_FLIGHT).first()


# ---------------------------------------------------------------- Stage 1
def start_verification(request, user, name, mrn, dob, email):
    """Returns (outcome, LinkRequest|None). Raises LISError if the LIS is unreachable or rate-limits us.

    Outcomes include NO_MATCH, REVIEW, ALREADY_CONNECTED, ACCOUNT_LIMIT, NO_EMAIL, OTP and OTP_FAILED.
    """
    result = get_client().verify_patient(name=name, mrn=mrn, dob=dob, email=email, portal_user=pseudonym(user))
    if result.outcome == NO_MATCH:
        audit.log(request, "LIS_DETAILS_MISMATCH", user=user)
        return "NO_MATCH", None

    if result.outcome == MATCH and (
        (result.dob and result.dob != dob) or (result.email and _norm(result.email) != _norm(email))
    ):
        # Defence against an LIS-side bug: a MATCH must echo exactly what we sent.
        audit.log(request, "LIS_VERIFY_INCONSISTENT", user=user)
        return "NO_MATCH", None

    review_note = ""
    if result.outcome != MATCH:
        review_note = "Ambiguous match"
    else:
        holder = PatientLink.objects.filter(
            tenant_slug=result.tenant_slug, lis_patient_id=result.lis_patient_id, status=PatientLink.Status.ACTIVE
        ).first()
        if holder and holder.user_id == user.pk:
            return "ALREADY_CONNECTED", None
        if holder:
            review_note = "Record already linked to another account"
    if review_note:
        # Never auto-select an uncertain record: nothing about the candidate is stored.
        req = LinkRequest.objects.create(user=user, status=S.REVIEW_REQUIRED, review_note=review_note)
        audit.log(request, "LIS_REVIEW_REQUIRED", user=user, target=str(req.reference), reason=review_note)
        return "REVIEW", req

    matched_email = result.email or email
    email_hash = gmail_hash(matched_email)
    account_email = user.email.strip().casefold()
    with transaction.atomic():
        limit = GmailAccountLimit.objects.select_for_update().filter(gmail__iexact=account_email).first()
        account_limit = limit.max_accounts if limit else DEFAULT_LAB_CONNECT_LIMIT
        active_count = PatientLink.objects.filter(
            user__email__iexact=account_email,
            status=PatientLink.Status.ACTIVE,
        ).count()
        pending_count = LinkRequest.objects.filter(
            user__email__iexact=account_email,
            status__in=IN_FLIGHT,
        ).count()
        if active_count + pending_count >= account_limit:
            return "ACCOUNT_LIMIT", None
        req = LinkRequest.objects.create(
            user=user,
            status=S.OTP_VERIFICATION_PENDING,
            tenant_slug=result.tenant_slug,
            lab_name=result.lab_name,
            lis_patient_id=result.lis_patient_id,
            patient_name=result.patient_name,
            dob=result.dob or dob,
            mrn=str(result.mrn or mrn),
            mrn_masked=mask_mrn(result.mrn or mrn),
            gmail_masked=mask_email(matched_email),
            gmail_hash=email_hash,
        )
    audit.log(request, "LIS_DETAILS_MATCHED", user=user, target=str(req.reference), lab=result.tenant_slug)
    sent = send_link_otp(request, req)
    if sent == "no_email":
        req.delete()
        return "NO_EMAIL", None
    if sent == "restart":
        req.delete()
        return "NO_MATCH", None
    return ("OTP" if sent in ("sent", "throttled") else "OTP_FAILED"), req


# ---------------------------------------------------------------- Stage 2
def send_link_otp(request, req):
    """Ask the LIS to email a code. Returns sent, throttled, limit, failed, no_email or restart."""
    now = timezone.now()
    if req.otp_last_sent_at and (now - req.otp_last_sent_at).total_seconds() < settings.OTP_RESEND_COOLDOWN:
        return "throttled"
    try:
        expires_in = get_client().send_otp(req.tenant_slug, req.lis_patient_id)
    except LISApiError as exc:
        audit.log(request, "LIS_OTP_SEND_FAILED", user=req.user, target=str(req.reference), code=exc.code)
        return {"VERIFY_FIRST": "restart", "NO_EMAIL_ON_RECORD": "no_email", "TOO_MANY_CODES": "limit"}.get(exc.code, "failed")
    except LISError:
        audit.log(request, "LIS_OTP_SEND_FAILED", user=req.user, target=str(req.reference))
        return "failed"
    req.otp_expires_at = now + timedelta(seconds=expires_in)
    req.otp_last_sent_at = now
    req.save()
    audit.log(request, "LIS_OTP_SENT", user=req.user, target=str(req.reference))
    return "sent"


def verify_link_otp(request, user, code):
    """Returns (result, attempts_left): ok, invalid, dead, none, restart or unavailable.

    A correct code only moves the request to administrator approval. It never links the record.
    """
    req = LinkRequest.objects.filter(user=user, status=S.OTP_VERIFICATION_PENDING).first()
    if not req:
        return "none", None
    try:
        valid, attempts_left = get_client().verify_otp(req.tenant_slug, req.lis_patient_id, code)
    except LISApiError as exc:
        if exc.code == "VERIFY_FIRST":
            req.delete()
            return "restart", None
        if exc.status == 429:
            return "dead", 0
        return "unavailable", None
    except LISError:
        return "unavailable", None

    if not valid:
        audit.log(request, "LIS_OTP_FAILED", user=user, target=str(req.reference))
        return ("dead" if attempts_left == 0 else "invalid"), attempts_left

    with transaction.atomic():
        locked = LinkRequest.objects.select_for_update().get(pk=req.pk)
        if locked.status != S.OTP_VERIFICATION_PENDING:
            return "none", None
        locked.status = S.OTP_VERIFIED
        locked.otp_verified_at = timezone.now()
        locked.otp_expires_at = None
        locked.save()
    audit.log(request, "LIS_OTP_VERIFIED", user=user, target=str(req.reference))
    submit_for_approval(request, locked)
    return "ok", None


# ---------------------------------------------------------------- Stage 3
def submit_for_approval(request, req):
    """Send the request to the lab administrator's queue. Returns ok, unavailable, restart or review."""
    payload = {
        "request_reference": str(req.reference),
        "lis_patient_id": req.lis_patient_id,
        "patient_name": req.patient_name,
        "verification": {"details_verified": True, "otp_verified": True},
    }
    try:
        data = get_client().submit_link_request(req.tenant_slug, payload)
    except LISApiError as exc:
        if exc.code == "PATIENT_ALREADY_LINKED":
            LinkRequest.objects.filter(pk=req.pk).update(
                status=S.REVIEW_REQUIRED, review_note="Record already connected at the laboratory"
            )
            return "review"
        if exc.code in ("VERIFY_FIRST", "OTP_NOT_VERIFIED", "DETAILS_NOT_VERIFIED"):
            audit.log(request, "LIS_REQUEST_EXPIRED", user=req.user, target=str(req.reference))
            req.delete()
            return "restart"
        logger.warning("Approval request refused: %s", exc.code)
        return "unavailable"
    except LISError:
        logger.warning("Could not submit approval request")
        return "unavailable"
    external_ref = str(data.get("external_ref") or "")
    if not external_ref:
        return "unavailable"
    updated = LinkRequest.objects.filter(pk=req.pk, status=S.OTP_VERIFIED).update(
        status=S.ADMIN_APPROVAL_PENDING, external_ref=external_ref, submitted_at=timezone.now()
    )
    if updated:
        audit.log(request, "LIS_APPROVAL_SUBMITTED", user=req.user, target=str(req.reference))
        notify(req.user, "LIS", "LIS connection request submitted", "Your request is awaiting laboratory administrator approval.", "/lis/status/")
    return "ok"


def _parse_reference(value):
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        raise DecisionError("Malformed request reference.", 400)


def apply_decision(request, reference, decision, admin_id, reason="", lis_patient_id="", tenant_slug=""):
    """Apply the LIS administrator's decision. Idempotent. Raises DecisionError for invalid input or state."""
    reference = _parse_reference(reference)
    if decision not in ("approve", "reject"):
        raise DecisionError("Decision must be 'approve' or 'reject'.")
    if not admin_id:
        raise DecisionError("Administrator identity is required.")
    req = LinkRequest.objects.filter(reference=reference).first()
    if req is None:
        raise DecisionError("Unknown request.", 404)
    if tenant_slug and req.tenant_slug and tenant_slug != req.tenant_slug:
        raise DecisionError("Lab does not match this request.", 409)

    decided = _already_decided(req, decision)
    if decided:
        return decided
    if req.status != S.ADMIN_APPROVAL_PENDING:
        raise DecisionError("Request is not awaiting administrator approval.", 409)

    if decision == "reject":
        if not reason:
            raise DecisionError("A rejection reason is required.")
        return _finish(request, req, "reject", admin_id, reason)

    # approve: must name the exact patient that was verified, and the LIS must confirm it.
    if not lis_patient_id or lis_patient_id != req.lis_patient_id:
        raise DecisionError("Approved patient does not match the verified record.", 409)
    if PatientLink.objects.filter(
        tenant_slug=req.tenant_slug, lis_patient_id=req.lis_patient_id, status=PatientLink.Status.ACTIVE
    ).exists():
        raise DecisionError("An active link already exists.", 409)
    try:  # network call: made before any database lock is taken
        confirmed = get_client().confirm_link(req.tenant_slug, req.external_ref, req.lis_patient_id, admin_id)
    except LISError as exc:
        raise DecisionError("LIS confirmation unavailable.", 502) from exc
    if not confirmed:
        raise DecisionError("LIS did not confirm the approval.", 409)
    return _finish(request, req, "approve", admin_id, reason)


def _already_decided(req, decision):
    """Return the request if it already holds this same decision; raise if it holds the opposite one."""
    if req.status in (S.CONNECTED, S.REJECTED, S.DISCONNECTED):
        if (decision == "approve") == (req.status in (S.CONNECTED, S.DISCONNECTED)):
            return req
        raise DecisionError("Request was already decided differently.", 409)
    return None


def _finish(request, req, decision, admin_id, reason):
    now = timezone.now()
    with transaction.atomic():
        req = LinkRequest.objects.select_for_update().get(pk=req.pk)
        decided = _already_decided(req, decision)
        if decided:
            return decided
        if req.status != S.ADMIN_APPROVAL_PENDING:
            raise DecisionError("Request is not awaiting administrator approval.", 409)
        req.decided_at, req.decided_by, req.decision_reason = now, admin_id, reason
        if decision == "reject":
            req.status = S.REJECTED
            req.save()
        else:
            try:
                with transaction.atomic():
                    PatientLink.objects.create(
                        user=req.user, request=req, tenant_slug=req.tenant_slug, lab_name=req.lab_name,
                        lis_patient_id=req.lis_patient_id, mrn_masked=req.mrn_masked, approved_by=admin_id,
                    )
            except IntegrityError as exc:
                raise DecisionError("An active link already exists.", 409) from exc
            req.status = S.CONNECTED
            req.save()
    actor = f"LIS:{admin_id}"
    if decision == "reject":
        audit.log(None, "LIS_REJECTED", user=req.user, actor=actor, target=str(req.reference), reason=reason)
        notify(
            req.user, "LIS", "LIS connection not approved",
            "Your LIS connection request was not approved. Please contact the laboratory for help.",
            "/lis/rejected/", email=True,
        )
    else:
        audit.log(None, "LIS_APPROVED", user=req.user, actor=actor, target=str(req.reference))
        audit.log(None, "LIS_LINK_CREATED", user=req.user, actor=actor, target=str(req.reference))
        notify(
            req.user, "LIS", "LIS account connected",
            f"Your {req.lab_name or 'laboratory'} account is connected. You can now view your authorized laboratory information.",
            "/lis/connected/", email=True,
        )
    return req


def refresh_request(req):
    """Poll the LIS for the administrator's decision on a pending request. Returns the (possibly updated) request."""
    if req.status != S.ADMIN_APPROVAL_PENDING or not req.external_ref:
        return req
    try:
        data = get_client().get_link_request(req.tenant_slug, req.external_ref)
        state = data.get("status")
        admin_id = str(data.get("decided_by") or "unknown")
        if state == "APPROVED":
            apply_decision(None, req.reference, "approve", admin_id, "", req.lis_patient_id, req.tenant_slug)
        elif state == "REJECTED":
            apply_decision(None, req.reference, "reject", admin_id, str(data.get("reason") or "No reason given"), "", req.tenant_slug)
    except (LISError, DecisionError) as exc:
        logger.info("Request refresh skipped: %s", exc)
    req.refresh_from_db()
    return req


def sync_pending_requests():
    """Poll every pending request (used by the lis_sync command when events are not available)."""
    changed = 0
    for req in LinkRequest.objects.filter(status=S.ADMIN_APPROVAL_PENDING).exclude(external_ref="")[:500]:
        if refresh_request(req).status != S.ADMIN_APPROVAL_PENDING:
            changed += 1
    return changed


# ---------------------------------------------------------------- ending a connection
def revoke_link(link, *, by="", reason="", request=None):
    """End a connection. Returns False if it was not active. `by` is 'patient' or an LIS identity."""
    with transaction.atomic():
        link = PatientLink.objects.select_for_update().select_related("request", "user").filter(pk=link.pk).first()
        if not link or link.status != PatientLink.Status.ACTIVE:
            return False
        link.status, link.revoked_at = PatientLink.Status.REVOKED, timezone.now()
        link.save()
        LinkRequest.objects.filter(pk=link.request_id).update(status=S.DISCONNECTED, updated_at=timezone.now())
    if request is not None:
        request._active_links = None
    if by == "patient":
        audit.log(request, "LIS_DISCONNECTED", user=link.user, target=str(link.request.reference))
        notify(link.user, "LIS", "LIS account disconnected", f"{link.display_name} was disconnected from your portal account.")
    else:
        audit.log(None, "LIS_REVOKED", user=link.user, actor=by or "LIS", target=str(link.request.reference), reason=reason)
        notify(
            link.user, "LIS", "LIS connection ended",
            f"The laboratory ended your connection to {link.display_name}. Clinical information is no longer shown.",
            "/lis/status/", email=True,
        )
    return True


def disconnect(request, user, link_id):
    link = PatientLink.objects.filter(pk=link_id, user=user, status=PatientLink.Status.ACTIVE).first()
    return bool(link) and revoke_link(link, by="patient", request=request)


def handle_connection_revoked(tenant_slug, reference, lis_patient_id, admin_id, reason):
    """LIS event: an administrator ended a connection. Returns True if a portal link was revoked."""
    link = None
    if reference:
        req = LinkRequest.objects.filter(reference=_parse_reference(reference)).first()
        link = PatientLink.objects.filter(request=req, status=PatientLink.Status.ACTIVE).first() if req else None
    if link is None and tenant_slug and lis_patient_id:
        link = PatientLink.objects.filter(
            tenant_slug=tenant_slug, lis_patient_id=lis_patient_id, status=PatientLink.Status.ACTIVE
        ).first()
    if link is None or (tenant_slug and link.tenant_slug and tenant_slug != link.tenant_slug):
        return False
    return revoke_link(link, by=f"LIS:{admin_id}" if admin_id else "LIS", reason=reason)
