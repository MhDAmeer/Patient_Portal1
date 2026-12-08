"""DEVELOPMENT ONLY: stands in for the LIS administrator while the real LIS approval system does not exist.

Only runs with the mock LIS client. In production the decision arrives as a signed LIS callback.
"""
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from patient_links import services
from patient_links.models import LinkRequest


class Command(BaseCommand):
    help = "MOCK ONLY. List pending LIS connection requests or record an approve/reject decision."

    def add_arguments(self, parser):
        parser.add_argument("reference", nargs="?", help="Request reference (UUID)")
        parser.add_argument("decision", nargs="?", choices=["approve", "reject"])
        parser.add_argument("--admin-id", default="mock-admin")
        parser.add_argument("--reason", default="")

    def handle(self, *args, **opts):
        if not settings.LIS_MOCK_ENABLED:
            raise CommandError("Refusing to run: LIS_CLIENT is not the mock client.")
        if not opts["reference"]:
            pending = LinkRequest.objects.filter(status=LinkRequest.Status.ADMIN_APPROVAL_PENDING)
            for r in pending:
                self.stdout.write(f"{r.reference}  {r.patient_name}  MRN {r.mrn_masked}  {r.gmail_masked}  ({r.user.email})")
            if not pending:
                self.stdout.write("No requests awaiting approval.")
            return
        if not opts["decision"]:
            raise CommandError("Provide a decision: approve or reject.")
        req = LinkRequest.objects.filter(reference=opts["reference"]).first()
        if not req:
            raise CommandError("Unknown request reference.")
        try:
            services.apply_decision(
                None, req.reference, opts["decision"], opts["admin_id"], opts["reason"], req.lis_patient_id
            )
        except services.DecisionError as exc:
            raise CommandError(str(exc))
        self.stdout.write(self.style.SUCCESS(f"Recorded: {opts['decision']} by {opts['admin_id']}"))
