from django.conf import settings
from django.db import models


class Appointment(models.Model):
    """Appointment booked on the portal. The LIS is authoritative; its changes arrive as appointment_status events."""

    class Status(models.TextChoices):
        REQUESTED = "REQUESTED", "Requested"
        CONFIRMED = "CONFIRMED", "Confirmed"
        CANCELLED = "CANCELLED", "Cancelled"
        COMPLETED = "COMPLETED", "Completed"
        DECLINED = "DECLINED", "Declined"
        CHECKED_IN = "CHECKED_IN", "Checked in"
        IN_PROGRESS = "IN_PROGRESS", "In progress"
        NO_SHOW = "NO_SHOW", "No show"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="appointments")
    tenant_slug = models.CharField(max_length=64, blank=True, default="")
    lab_name = models.CharField(max_length=150, blank=True, default="")
    facility_id = models.CharField(max_length=64)
    facility_name = models.CharField(max_length=150)
    service_id = models.CharField(max_length=64)
    service_name = models.CharField(max_length=150)
    start = models.DateTimeField()
    end = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.REQUESTED)
    lis_reference = models.CharField(max_length=128, blank=True, db_index=True)
    notes = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["start"]

    @property
    def is_open(self):
        return self.status in (self.Status.REQUESTED, self.Status.CONFIRMED, self.Status.CHECKED_IN, self.Status.IN_PROGRESS)
