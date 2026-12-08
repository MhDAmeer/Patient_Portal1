"""Portal-side LIS client interface (Patient Portal - LIS API v1).

HttpLISClient (http_client.py) talks to the real LIS. MockLISClient (mock_client.py) is for offline development
only. The portal never connects to the LIS database and never exposes LIS credentials to the browser.

Every patient-scoped call takes the lab (`tenant`, the tenant_slug returned by patients/verify) AND the LIS patient
id: ids are only unique inside one lab.
"""
from dataclasses import dataclass
from datetime import date

from django.conf import settings
from django.utils.module_loading import import_string

MATCH, NO_MATCH, AMBIGUOUS = "MATCH", "NO_MATCH", "AMBIGUOUS"


class LISError(Exception):
    """Any failure talking to the LIS."""


class LISUnavailable(LISError):
    """The LIS could not be reached or returned an unusable response (treated as 'temporarily unavailable')."""


class LISApiError(LISError):
    """The LIS answered with an error: {"error": {"code", "message"}}."""

    def __init__(self, status, code="", message="", retry_after=None):
        super().__init__(f"LIS error {status} {code}")
        self.status = status
        self.code = code
        self.message = message
        self.retry_after = retry_after


@dataclass
class VerifyResult:
    outcome: str  # MATCH | NO_MATCH | AMBIGUOUS
    tenant_slug: str = ""
    lab_name: str = ""
    lis_patient_id: str = ""
    patient_name: str = ""
    mrn: str = ""
    dob: date | None = None
    email: str = ""  # email on the matched LIS record; only ever shown masked


class LISClient:
    # --- linking
    def verify_patient(self, *, name, mrn, dob, email, portal_user=None) -> VerifyResult: raise NotImplementedError
    def send_otp(self, tenant, lis_patient_id) -> int: raise NotImplementedError
    def verify_otp(self, tenant, lis_patient_id, code) -> tuple[bool, int | None]: raise NotImplementedError
    def submit_link_request(self, tenant, payload) -> dict: raise NotImplementedError
    def get_link_request(self, tenant, external_ref) -> dict: raise NotImplementedError
    def confirm_link(self, tenant, external_ref, lis_patient_id, admin_id) -> bool: raise NotImplementedError

    # --- clinical data (released data only; the LIS re-checks the approved link on every call)
    def list_orders(self, tenant, lis_patient_id, limit=None): raise NotImplementedError
    def get_order(self, tenant, lis_patient_id, order_id): raise NotImplementedError
    def list_results(self, tenant, lis_patient_id, limit=None, test_code=None): raise NotImplementedError
    def get_result(self, tenant, lis_patient_id, result_id): raise NotImplementedError
    def list_reports(self, tenant, lis_patient_id, limit=None): raise NotImplementedError
    def get_report_pdf(self, tenant, lis_patient_id, report_id): raise NotImplementedError

    # --- appointments (booking needs a connected patient)
    def list_patient_appointments(self, tenant, lis_patient_id, limit=None): raise NotImplementedError
    def list_facilities(self, tenant): raise NotImplementedError
    def list_slots(self, tenant, facility_id, service_id, date_from=None, date_to=None): raise NotImplementedError
    def book_appointment(self, tenant, payload, idempotency_key=None) -> dict: raise NotImplementedError


_client = None


def get_client() -> LISClient:
    global _client
    if _client is None:
        _client = import_string(settings.LIS_CLIENT)()
    return _client
