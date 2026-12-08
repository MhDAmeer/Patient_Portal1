from django.conf import settings
from django.db import models


class Profile(models.Model):
    """Portal-only details and preferences. Never written back to the LIS."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profile")
    phone = models.CharField(max_length=20, blank=True)
    notify_email = models.BooleanField("Email notifications", default=True)
    notify_appointments = models.BooleanField("Appointment updates", default=True)
    notify_reports = models.BooleanField("New report alerts", default=True)
