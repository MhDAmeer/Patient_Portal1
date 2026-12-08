"""Poll the LIS for decisions on pending connection requests. Use when LIS events cannot reach this server.

Schedule every 1-5 minutes. Safe to run alongside events: decisions are applied once.
"""
from django.core.management.base import BaseCommand

from patient_links import services


class Command(BaseCommand):
    help = "Check pending LIS connection requests for an administrator decision."

    def handle(self, *args, **opts):
        self.stdout.write(f"{services.sync_pending_requests()} request(s) decided")
