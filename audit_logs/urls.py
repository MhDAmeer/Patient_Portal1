from django.urls import path

from . import views

app_name = "audit"

urlpatterns = [
    path("", views.audit_dashboard, name="index"),
    path("requests/", views.audit_requests, name="requests"),
    path("gmail-limits/", views.gmail_limits, name="gmail_limits"),
    path("logs/", views.audit_logs, name="logs"),
]
