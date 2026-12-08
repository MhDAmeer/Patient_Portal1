from django.db import migrations, models
from django.db.models import Q


class Migration(migrations.Migration):
    """Multi-lab links (tenant_slug), LIS-owned one-time codes, and processed-event tracking.

    Existing development links have no tenant_slug and cannot be used with the real LIS: reconnect them.
    """

    dependencies = [
        ("patient_links", "0001_initial"),
    ]

    operations = [
        migrations.RemoveConstraint(model_name="patientlink", name="uniq_active_link_per_user"),
        migrations.RemoveConstraint(model_name="patientlink", name="uniq_active_link_per_lis_patient"),
        migrations.RemoveField(model_name="linkrequest", name="otp_salt"),
        migrations.RemoveField(model_name="linkrequest", name="otp_hash"),
        migrations.RemoveField(model_name="linkrequest", name="otp_attempts"),
        migrations.RemoveField(model_name="linkrequest", name="otp_sends"),
        migrations.RemoveField(model_name="linkrequest", name="otp_email"),
        migrations.AddField(
            model_name="linkrequest",
            name="tenant_slug",
            field=models.CharField(blank=True, default="", max_length=64),
        ),
        migrations.AddField(
            model_name="linkrequest",
            name="lab_name",
            field=models.CharField(blank=True, default="", max_length=150),
        ),
        migrations.AddField(
            model_name="patientlink",
            name="tenant_slug",
            field=models.CharField(default="", max_length=64),
        ),
        migrations.AddField(
            model_name="patientlink",
            name="lab_name",
            field=models.CharField(blank=True, default="", max_length=150),
        ),
        migrations.AddConstraint(
            model_name="patientlink",
            constraint=models.UniqueConstraint(
                condition=Q(("status", "ACTIVE")),
                fields=("tenant_slug", "lis_patient_id"),
                name="uniq_active_link_per_lab_patient",
            ),
        ),
        migrations.CreateModel(
            name="ProcessedEvent",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("event_id", models.CharField(max_length=128, unique=True)),
                ("tenant_slug", models.CharField(blank=True, max_length=64)),
                ("event_type", models.CharField(max_length=40)),
                ("received_at", models.DateTimeField(auto_now_add=True, db_index=True)),
            ],
        ),
    ]
