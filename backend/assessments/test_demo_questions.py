from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from rest_framework.exceptions import ValidationError
from rest_framework.test import APIClient

from .exam_services import select_questions
from .models import Category, Question


class DemoQuestionTests(TestCase):
    def seed(self, **options):
        output = StringIO()
        call_command("seed_demo_questions", stdout=output, **options)
        return output.getvalue()

    def test_distribution_content_and_idempotency(self):
        real = Question.objects.create(
            category=Category.objects.get(code="EDI"), text="Existing question",
            question_type=Question.Type.BOOLEAN, marks=1, difficulty="easy", correct_boolean=True,
        )
        self.assertIn("Created: 25", self.seed(dry_run=True))
        self.assertEqual(Question.objects.count(), 1)
        self.assertIn("Created: 25, updated: 0, skipped: 0", self.seed())
        demos = Question.objects.filter(is_demo=True)
        self.assertEqual(demos.count(), 25)
        self.assertFalse(demos.filter(is_active=True).exists())
        for code in ("EDI", "ACE", "API", "Fullstack", "DHL"):
            self.assertCountEqual(
                demos.filter(category__code=code).values_list("question_type", flat=True), Question.Type.values,
            )
        for question in demos:
            if question.question_type in {Question.Type.SINGLE, Question.Type.MULTIPLE}:
                self.assertGreaterEqual(question.options.count(), 4)
                self.assertEqual(
                    question.options.filter(is_correct=True).count(),
                    1 if question.question_type == Question.Type.SINGLE else 2,
                )
            elif question.question_type == Question.Type.PROGRAMMING:
                self.assertGreaterEqual(question.test_cases.count(), 3)
                self.assertTrue(question.test_cases.filter(
                    input_data=question.sample_input, expected_output=question.sample_output,
                ).exists())
            elif question.question_type == Question.Type.DESCRIPTIVE:
                self.assertTrue(question.expected_answer and question.evaluation_guidelines)
            else:
                self.assertIsNotNone(question.correct_boolean)

        demo = demos.first()
        with self.assertRaises(ValidationError):
            select_questions([demo.pk], demo.category)
        demo.is_active = True
        demo.save(update_fields=["is_active"])
        self.assertEqual(select_questions([demo.pk], demo.category), [demo])
        self.assertIn("Created: 0, updated: 0, skipped: 25", self.seed())
        demo.refresh_from_db()
        self.assertTrue(demo.is_active)
        real.refresh_from_db()
        self.assertEqual(real.text, "Existing question")
        self.assertFalse(real.is_demo)
        self.assertEqual(Question.objects.count(), 26)

    def test_staff_can_filter_demo_and_real_questions(self):
        self.seed()
        Question.objects.create(
            category=Category.objects.get(code="ACE"), text="Real question",
            question_type=Question.Type.BOOLEAN, marks=1, difficulty="easy", correct_boolean=False,
        )
        client = APIClient()
        client.force_login(get_user_model().objects.create_superuser("demo-reviewer"))
        url = reverse("staff-question-list")
        for mode, count in (("true", 25), ("false", 1)):
            response = client.get(url, {"is_demo": mode}, secure=True)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.data["count"], count)
            self.assertTrue(all(row["is_demo"] == (mode == "true") for row in response.data["results"]))
