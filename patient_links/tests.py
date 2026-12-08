from datetime import date
from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.test import TestCase

from accounts.models import User
from lis_integration.client import MATCH

from . import services
from .models import GmailAccountLimit, LinkRequest, PatientLink


class GmailAccountLimitTests(TestCase):
    def test_default_limit_is_five_active_connections_per_gmail(self):
        gmail = "patients.lab@example.com"
        digest = services.gmail_hash(gmail)
        user = User.objects.create_user(
            gmail,
            "Strong-password-123",
            full_name="Patient Account",
            is_active=True,
        )
        for index in range(5):
            request = LinkRequest.objects.create(
                user=user,
                status=LinkRequest.Status.CONNECTED,
                gmail_hash=digest,
                lis_patient_id=f"existing-patient-{index}",
            )
            PatientLink.objects.create(
                user=user,
                request=request,
                tenant_slug="lab",
                lis_patient_id=f"existing-patient-{index}",
                mrn_masked="******123",
                approved_by="lab-admin",
            )

        lis_client = Mock()
        lis_client.verify_patient.return_value = SimpleNamespace(
            outcome=MATCH,
            tenant_slug="lab",
            lab_name="Test Laboratory",
            lis_patient_id="new-patient",
            patient_name="Another Patient",
            dob=date(1990, 1, 1),
            mrn="123456789",
            email=gmail,
        )

        with patch("patient_links.services.get_client", return_value=lis_client):
            outcome, request = services.start_verification(
                None,
                user,
                "Another Patient",
                "123456789",
                date(1990, 1, 1),
                gmail,
            )

        self.assertEqual(outcome, "ACCOUNT_LIMIT")
        self.assertIsNone(request)
        lis_client.send_otp.assert_not_called()

    def test_limit_counts_active_links_for_case_insensitive_gmail(self):
        gmail = "patient@example.com"
        user = User.objects.create_user(gmail, "Strong-password-123", full_name="Patient")
        request = LinkRequest.objects.create(
            user=user,
            status=LinkRequest.Status.CONNECTED,
            gmail_hash=services.gmail_hash(gmail),
            lis_patient_id="existing-patient",
        )
        PatientLink.objects.create(
            user=user,
            request=request,
            tenant_slug="lab",
            lis_patient_id="existing-patient",
            mrn_masked="******123",
            approved_by="lab-admin",
        )
        GmailAccountLimit.objects.create(gmail=gmail.upper(), max_accounts=1)

        lis_client = Mock()
        lis_client.verify_patient.return_value = SimpleNamespace(
            outcome=MATCH,
            tenant_slug="lab",
            lab_name="Test Laboratory",
            lis_patient_id="new-patient",
            patient_name="Another Patient",
            dob=date(1990, 1, 1),
            mrn="123456789",
            email=gmail,
        )

        with patch("patient_links.services.get_client", return_value=lis_client):
            outcome, request = services.start_verification(
                None,
                user,
                "Another Patient",
                "123456789",
                date(1990, 1, 1),
                gmail,
            )

        self.assertEqual(outcome, "ACCOUNT_LIMIT")
        self.assertIsNone(request)
        lis_client.send_otp.assert_not_called()
