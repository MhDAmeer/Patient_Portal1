from django.test import TestCase
from django.urls import reverse

from accounts.models import User
from patient_links.models import GmailAccountLimit, LinkRequest, PatientLink


class StaffMonitoringTests(TestCase):
    def setUp(self):
        self.staff = User.objects.create_user(
            "staff@example.com",
            "Strong-password-123",
            full_name="Portal Admin",
            is_staff=True,
            is_active=True,
        )
        self.client.force_login(self.staff)

    def test_staff_can_set_a_gmail_account_limit(self):
        page = self.client.get(reverse("audit:gmail_limits"))
        self.assertContains(page, "Lab Connect Limit")
        self.assertContains(page, "default")

        response = self.client.post(
            reverse("audit:gmail_limits"),
            {"gmail": "Lab.Account@example.com", "max_accounts": "3"},
        )

        self.assertRedirects(response, reverse("audit:gmail_limits"))
        limit = GmailAccountLimit.objects.get()
        self.assertEqual(limit.gmail, "lab.account@example.com")
        self.assertEqual(limit.max_accounts, 3)

        self.client.post(
            reverse("audit:gmail_limits"),
            {"gmail": "lab.account@example.com", "max_accounts": "7"},
        )
        limit.refresh_from_db()
        self.assertEqual(limit.max_accounts, 7)

    def test_staff_request_monitoring_shows_full_mrn(self):
        patient = User.objects.create_user(
            "patient@example.com",
            "Strong-password-123",
            full_name="Portal Patient",
        )
        LinkRequest.objects.create(user=patient, mrn="123456789012")

        response = self.client.get(reverse("audit:requests"))

        self.assertContains(response, "123456789012")

    def test_patient_usage_counts_active_links_for_portal_email(self):
        patient = User.objects.create_user(
            "shared.portal@example.com",
            "Strong-password-123",
            full_name="Shared Portal",
        )
        for index in range(2):
            link_request = LinkRequest.objects.create(
                user=patient,
                status=LinkRequest.Status.CONNECTED,
                lis_patient_id=f"patient-{index}",
                gmail_hash=f"lis-email-hash-{index}",
            )
            PatientLink.objects.create(
                user=patient,
                request=link_request,
                tenant_slug="test-lab",
                lis_patient_id=f"patient-{index}",
                mrn_masked="******123",
                approved_by="lab-admin",
            )
        GmailAccountLimit.objects.create(gmail=patient.email, max_accounts=4)

        response = self.client.get(reverse("audit:gmail_limits"))

        self.assertEqual(response.context["limits"][0].account_count, 2)
