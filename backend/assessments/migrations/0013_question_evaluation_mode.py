from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("assessments", "0012_portal_preferences_and_invite_bundle")]

    operations = [
        migrations.AddField(
            model_name="question",
            name="evaluation_mode",
            field=models.CharField(
                choices=[("auto", "Automatic"), ("manual", "Manual")], default="auto", max_length=6,
            ),
        ),
        migrations.AddConstraint(
            model_name="question",
            constraint=models.CheckConstraint(
                condition=models.Q(evaluation_mode="auto") | models.Q(
                    evaluation_mode="manual", question_type__in=["descriptive", "programming"]
                ),
                name="question_valid_evaluation_mode",
            ),
        ),
    ]
