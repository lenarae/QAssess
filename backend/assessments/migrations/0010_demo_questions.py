from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("assessments", "0009_staff_mfa")]

    operations = [
        migrations.AddField(
            model_name="question", name="is_demo", field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name="question", name="demo_key",
            field=models.CharField(blank=True, editable=False, max_length=40, null=True, unique=True),
        ),
    ]
