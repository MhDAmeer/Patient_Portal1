from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render

from audit_logs import services as audit
from patient_links.services import connection_status

from .forms import PreferencesForm, ProfileForm
from .models import Profile


@login_required
def profile(request):
    prof, _ = Profile.objects.get_or_create(user=request.user)
    form = ProfileForm(request.POST or None, initial={"full_name": request.user.full_name, "phone": prof.phone})
    if request.method == "POST" and form.is_valid():
        request.user.full_name = form.cleaned_data["full_name"]
        request.user.save(update_fields=["full_name"])
        prof.phone = form.cleaned_data["phone"]
        prof.save(update_fields=["phone"])
        audit.log(request, "PROFILE_UPDATED")
        messages.success(request, "Profile updated.")
        return redirect("profiles:profile")
    status, _ = connection_status(request.user)
    return render(request, "profiles/profile.html", {"form": form, "link_status": status})


@login_required
def settings_view(request):
    prof, _ = Profile.objects.get_or_create(user=request.user)
    form = PreferencesForm(request.POST or None, instance=prof)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Preferences saved.")
        return redirect("profiles:settings")
    return render(request, "profiles/settings.html", {"form": form})
