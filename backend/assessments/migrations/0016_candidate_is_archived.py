from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("assessments", "0015_integrity_snapshot")]

    operations = [
        migrations.AddField(
            model_name="candidate",
            name="is_archived",
            field=models.BooleanField(default=False),
        ),
    ]
