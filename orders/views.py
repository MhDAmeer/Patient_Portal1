from django.http import Http404
from django.shortcuts import render

from lis_integration.client import get_client
from lis_integration.services import lis_call
from patient_links.decorators import lis_connected, log_access


@lis_connected
def order_list(request):
    link = request.lis_link
    orders = lis_call(request, get_client().list_orders, link.tenant_slug, link.lis_patient_id, default=[])
    q = request.GET.get("q", "").strip().lower()
    status = request.GET.get("status", "")
    statuses = sorted({o.get("status", "") for o in orders if o.get("status")})
    if q:
        orders = [
            o for o in orders
            if q in str(o.get("order_id", "")).lower() or any(q in str(t).lower() for t in o.get("test_names", []))
        ]
    if status:
        orders = [o for o in orders if o.get("status") == status]
    orders = sorted(orders, key=lambda o: o.get("ordered_at") or "", reverse=True)
    log_access(request, "orders:list")
    return render(request, "orders/orders.html", {"orders": orders, "q": q, "status": status, "statuses": statuses})


@lis_connected
def order_detail(request, order_id):
    client, link = get_client(), request.lis_link
    tenant, pid = link.tenant_slug, link.lis_patient_id
    order = lis_call(request, client.get_order, tenant, pid, order_id)
    if not order:
        raise Http404
    results = [r for r in lis_call(request, client.list_results, tenant, pid, default=[]) if r.get("order_id") == order_id]
    reports = [r for r in lis_call(request, client.list_reports, tenant, pid, default=[]) if r.get("order_id") == order_id]
    log_access(request, f"orders:{order_id}")
    return render(request, "orders/order_details.html", {"order": order, "results": results, "reports": reports})
