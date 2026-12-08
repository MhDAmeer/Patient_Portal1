from datetime import date

from django import forms

from accounts.forms import BootstrapMixin
from .models import GmailAccountLimit


class ConnectForm(BootstrapMixin, forms.Form):
    patient_name = forms.CharField(max_length=150, label="Patient Name")
    mrn = forms.CharField(max_length=40, label="MRN Number")
    dob = forms.DateField(label="Date of Birth", widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    gmail = forms.EmailField(label="Email Address", help_text="Enter the email address registered with the laboratory.")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["dob"].widget.attrs["max"] = date.today().isoformat()

    def clean_patient_name(self):
        return " ".join(self.cleaned_data["patient_name"].split())

    def clean_mrn(self):
        return self.cleaned_data["mrn"].strip()

    def clean_dob(self):
        value = self.cleaned_data["dob"]
        if value > date.today():
            raise forms.ValidationError("Date of birth cannot be in the future.")
        return value

    def clean_gmail(self):
        return self.cleaned_data["gmail"].strip().lower()


class GmailAccountLimitForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = GmailAccountLimit
        fields = ("gmail", "max_accounts")
        labels = {"gmail": "Portal login email", "max_accounts": "Patient connection limit"}
        help_texts = {
            "max_accounts": "Overrides the default limit of 5 for this portal email address.",
        }

    def clean_gmail(self):
        return self.cleaned_data["gmail"].strip().lower()
