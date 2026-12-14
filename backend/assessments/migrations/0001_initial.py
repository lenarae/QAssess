import django.db.models.deletion
import django.db.models.functions.text
from django.db import migrations, models


def seed_categories(apps, schema_editor):
    category = apps.get_model("assessments", "Category")
    category.objects.using(schema_editor.connection.alias).bulk_create([
        category(code="EDI", label="EDI — Electronic Data Interchange"),
        category(code="ACE", label="ACE — IBM App Connect Enterprise"),
        category(code="API", label="API — API Development & Integration"),
        category(code="Fullstack", label="Fullstack — Full Stack Development"),
        category(code="DHL", label="DHL — DHL Technical Assessment"),
    ])


class Migration(migrations.Migration):
    initial = True
    dependencies = []

    operations = [
        migrations.CreateModel(
            name="Category",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("code", models.CharField(max_length=16, unique=True)),
                ("label", models.CharField(max_length=100)),
            ],
            options={"ordering": ["id"], "verbose_name_plural": "categories"},
        ),
        migrations.CreateModel(
            name="Candidate",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=150)),
                ("employee_id", models.CharField(max_length=64)),
                ("email", models.EmailField(max_length=254)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("category", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="assessments.category")),
            ],
            options={
                "constraints": [
                    models.UniqueConstraint(django.db.models.functions.text.Lower("employee_id"), name="candidate_employee_id_ci_unique"),
                    models.UniqueConstraint(django.db.models.functions.text.Lower("email"), name="candidate_email_ci_unique"),
                ],
            },
        ),
        migrations.RunPython(seed_categories, migrations.RunPython.noop),
    ]
