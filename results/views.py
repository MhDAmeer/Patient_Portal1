from django.http import Http404
from django.shortcuts import render

from lis_integration.client import get_client
from lis_integration.services import lis_call
from patient_links.decorators import lis_connected, log_access


def _number(value):
    try:
        return float(str(value).replace(",", "").strip())
    except ValueError:
        return None


@lis_connected
def result_list(request):
    link = request.lis_link
    results = lis_call(request, get_client().list_results, link.tenant_slug, link.lis_patient_id, default=[])
    q = request.GET.get("q", "").strip().lower()
    flag = request.GET.get("flag", "")
    flags = sorted({r.get("flag", "") for r in results if r.get("flag")})
    if q:
        results = [r for r in results if q in str(r.get("test_name", "")).lower() or q in str(r.get("order_id", "")).lower()]
    if flag:
        results = [r for r in results if r.get("flag") == flag]
    results = sorted(results, key=lambda r: r.get("released_at") or "", reverse=True)
    log_access(request, "results:list")
    return render(request, "results/results.html", {"results": results, "q": q, "flag": flag, "flags": flags})


@lis_connected
def result_detail(request, result_id):
    client, link = get_client(), request.lis_link
    tenant, pid = link.tenant_slug, link.lis_patient_id
    result = lis_call(request, client.get_result, tenant, pid, result_id)
    if not result:
        raise Http404
    history = lis_call(request, client.list_results, tenant, pid, test_code=result.get("test_code"), default=[]) if result.get("test_code") else [result]
    history = sorted(history, key=lambda r: r.get("released_at") or "")
    points = [(str(r.get("released_at", ""))[:10], _number(r.get("value"))) for r in history]
    points = [(d, v) for d, v in points if v is not None]
    chart = {
        "label": f"{result.get('test_name', 'Result')} ({result.get('unit', '')})".replace(" ()", ""),
        "labels": [d for d, _ in points],
        "values": [v for _, v in points],
        "unit": result.get("unit", ""),
        "low": result.get("reference_low"),
        "high": result.get("reference_high"),
    }
    log_access(request, f"results:{result_id}")
    return render(
        request,
        "results/result_details.html",
        {"result": result, "history": list(reversed(history)), "chart": chart, "can_chart": len(points) >= 2},
    )
