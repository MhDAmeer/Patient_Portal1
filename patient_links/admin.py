from django.contrib import admin

from .models import GmailAccountLimit, LinkRequest, PatientLink


class ReadOnlyAdmin(admin.ModelAdmin):
    """Link state changes only through the verified workflow and LIS administrator decisions."""

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(LinkRequest)
class LinkRequestAdmin(ReadOnlyAdmin):
    list_display = ("reference", "user", "lab_name", "status", "mrn", "decided_by", "created_at")
    list_filter = ("status",)
    search_fields = ("user__email", "reference")


@admin.register(PatientLink)
class PatientLinkAdmin(ReadOnlyAdmin):
    list_display = ("user", "lab_name", "mrn", "status", "approved_by", "linked_at")
    list_filter = ("status",)

    @admin.display(description="MRN")
    def mrn(self, obj):
        return obj.request.mrn


@admin.register(GmailAccountLimit)
class GmailAccountLimitAdmin(admin.ModelAdmin):
    list_display = ("gmail", "max_accounts")
    search_fields = ("gmail",)
