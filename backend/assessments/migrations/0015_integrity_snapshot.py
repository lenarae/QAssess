import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("assessments", "0014_exam_integrity_policy")]
    operations = [
        migrations.CreateModel(
            name="IntegritySnapshot",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("image", models.BinaryField()),
                ("captured_at", models.DateTimeField()),
                ("expires_at", models.DateTimeField(db_index=True)),
                ("attempt", models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE, related_name="integrity_snapshots", to="assessments.examattempt",
                )),
            ],
        ),
    ]
