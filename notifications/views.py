from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from .models import Notification


@login_required
def notification_list(request):
    kind = request.GET.get("kind", "")
    items = Notification.objects.filter(user=request.user)
    if kind:
        items = items.filter(kind=kind)
    return render(
        request,
        "notifications/notifications.html",
        {"items": items[:100], "kinds": Notification.Kind.choices, "kind": kind},
    )


@login_required
@require_POST
def mark_read(request, pk):
    Notification.objects.filter(pk=pk, user=request.user).update(is_read=True)
    note = Notification.objects.filter(pk=pk, user=request.user).first()
    if note and note.link and note.link.startswith("/"):
        return redirect(note.link)
    return redirect("notifications:index")


@login_required
@require_POST
def mark_all_read(request):
    Notification.objects.filter(user=request.user, is_read=False).update(is_read=True)
    return redirect("notifications:index")
