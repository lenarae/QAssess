import json
from pathlib import Path

from django.core.management.base import BaseCommand
from django.db import transaction

from assessments.models import Category, Question
from assessments.question_serializers import QuestionSerializer


class Command(BaseCommand):
    help = "Create the inactive illustrative QAssess demo question set."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true")

    @transaction.atomic
    def handle(self, *, dry_run, **options):
        data = json.loads(Path(__file__).with_name("demo_questions.json").read_text(encoding="utf-8"))
        # Serialize seed runs without locking existing question rows or replacing staff edits.
        list(Category.objects.select_for_update().filter(
            code__in={question["category"] for question in data}
        ).order_by("pk"))
        created = skipped = 0
        for payload in data:
            key = f'{payload["category"]}:{payload["question_type"]}'
            if Question.objects.filter(demo_key=key).exists():
                skipped += 1
                continue
            serializer = QuestionSerializer(data=payload)
            serializer.is_valid(raise_exception=True)
            if not dry_run:
                serializer.save(demo_key=key, is_demo=True, is_active=False)
            created += 1
        prefix = "Dry run (planned): " if dry_run else ""
        self.stdout.write(f"{prefix}Created: {created}, updated: 0, skipped: {skipped}")
