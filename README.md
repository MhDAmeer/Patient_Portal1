# Patient Portal

An independent Django portal for patients. Anyone can register and sign in. Connecting to the laboratory
record (LIS) is optional and needs three stages: matching details, an emailed code, and LIS administrator approval.

```
Browser -> Django + DRF portal -> Portal database
                 |
                 +-> LIS client (API only) -> existing LabConnect LIS
```

The portal never touches the LIS database and holds no LIS credentials in the browser.

## Setup (VS Code terminal)

Windows PowerShell:

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
```

macOS / Linux:

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Then (same on every OS):

```bash
python manage.py makemigrations accounts audit_logs notifications profiles patient_links appointments
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

Open http://127.0.0.1:8000/. Emails (verification codes, OTPs, password resets) print in the terminal
because `.env.example` uses the console email backend.

`createsuperuser` makes an active staff account. Staff see an administration dashboard with read-only
**Connection requests** and **Audit log** pages, plus **Lab Connect Limit** to set the maximum number
of patient records that may be connected through one portal login email. The default is five per email.

### SQL Server

```bash
pip install -r requirements-sqlserver.txt
```

Install the Microsoft ODBC Driver 18, then set `DB_ENGINE=mssql` and the `DB_*` values in `.env`.
Create an empty database first, then run `migrate`.

## Project layout

| App | Purpose |
|---|---|
| `accounts` | Custom user, registration, email OTP, login, optional email MFA, password reset, sessions, rate limiting |
| `profiles` | Portal profile and notification preferences |
| `patient_links` | Three-stage LIS linking, `PatientLink` (the only gate to clinical data), signed LIS callbacks |
| `lis_integration` | LIS client interface and the **mock** client |
| `dashboard` | Home page, dashboard, shared template tags |
| `orders`, `results`, `reports` | Patient-scoped data from the LIS (reports use an authenticated PDF proxy) |
| `appointments` | Facility/service/slot browsing, request, cancel, reschedule |
| `notifications` | In-app notifications (+ optional email) |
| `audit_logs` | Append-only audit trail and staff monitoring page |

Templates are in `templates/`, styles in `static/css/app.css`, scripts in `static/js/`.

## LIS connection flow (Patient Portal - LIS API v1)

1. **Details** - Patient Name, MRN, Date of Birth and Email must all match one patient in one lab (`verify`). The LIS
   returns the lab (`tenant_slug`) that owns the record. No match shows a friendly error. An ambiguous match, or a
   record already linked to another account, becomes `REVIEW_REQUIRED`; nothing is selected automatically.
2. **Code** - the **LIS** emails a 6-digit code to the address on its record and checks it. The portal only forwards
   what the patient types and never sees or stores a code. Resend has a local cool-down; the LIS limits sends and attempts.
3. **Administrator approval** - the portal submits a link request. The decision arrives as a signed
   `connection_decision` event, or the portal polls (the pending page and `lis_sync`). On approval the portal calls
   `confirm`, checks the patient id matches the verified record, and only then creates the `PatientLink`.
   A `connection_revoked` event (or a `PATIENT_NOT_LINKED` answer) ends a link immediately.

One portal serves many labs: a user can hold one link per lab and switch labs from the top bar. Ids are only unique
inside a lab, so every call carries `X-Tenant-Slug`. Every clinical request goes through `@lis_connected`
(or the `IsConnectedPatient` API permission), which needs an active link and uses only that link's lab and patient id.

Appointments are **booking only** (the LIS confirms immediately). Changes or cancellations are made by the lab and
arrive as `appointment_status` events. Booking requires a connected patient.

## LIS settings (`.env`)

| Setting | Purpose |
| --- | --- |
| `LIS_BASE_URL` | e.g. `https://<lis-host>/portal-api/v1`. Empty = development mock. |
| `LIS_CLIENT_ID`, `LIS_CLIENT_SECRET` | OAuth2 client credentials (one token for all labs, 15 minutes, refreshed automatically). |
| `LIS_EVENT_SECRET` | Signs events the LIS posts to `/api/v1/lis/events/`. Events are refused while empty. |
| `LIS_TIMEOUT` | Seconds per LIS call (default 10). |

Events need a callback URL the LIS machine can reach. If it cannot, leave `LIS_EVENT_SECRET` empty and schedule
`python manage.py lis_sync` every 1-5 minutes; connection decisions are then picked up by polling.
Event headers: `X-LIS-Timestamp`, `X-LIS-Signature: sha256=HMAC(secret, "<timestamp>.<raw body>")`,
`X-LIS-Event-Id` (repeats are acknowledged and ignored), `X-LIS-Tenant`. Handled: `connection_decision`,
`connection_revoked`, `report_released`, `appointment_status`, `ping`.

## Mock LIS (development only)

With `LIS_BASE_URL` empty the mock client is used and the top bar shows a MOCK badge. With no data file it matches
nobody; the mock "LIS" writes its one-time code to the server log. To try the flow point `LIS_MOCK_DATA_FILE` at a
JSON file you create (outside git):

```json
{
  "patients": [{
    "lis_patient_id": "P-1", "tenant_slug": "mock-lab", "lab_name": "Mock Lab",
    "name": "...", "mrn": "...", "dob": "YYYY-MM-DD", "email": "...",
    "orders":  [{"order_id": "", "test_names": [""], "ordered_at": "ISO", "facility": "", "status": ""}],
    "results": [{"result_id": "", "order_id": "", "test_code": "", "test_name": "", "value": "", "unit": "",
                 "reference_range": "", "flag": "", "released_at": "ISO", "facility": ""}],
    "reports": [{"report_id": "", "order_id": "", "title": "", "issued_at": "ISO", "pdf_path": "/path/file.pdf"}]
  }],
  "facilities": [{"facility_id": "", "name": "", "services": [{"service_id": "", "name": ""}]}],
  "slots": [{"facility_id": "", "service_id": "", "start": "ISO", "end": "ISO"}]
}
```

```bash
python manage.py lis_mock_decide                       # list requests awaiting approval
python manage.py lis_mock_decide <reference> approve --admin-id admin1
```

The command refuses to run unless the mock client is active.

## Housekeeping

Schedule `python manage.py housekeeping` daily. It removes expired sessions, stale tracked sessions, abandoned
link requests, old LIS event ids, old read notifications and aged audit rows (CLINICAL_ACCESS 180 days, others 2 years;
adjust with `--clinical-access-days` / `--audit-days`).

## Portal REST API (`/api/v1/`, session auth, JSON)

`patient-links/status/`, `orders/`, `results/`, `reports/`, `appointments/`, `notifications/`,
`notifications/<id>/read/`, and the signed `lis/events/`. Clinical endpoints return 403 unless the user has an active link.

## Security summary

PBKDF2 password hashing with a 10-character minimum; hashed single-use OTPs; CSRF on all forms; template auto-escaping;
HttpOnly, SameSite and (outside DEBUG) Secure cookies; 30-minute idle session timeout; login, OTP, resend and
verification rate limits; DRF throttling; session list and revoke; optional email two-step sign-in; audit entries for
registration, verification, OTP, approval, rejection, linking and every clinical data access. OTPs, full MRNs and
clinical values are never written to the audit log. Full MRNs are retained on link requests for staff-only
monitoring; patient-facing pages and APIs show only masked MRNs. Django admin shows link records read-only.

## Before production

- Set `DEBUG=False`, a long `SECRET_KEY`, `ALLOWED_HOSTS`, `SECURE_SSL_REDIRECT=True`, and serve over HTTPS.
- Use a shared cache (`CACHE_BACKEND=redis` + `REDIS_URL`, or `db` after `createcachetable`) so rate limits work across workers; behind a proxy set `BEHIND_PROXY=True` and `TRUSTED_PROXY_COUNT`.
- Run `python manage.py collectstatic` and serve `staticfiles/` from your web server.
- Configure real SMTP, a dedicated database account, `LIS_BASE_URL`, `LIS_CLIENT_SECRET` and (if you use events) `LIS_EVENT_SECRET`.
- Schedule `housekeeping` (daily) and, without events, `lis_sync`.
- Complete the privacy, data-protection and security review required for healthcare data. This project is not a compliance certification.

## Not included

By request there are no automated tests and no sample or synthetic data.
