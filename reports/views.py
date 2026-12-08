from django.http import Http404, HttpResponse
from django.shortcuts import render
from django.utils.text import slugify

from lis_integration.client import LISError, get_client
from lis_integration.services import describe_error, lis_call
from patient_links.decorators import lis_connected, log_access


@lis_connected
def report_list(request):
    link = request.lis_link
    reports = lis_call(request, get_client().list_reports, link.tenant_slug, link.lis_patient_id, default=[])
    q = request.GET.get("q", "").strip().lower()
    if q:
        reports = [r for r in reports if q in str(r.get("title", "")).lower() or q in str(r.get("order_id", "")).lower()]
    reports = sorted(reports, key=lambda r: r.get("issued_at") or "", reverse=True)
    log_access(request, "reports:list")
    return render(request, "reports/reports.html", {"reports": reports, "q": q})


@lis_connected
def report_file(request, report_id):
    """Authenticated proxy for report PDFs: no public or guessable URLs, never cached."""
    try:
        pdf = get_client().get_report_pdf(request.lis_link.tenant_slug, request.lis_link.lis_patient_id, report_id)
    except LISError as exc:
        return HttpResponse(describe_error(request, exc), status=502)
    if not pdf:
        raise Http404
    log_access(request, f"reports:{report_id}")
    inline = request.GET.get("inline") == "1"
    response = HttpResponse(pdf, content_type="application/pdf")
    name = slugify(report_id) or "report"
    response["Content-Disposition"] = f'{"inline" if inline else "attachment"}; filename="report-{name}.pdf"'
    response["Cache-Control"] = "private, no-store"
    return response
