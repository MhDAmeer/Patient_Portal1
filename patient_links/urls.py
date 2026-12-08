from django.urls import path

from . import views

app_name = "links"

urlpatterns = [
    path("connect/", views.connect, name="connect"),
    path("verify-otp/", views.verify_otp, name="otp"),
    path("verify-otp/resend/", views.resend_otp, name="otp_resend"),
    path("pending/", views.pending, name="pending"),
    path("review/", views.review, name="review"),
    path("status/", views.status, name="status"),
    path("connected/", views.success, name="success"),
    path("rejected/", views.rejected, name="rejected"),
    path("cancel/", views.cancel, name="cancel"),
    path("disconnect/", views.disconnect, name="disconnect"),
    path("switch/", views.switch_lab, name="switch"),
]
