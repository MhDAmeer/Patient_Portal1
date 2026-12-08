from django.urls import path

from . import views

app_name = "profiles"

urlpatterns = [
    path("", views.profile, name="profile"),
    path("settings/", views.settings_view, name="settings"),
]
