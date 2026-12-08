from django.urls import path

from appointments.api import AppointmentListAPI
from notifications.api import NotificationListAPI, NotificationReadAPI
from orders.api import OrderListAPI
from patient_links.api import ConnectionStatusAPI, LISEventWebhook
from reports.api import ReportListAPI
from results.api import ResultListAPI

urlpatterns = [
    path("patient-links/status/", ConnectionStatusAPI.as_view(), name="api-link-status"),
    path("lis/events/", LISEventWebhook.as_view(), name="api-lis-events"),
    path("orders/", OrderListAPI.as_view(), name="api-orders"),
    path("results/", ResultListAPI.as_view(), name="api-results"),
    path("reports/", ReportListAPI.as_view(), name="api-reports"),
    path("appointments/", AppointmentListAPI.as_view(), name="api-appointments"),
    path("notifications/", NotificationListAPI.as_view(), name="api-notifications"),
    path("notifications/<int:pk>/read/", NotificationReadAPI.as_view(), name="api-notification-read"),
]
