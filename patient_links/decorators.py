import functools

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect

from audit_logs import services as audit

from .services import get_current_link


def lis_connected(view):
    """Gate for every clinical-data view: requires an active, administrator-approved LIS link.

    The linked patient id is placed on request.lis_link; views must use only that id.
    """

    @functools.wraps(view)
    @login_required
    def wrapper(request, *args, **kwargs):
        link = get_current_link(request)
        if link is None:
            messages.info(request, "Connect your LabConnect LIS account to view this information.")
            return redirect("links:connect")
        request.lis_link = link
        return view(request, *args, **kwargs)

    return wrapper


def log_access(request, target):
    audit.log(request, "CLINICAL_ACCESS", target=target)
