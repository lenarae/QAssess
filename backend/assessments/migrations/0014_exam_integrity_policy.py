from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("assessments", "0013_question_evaluation_mode")]

    operations = [
        migrations.AddField(
            model_name="exam",
            name="integrity_policy",
            field=models.JSONField(blank=True, default=dict),
        ),
    ]
