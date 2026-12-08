"""MOCK LIS CLIENT - DEVELOPMENT ONLY. NOT A PRODUCTION INTEGRATION.

Used only when LIS_BASE_URL is not set. Reads optional JSON from LIS_MOCK_DATA_FILE (see README). With no file every
lookup is empty and no patient can be matched. The mock "LIS" sends its one-time code by writing it to the server log.
"""
import json
import logging
import secrets
import uuid

from django.conf import settings

from .client import AMBIGUOUS, MATCH, NO_MATCH, LISApiError, LISClient, LISUnavailable, VerifyResult

logger = logging.getLogger(__name__)
_codes = {}  # (tenant, patient id) -> code


def _norm(value):
    return " ".join(str(value or "").split()).casefold()


class MockLISClient(LISClient):
    def _data(self):
        path = settings.LIS_MOCK_DATA_FILE
        if not path:
            return {}
        try:
            with open(path, encoding="utf-8") as handle:
                return json.load(handle)
        except (OSError, ValueError) as exc:
            raise LISUnavailable(f"Mock LIS data file unreadable: {exc}") from exc

    def _patient(self, lis_patient_id):
        return next((p for p in self._data().get("patients", []) if p.get("lis_patient_id") == lis_patient_id), {})

    # --- linking
    def verify_patient(self, *, name, mrn, dob, email, portal_user=None):
        hits = [
            p
            for p in self._data().get("patients", [])
            if _norm(p.get("name")) == _norm(name)
            and _norm(p.get("mrn")) == _norm(mrn)
            and str(p.get("dob")) == dob.isoformat()
            and _norm(p.get("email")) == _norm(email)
        ]
        if not hits:
            return VerifyResult(NO_MATCH)
        if len(hits) > 1:
            return VerifyResult(AMBIGUOUS)
        p = hits[0]
        return VerifyResult(
            MATCH, p.get("tenant_slug", "mock-lab"), p.get("lab_name", "Mock Lab"),
            p["lis_patient_id"], p["name"], p["mrn"], dob, p["email"],
        )

    def send_otp(self, tenant, lis_patient_id):
        code = f"{secrets.randbelow(10**6):06d}"
        _codes[(tenant, lis_patient_id)] = code
        logger.warning("MOCK LIS one-time code for patient %s: %s", lis_patient_id, code)
        return 300

    def verify_otp(self, tenant, lis_patient_id, code):
        expected = _codes.get((tenant, lis_patient_id))
        if expected and secrets.compare_digest(expected, str(code)):
            _codes.pop((tenant, lis_patient_id), None)
            return True, None
        return False, 3

    def submit_link_request(self, tenant, payload):
        return {"external_ref": f"mock-{uuid.uuid4()}", "status": "PENDING"}

    def get_link_request(self, tenant, external_ref):
        return {"external_ref": external_ref, "status": "PENDING"}

    def confirm_link(self, tenant, external_ref, lis_patient_id, admin_id):
        return bool(external_ref and lis_patient_id and admin_id)

    # --- clinical data
    def list_orders(self, tenant, lis_patient_id, limit=None):
        return list(self._patient(lis_patient_id).get("orders", []))[:limit]

    def get_order(self, tenant, lis_patient_id, order_id):
        return next((o for o in self.list_orders(tenant, lis_patient_id) if o.get("order_id") == order_id), None)

    def list_results(self, tenant, lis_patient_id, limit=None, test_code=None):
        rows = list(self._patient(lis_patient_id).get("results", []))
        if test_code:
            rows = [r for r in rows if r.get("test_code") == test_code]
        return rows[:limit]

    def get_result(self, tenant, lis_patient_id, result_id):
        return next((r for r in self.list_results(tenant, lis_patient_id) if r.get("result_id") == result_id), None)

    def list_reports(self, tenant, lis_patient_id, limit=None):
        return [{k: v for k, v in r.items() if k != "pdf_path"} for r in self._patient(lis_patient_id).get("reports", [])][:limit]

    def get_report_pdf(self, tenant, lis_patient_id, report_id):
        report = next((r for r in self._patient(lis_patient_id).get("reports", []) if r.get("report_id") == report_id), None)
        if not report or not report.get("pdf_path"):
            return None
        try:
            with open(report["pdf_path"], "rb") as handle:
                return handle.read()
        except OSError:
            return None

    # --- appointments
    def list_patient_appointments(self, tenant, lis_patient_id, limit=None):
        return list(self._patient(lis_patient_id).get("appointments", []))[:limit]

    def list_facilities(self, tenant):
        return list(self._data().get("facilities", []))

    def list_slots(self, tenant, facility_id, service_id, date_from=None, date_to=None):
        return [
            s for s in self._data().get("slots", [])
            if s.get("facility_id") == facility_id and s.get("service_id") == service_id
        ]

    def book_appointment(self, tenant, payload, idempotency_key=None):
        if not payload.get("lis_patient_id"):
            raise LISApiError(403, "PATIENT_NOT_LINKED", "Not connected")
        return {"lis_reference": f"mock-appt-{uuid.uuid4()}", "status": "CONFIRMED", "start": payload.get("start")}
