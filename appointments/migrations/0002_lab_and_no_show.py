from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("appointments", "0001_initial")]

    operations = [
        migrations.AddField(model_name="appointment", name="tenant_slug", field=models.CharField(blank=True, default="", max_length=64)),
        migrations.AddField(model_name="appointment", name="lab_name", field=models.CharField(blank=True, default="", max_length=150)),
        migrations.AlterField(
            model_name="appointment",
            name="status",
            field=models.CharField(
                choices=[("REQUESTED", "Requested"), ("CONFIRMED", "Confirmed"), ("CANCELLED", "Cancelled"), ("COMPLETED", "Completed"), ("DECLINED", "Declined"), ("CHECKED_IN", "Checked in"), ("IN_PROGRESS", "In progress"), ("NO_SHOW", "No show")],
                default="REQUESTED", max_length=12,
            ),
        ),
    ]
