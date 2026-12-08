"""HTTP client for the real LIS (Patient Portal - LIS API v1).

- One OAuth 2 client-credentials token (15 min) is reused for every lab and refreshed once on a 401.
- Every call sends Authorization, X-Request-Id and (when a lab is known) X-Tenant-Slug; POSTs send Idempotency-Key.
- Hard timeouts everywhere. Only idempotent reads (GET) are retried. Request bodies and responses are never logged.
- Uses only the standard library, so there is no extra dependency.
"""
import json
import logging
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import date

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

from .client import AMBIGUOUS, MATCH, NO_MATCH, LISApiError, LISClient, LISError, LISUnavailable, VerifyResult

logger = logging.getLogger(__name__)

PAGE_LIMIT = 200  # LIS maximum is 500
MAX_PAGES = 25  # safety stop: at most 5000 items per list
MAX_PDF_BYTES = 50 * 1024 * 1024
PDF_TIMEOUT = 30
_TENANT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")


def _seg(value):
    """One URL path segment from an id that may come from a user-controlled URL: no slashes, no traversal."""
    return urllib.parse.quote(str(value), safe="")


class HttpLISClient(LISClient):
    def __init__(self):
        self.base = settings.LIS_BASE_URL.rstrip("/") + "/"
        self.client_id = settings.LIS_CLIENT_ID
        self.client_secret = settings.LIS_CLIENT_SECRET
        self.timeout = settings.LIS_TIMEOUT
        if not (settings.LIS_BASE_URL and self.client_id and self.client_secret):
            raise ImproperlyConfigured("LIS_BASE_URL, LIS_CLIENT_ID and LIS_CLIENT_SECRET must be set in .env.")
        self._lock = threading.Lock()
        self._token = None
        self._expires_at = 0.0

    # ------------------------------------------------------------ transport
    def _get_token(self, force=False):
        with self._lock:
            if not force and self._token and time.time() < self._expires_at - 30:
                return self._token
            data = self._send(
                "POST",
                "oauth/token",
                body={"grant_type": "client_credentials", "client_id": self.client_id, "client_secret": self.client_secret},
            )
            token = data.get("access_token") if isinstance(data, dict) else None
            if not token:
                raise LISUnavailable("LIS token response had no access_token")
            self._token = token
            self._expires_at = time.time() + int(data.get("expires_in") or 900)
            return token

    def _send(self, method, path, *, token=None, tenant=None, body=None, params=None, portal_user=None,
              idem=None, binary=False, timeout=None):
        url = self.base + path.lstrip("/")
        if params:
            query = {k: v for k, v in params.items() if v not in (None, "")}
            if query:
                url += "?" + urllib.parse.urlencode(query)
        rid = str(uuid.uuid4())
        headers = {
            "Accept": "application/pdf" if binary else "application/json",
            "X-Request-Id": rid,
            "User-Agent": "patient-portal/1.0",
        }
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        elif method == "POST":
            data = b""  # POST without a body (otp/send)
        if token:
            headers["Authorization"] = f"Bearer {token}"
        if tenant:
            if not _TENANT_RE.match(str(tenant)):
                raise LISError("Invalid lab identifier")
            headers["X-Tenant-Slug"] = str(tenant)
        if portal_user:
            headers["X-Portal-User"] = str(portal_user)
        if method == "POST" and token:
            headers["Idempotency-Key"] = idem or str(uuid.uuid4())

        started = time.monotonic()
        retry_after = None
        try:
            request = urllib.request.Request(url, data=data, method=method, headers=headers)
            with urllib.request.urlopen(request, timeout=timeout or self.timeout) as resp:
                status = resp.status
                raw = resp.read(MAX_PDF_BYTES + 1 if binary else 4 * 1024 * 1024)
        except urllib.error.HTTPError as exc:
            status = exc.code
            raw = exc.read(65536)
            retry_after = exc.headers.get("Retry-After") if exc.headers else None
        except (urllib.error.URLError, OSError, ValueError) as exc:  # DNS, refused, timeout, TLS, bad header
            logger.warning("LIS request failed (%s) request_id=%s", type(exc).__name__, rid)
            raise LISUnavailable("LIS unreachable") from exc
        logger.info("LIS %s -> %s in %.0f ms request_id=%s", method, status, (time.monotonic() - started) * 1000, rid)

        if status >= 400:
            raise self._error(status, raw, retry_after)
        if binary:
            if len(raw) > MAX_PDF_BYTES:
                raise LISError("Report too large")
            return raw
        if not raw:
            return {}
        try:
            return json.loads(raw)
        except ValueError as exc:
            raise LISUnavailable("LIS returned invalid JSON") from exc

    @staticmethod
    def _error(status, raw, retry_after):
        code = message = ""
        try:
            err = json.loads(raw).get("error", {})
            code, message = str(err.get("code", "")), str(err.get("message", ""))
        except (ValueError, AttributeError):
            pass
        try:
            wait = int(retry_after) if retry_after else None
        except ValueError:
            wait = None
        if status >= 500 and not code:
            return LISUnavailable(f"LIS server error {status}")
        return LISApiError(status, code, message, wait)

    def _request(self, method, path, **kw):
        """Authenticated call: refreshes the token once on 401; retries GET once on a transient failure."""
        attempts = 2 if method == "GET" else 1
        for attempt in range(attempts):
            token = self._get_token()
            try:
                try:
                    return self._send(method, path, token=token, **kw)
                except LISApiError as exc:
                    if exc.status != 401:
                        raise
                    return self._send(method, path, token=self._get_token(force=True), **kw)
            except LISUnavailable:
                if attempt + 1 >= attempts:
                    raise
                time.sleep(0.4)

    def _items(self, tenant, path, params=None, limit=None):
        """Follow next_cursor until null (bounded). With `limit`, return just that many newest items."""
        items, cursor, seen = [], None, set()
        for _ in range(MAX_PAGES):
            query = dict(params or {})
            query["limit"] = limit or PAGE_LIMIT
            if cursor:
                query["cursor"] = cursor
            data = self._request("GET", path, tenant=tenant, params=query)
            items.extend(data.get("items") or [])
            cursor = data.get("next_cursor")
            if limit or not cursor or cursor in seen:
                break
            seen.add(cursor)
        return items[:limit] if limit else items

    def _one(self, tenant, path):
        try:
            return self._request("GET", path, tenant=tenant)
        except LISApiError as exc:
            if exc.status == 404:
                return None
            raise

    # ------------------------------------------------------------ linking
    def verify_patient(self, *, name, mrn, dob, email, portal_user=None):
        data = self._request(
            "POST",
            "patients/verify",
            body={"name": name, "mrn": mrn, "date_of_birth": dob.isoformat(), "email": email},
            portal_user=portal_user,
        )
        outcome = data.get("outcome")
        if outcome in (NO_MATCH, AMBIGUOUS):
            return VerifyResult(outcome)
        if outcome != MATCH or not data.get("tenant_slug") or not data.get("lis_patient_id"):
            raise LISUnavailable("Unexpected verify response")
        try:
            returned_dob = date.fromisoformat(str(data.get("date_of_birth")))
        except ValueError:
            returned_dob = None
        return VerifyResult(
            MATCH,
            tenant_slug=str(data["tenant_slug"]),
            lab_name=str(data.get("lab_name") or ""),
            lis_patient_id=str(data["lis_patient_id"]),
            patient_name=str(data.get("patient_name") or ""),
            mrn=str(data.get("mrn") or ""),
            dob=returned_dob,
            email=str(data.get("email") or ""),
        )

    def send_otp(self, tenant, lis_patient_id):
        data = self._request("POST", f"patients/{_seg(lis_patient_id)}/otp/send", tenant=tenant)
        return int(data.get("expires_in") or 300)

    def verify_otp(self, tenant, lis_patient_id, code):
        data = self._request("POST", f"patients/{_seg(lis_patient_id)}/otp/verify", tenant=tenant, body={"code": code})
        return bool(data.get("valid")), data.get("attempts_left")

    def submit_link_request(self, tenant, payload):
        return self._request("POST", "link-requests", tenant=tenant, body=payload)

    def get_link_request(self, tenant, external_ref):
        return self._request("GET", f"link-requests/{_seg(external_ref)}", tenant=tenant)

    def confirm_link(self, tenant, external_ref, lis_patient_id, admin_id):
        data = self._request(
            "POST",
            f"link-requests/{_seg(external_ref)}/confirm",
            tenant=tenant,
            body={"lis_patient_id": lis_patient_id, "admin_id": admin_id},
        )
        return data.get("confirmed") is True

    # ------------------------------------------------------------ clinical data
    def list_orders(self, tenant, lis_patient_id, limit=None):
        return self._items(tenant, f"patients/{_seg(lis_patient_id)}/orders", limit=limit)

    def get_order(self, tenant, lis_patient_id, order_id):
        return self._one(tenant, f"patients/{_seg(lis_patient_id)}/orders/{_seg(order_id)}")

    def list_results(self, tenant, lis_patient_id, limit=None, test_code=None):
        return self._items(tenant, f"patients/{_seg(lis_patient_id)}/results", {"test_code": test_code}, limit)

    def get_result(self, tenant, lis_patient_id, result_id):
        return self._one(tenant, f"patients/{_seg(lis_patient_id)}/results/{_seg(result_id)}")

    def list_reports(self, tenant, lis_patient_id, limit=None):
        return self._items(tenant, f"patients/{_seg(lis_patient_id)}/reports", limit=limit)

    def get_report_pdf(self, tenant, lis_patient_id, report_id):
        try:
            return self._request(
                "GET", f"patients/{_seg(lis_patient_id)}/reports/{_seg(report_id)}/pdf",
                tenant=tenant, binary=True, timeout=PDF_TIMEOUT,
            )
        except LISApiError as exc:
            if exc.status == 404:
                return None
            raise

    # ------------------------------------------------------------ appointments
    def list_patient_appointments(self, tenant, lis_patient_id, limit=None):
        return self._items(tenant, f"patients/{_seg(lis_patient_id)}/appointments", limit=limit)

    def list_facilities(self, tenant):
        return self._items(tenant, "facilities")

    def list_slots(self, tenant, facility_id, service_id, date_from=None, date_to=None):
        params = {"facility_id": facility_id, "service_id": service_id, "date_from": date_from, "date_to": date_to}
        return self._request("GET", "slots", tenant=tenant, params=params).get("items") or []

    def book_appointment(self, tenant, payload, idempotency_key=None):
        return self._request("POST", "appointments", tenant=tenant, body=payload, idem=idempotency_key)
