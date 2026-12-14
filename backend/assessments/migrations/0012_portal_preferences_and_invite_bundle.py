from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("assessments", "0011_staff_preferences_attempt_events")]

    operations = [
        migrations.AddField(model_name="category", name="default_passing_score", field=models.DecimalField(max_digits=5, decimal_places=2, default=70)),
        migrations.AddField(model_name="category", name="is_archived", field=models.BooleanField(default=False)),
        migrations.AddField(model_name="staffpreference", name="submission_alerts", field=models.BooleanField(default=False)),
        migrations.AddField(model_name="staffpreference", name="digest_alerts", field=models.BooleanField(default=False)),
        migrations.AddField(model_name="staffpreference", name="expiry_alerts", field=models.BooleanField(default=False)),
        migrations.AddField(model_name="staffpreference", name="integrity_alerts", field=models.BooleanField(default=True)),
        migrations.AddField(model_name="staffpreference", name="bio", field=models.CharField(max_length=500, blank=True)),
        migrations.AddField(model_name="staffpreference", name="employee_id", field=models.CharField(max_length=64, blank=True)),
        migrations.AddField(model_name="staffpreference", name="avatar", field=models.TextField(blank=True)),
        migrations.AddField(model_name="staffpreference", name="theme", field=models.CharField(max_length=5, blank=True)),
        migrations.AddField(model_name="examinvitation", name="bundle_code_hash", field=models.CharField(max_length=64, blank=True)),
    ]
