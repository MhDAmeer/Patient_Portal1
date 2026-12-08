"""Delete expired or stale rows so tables stay small on a long-running server. Run daily (cron / Task Scheduler)."""
from datetime import timedelta

from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.utils import timezone


class Command(BaseCommand):
    help = "Remove expired sessions, unfinished link requests, old LIS event ids, old notifications and audit rows."

    def add_arguments(self, parser):
        parser.add_argument("--audit-days", type=int, default=730, help="Keep audit entries this many days (default 730).")
        parser.add_argument("--clinical-access-days", type=int, default=180, help="Keep CLINICAL_ACCESS entries this many days.")

    def handle(self, *args, **opts):
        from accounts.models import UserSession
        from audit_logs.models import AuditLog
        from notifications.models import Notification
        from patient_links.models import LinkRequest, ProcessedEvent

        now = timezone.now()
        call_command("clearsessions")
        counts = {}
        counts["tracked sessions"] = UserSession.objects.filter(last_seen__lt=now - timedelta(days=30)).delete()[0]
        stale = LinkRequest.objects.filter(
            status__in=[LinkRequest.Status.OTP_VERIFICATION_PENDING, LinkRequest.Status.OTP_VERIFIED, LinkRequest.Status.REVIEW_REQUIRED],
            updated_at__lt=now - timedelta(days=2),
        )
        counts["abandoned link requests"] = stale.delete()[0]
        counts["LIS event ids"] = ProcessedEvent.objects.filter(received_at__lt=now - timedelta(days=7)).delete()[0]
        counts["read notifications"] = Notification.objects.filter(is_read=True, created_at__lt=now - timedelta(days=180)).delete()[0]
        counts["clinical access logs"] = AuditLog.objects.filter(
            action="CLINICAL_ACCESS", created_at__lt=now - timedelta(days=opts["clinical_access_days"])
        ).delete()[0]
        counts["old audit logs"] = AuditLog.objects.filter(created_at__lt=now - timedelta(days=opts["audit_days"])).delete()[0]
        for name, n in counts.items():
            self.stdout.write(f"{name}: {n} removed")
