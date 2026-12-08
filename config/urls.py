from django.conf import settings
from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path(settings.ADMIN_URL, admin.site.urls),
    path("", include("dashboard.urls")),
    path("accounts/", include("accounts.urls")),
    path("profile/", include("profiles.urls")),
    path("lis/", include("patient_links.urls")),
    path("orders/", include("orders.urls")),
    path("results/", include("results.urls")),
    path("reports/", include("reports.urls")),
    path("appointments/", include("appointments.urls")),
    path("notifications/", include("notifications.urls")),
    path("audit/", include("audit_logs.urls")),
    path("api/v1/", include("config.api_urls")),
]
