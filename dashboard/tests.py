from django.test import TestCase
from django.urls import reverse

from accounts.models import User
from patient_links.models import LinkRequest, PatientLink


class AdminDashboardTests(TestCase):
    def test_staff_dashboard_shows_full_mrn_for_connected_accounts(self):
        admin = User.objects.create_user(
            "admin@example.com",
            "Strong-password-123",
            full_name="Portal Admin",
            is_staff=True,
            is_active=True,
        )
        patient = User.objects.create_user(
            "patient@example.com",
            "Strong-password-123",
            full_name="Test Patient",
            is_active=True,
        )
        link_request = LinkRequest.objects.create(
            user=patient,
            status=LinkRequest.Status.CONNECTED,
            patient_name="Test Patient",
            mrn="123456789",
            mrn_masked="******789",
        )
        PatientLink.objects.create(
            user=patient,
            request=link_request,
            tenant_slug="test-lab",
            lis_patient_id="patient-1",
            mrn_masked=link_request.mrn_masked,
            approved_by="lab-admin",
        )
        self.client.force_login(admin)

        response = self.client.get(reverse("dashboard:index"))

        self.assertContains(response, "Connected accounts")
        self.assertContains(response, "123456789")
        self.assertContains(response, "app.css?v=20261207-1")

        self.client.force_login(patient)
        patient_response = self.client.get(reverse("links:status"))

        self.assertContains(patient_response, "******789")
        self.assertNotContains(patient_response, "123456789")
