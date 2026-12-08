import uuid

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q
from django.utils import timezone
from django.utils.crypto import salted_hmac

DEFAULT_LAB_CONNECT_LIMIT = 5


class LinkRequest(models.Model):
    """One attempt to connect a portal account to an LIS patient record in one lab.

    The one-time code is generated, emailed and checked by the LIS; the portal stores no code and no email address.
    """

    class Status(models.TextChoices):
        NOT_CONNECTED = "NOT_CONNECTED", "Not connected"
        DETAILS_VERIFICATION_PENDING = "DETAILS_VERIFICATION_PENDING", "Details verification pending"
        OTP_VERIFICATION_PENDING = "OTP_VERIFICATION_PENDING", "OTP verification pending"
        OTP_VERIFIED = "OTP_VERIFIED", "OTP verified"
        ADMIN_APPROVAL_PENDING = "ADMIN_APPROVAL_PENDING", "Awaiting administrator approval"
        APPROVED = "APPROVED", "Approved"
        REJECTED = "REJECTED", "Rejected"
        CONNECTED = "CONNECTED", "Connected"
        DISCONNECTED = "DISCONNECTED", "Disconnected"
        REVIEW_REQUIRED = "REVIEW_REQUIRED", "Manual review required"

    reference = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="link_requests")
    status = models.CharField(max_length=32, choices=Status.choices, default=Status.OTP_VERIFICATION_PENDING, db_index=True)

    # The lab that owns the matched patient (returned by the LIS). Ids are only unique inside one lab.
    tenant_slug = models.CharField(max_length=64, blank=True, default="")
    lab_name = models.CharField(max_length=150, blank=True, default="")

    # MRN is retained for staff-only request monitoring; patient-facing pages use mrn_masked.
    lis_patient_id = models.CharField(max_length=64, blank=True)
    patient_name = models.CharField(max_length=150, blank=True)
    dob = models.DateField(null=True, blank=True)
    mrn = models.CharField(max_length=40, blank=True)
    mrn_masked = models.CharField(max_length=32, blank=True)
    gmail_masked = models.CharField(max_length=255, blank=True)
    gmail_hash = models.CharField(max_length=64, blank=True, db_index=True)

    otp_expires_at = models.DateTimeField(null=True, blank=True)  # when the LIS code stops working
    otp_last_sent_at = models.DateTimeField(null=True, blank=True)  # local resend cool-down only
    otp_verified_at = models.DateTimeField(null=True, blank=True)
    external_ref = models.CharField(max_length=128, blank=True)  # the LIS approval request id
    submitted_at = models.DateTimeField(null=True, blank=True)
    decided_at = models.DateTimeField(null=True, blank=True)
    decided_by = models.CharField(max_length=150, blank=True)  # LIS administrator identity
    decision_reason = models.TextField(blank=True)
    review_note = models.CharField(max_length=200, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return f"{self.reference} [{self.status}]"

    @property
    def otp_seconds_left(self):
        if not self.otp_expires_at:
            return 0
        return max(0, int((self.otp_expires_at - timezone.now()).total_seconds()))


class PatientLink(models.Model):
    """Verified, administrator-approved reference to an LIS patient. Gate for all clinical data access.

    A portal user may hold one active link per lab (several labs = several links).
    """

    class Status(models.TextChoices):
        ACTIVE = "ACTIVE", "Active"
        REVOKED = "REVOKED", "Revoked"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="lis_links")
    request = models.OneToOneField(LinkRequest, on_delete=models.PROTECT, related_name="link")
    tenant_slug = models.CharField(max_length=64, default="")
    lab_name = models.CharField(max_length=150, blank=True, default="")
    lis_patient_id = models.CharField(max_length=64)
    mrn_masked = models.CharField(max_length=32)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ACTIVE)
    approved_by = models.CharField(max_length=150)
    linked_at = models.DateTimeField(auto_now_add=True)
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["tenant_slug", "lis_patient_id"],
                condition=Q(status="ACTIVE"),
                name="uniq_active_link_per_lab_patient",
            ),
        ]

    @property
    def display_name(self):
        return self.lab_name or self.tenant_slug or "Laboratory"


class GmailAccountLimit(models.Model):
    """Maximum number of active or in-progress patient links for one portal login email."""

    gmail = models.EmailField(unique=True)
    max_accounts = models.PositiveIntegerField(
        default=DEFAULT_LAB_CONNECT_LIMIT,
        validators=[MinValueValidator(1)],
    )

    @property
    def gmail_hash(self):
        return salted_hmac(
            "patient_links.gmail",
            self.gmail.strip().casefold(),
            secret=settings.SECRET_KEY,
            algorithm="sha256",
        ).hexdigest()

    def __str__(self):
        return f"{self.gmail}: {self.max_accounts} account(s)"


class ProcessedEvent(models.Model):
    """Ids of LIS events already handled, so a retried delivery is acknowledged but not processed twice."""

    event_id = models.CharField(max_length=128, unique=True)
    tenant_slug = models.CharField(max_length=64, blank=True)
    event_type = models.CharField(max_length=40)
    received_at = models.DateTimeField(auto_now_add=True, db_index=True)
