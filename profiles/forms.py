from django import forms

from accounts.forms import BootstrapMixin

from .models import Profile


class ProfileForm(BootstrapMixin, forms.Form):
    full_name = forms.CharField(max_length=150, label="Full name")
    phone = forms.RegexField(
        regex=r"^[0-9+\-\s()]{7,20}$", required=False, label="Phone number",
        error_messages={"invalid": "Enter a valid phone number."},
    )

    def clean_full_name(self):
        return " ".join(self.cleaned_data["full_name"].split())


class PreferencesForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = Profile
        fields = ["notify_email", "notify_appointments", "notify_reports"]
