import csv
import io
from decimal import Decimal
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient, APITestCase

from .models import Exam, ExamQuestion, Question
from .question_scoring import score_multiple_select


@override_settings(SECURE_SSL_REDIRECT=False, CSRF_COOKIE_SECURE=False, SESSION_COOKIE_SECURE=False)
class QuestionBankTests(APITestCase):
    base = {"text": "Original question", "category": "EDI", "marks": "2.50", "difficulty": "medium"}
    options = [{"text": "Alpha", "is_correct": True}, {"text": "Beta", "is_correct": False}]

    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.staff = users.create_user(username="author", is_staff=True)
        cls.staff.user_permissions.add(*Permission.objects.filter(content_type__model="question"))
        cls.viewer = users.create_user(username="viewer", is_staff=True)
        cls.viewer.user_permissions.add(Permission.objects.get(codename="view_question"))
        cls.candidate = users.create_user(username="candidate")
        cls.candidate.user_permissions.add(Permission.objects.get(codename="view_question"))

    def setUp(self):
        self.client.force_login(self.staff)
        self.list_url = reverse("staff-question-list")

    def create_question(self, **fields):
        return self.client.post(self.list_url, self.base | {"question_type": "true_false", "correct_boolean": False} | fields, format="json")

    def test_create_each_question_type(self):
        cases = {
            "single_choice": {"options": self.options},
            "multiple_select": {"options": self.options + [{"text": "Gamma", "is_correct": True}]},
            "true_false": {"correct_boolean": False},
            "descriptive": {"evaluation_guidelines": "Check the assumptions."},
            "programming": {
                "language": "python", "input_description": "Whitespace-separated values.",
                "output_description": "Print the values.", "constraints": "At most three values.",
                "sample_output": "  one\n",
                "test_cases": [{"input_data": "  one\n", "expected_output": "  one\n"}],
            },
        }
        for question_type, data in cases.items():
            with self.subTest(question_type=question_type):
                response = self.client.post(self.list_url, self.base | {"question_type": question_type} | data, format="json")
                self.assertEqual(response.status_code, 201, response.data)
                question = Question.objects.get(pk=response.data["id"])
                self.assertEqual(question.created_by, self.staff)
        self.assertEqual(Question.objects.get(question_type="multiple_select").options.filter(is_correct=True).count(), 2)
        self.assertEqual(Question.objects.get(question_type="programming").test_cases.get().expected_output, "  one\n")

    def test_bulk_status_and_delete_protect_exam_selections(self):
        ids = [self.create_question().data["id"] for _ in range(2)]
        url = reverse("staff-question-bulk-action")
        for action, active in (("deactivate", False), ("activate", True)):
            response = self.client.post(url, {"action": action, "ids": ids}, format="json")
            self.assertEqual(response.data, {"count": 2})
            self.assertEqual(Question.objects.filter(pk__in=ids, is_active=active).count(), 2)

        question = Question.objects.get(pk=ids[0])
        now = timezone.now()
        exam = Exam.objects.create(title="Draft", category=question.category, duration_minutes=15,
                                  passing_percentage=70, max_attempts=1, starts_at=now,
                                  ends_at=now + timedelta(hours=1))
        selection = ExamQuestion.objects.create(exam=exam, question=question, position=0)
        response = self.client.post(url, {"action": "delete", "ids": ids}, format="json")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(Question.objects.filter(pk__in=ids).count(), 2)
        selection.delete()
        self.assertEqual(self.client.post(url, {"action": "delete", "ids": ids}, format="json").data, {"count": 2})
        self.assertFalse(Question.objects.filter(pk__in=ids).exists())

    def test_bulk_actions_enforce_permissions_and_reject_missing_questions(self):
        question_id = self.create_question().data["id"]
        url = reverse("staff-question-bulk-action")
        response = self.client.post(url, {"action": "deactivate", "ids": [question_id, 2147483647]}, format="json")
        self.assertEqual(response.status_code, 409)
        self.assertTrue(Question.objects.get(pk=question_id).is_active)
        self.client.force_login(self.viewer)
        for action in ("deactivate", "delete"):
            response = self.client.post(url, {"action": action, "ids": [question_id]}, format="json")
            self.assertEqual(response.status_code, 403)

    def test_invalid_question_data(self):
        for data in (
            {"question_type": "single_choice", "options": self.options[:1]},
            {"question_type": "single_choice", "options": [option | {"is_correct": True} for option in self.options]},
            {"question_type": "multiple_select", "options": [option | {"is_correct": False} for option in self.options]},
            {"question_type": "true_false"},
            {"question_type": "descriptive", "options": self.options},
            {"question_type": "programming", "language": "python"},
            {"question_type": "true_false", "correct_boolean": True, "marks": 0},
        ):
            with self.subTest(data=data):
                response = self.client.post(self.list_url, self.base | data, format="json")
                self.assertEqual(response.status_code, 400, response.data)
        self.assertFalse(Question.objects.exists())

    def test_update_and_delete(self):
        item = self.client.post(self.list_url, self.base | {"question_type": "single_choice", "options": self.options}, format="json")
        url = reverse("staff-question-detail", args=[item.data["id"]])
        response = self.client.patch(url, {"options": [{"text": "Incomplete"}]}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(Question.objects.get(pk=item.data["id"]).options.count(), 2)
        response = self.client.patch(url, {"question_type": "true_false", "correct_boolean": True}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["options"], [])
        self.assertTrue(response.data["correct_boolean"])
        self.assertEqual(self.client.delete(url).status_code, 204)
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_filter_search_pagination_and_summary(self):
        for number in range(11):
            self.create_question(text=f"Needle {number}")
        self.create_question(text="Other", category="ACE", is_active=False)
        self.client.post(self.list_url, self.base | {"question_type": "single_choice", "options": self.options}, format="json")
        query = {"category": "EDI", "question_type": "true_false", "search": "NEEDLE", "difficulty": "medium", "is_active": "true"}
        response = self.client.get(self.list_url, query)
        self.assertEqual(response.data["count"], 11)
        self.assertEqual(len(response.data["results"]), 10)
        self.assertNotIn("correct_boolean", response.data["results"][0])
        self.assertEqual(len(self.client.get(self.list_url, query | {"page": 2}).data["results"]), 1)
        summary = self.client.get(reverse("staff-question-summary")).data
        self.assertEqual((summary["total"], summary["active"], summary["inactive"]), (13, 12, 1))
        self.assertEqual(summary["by_category"]["EDI"], 12)

    def test_permissions_and_csrf(self):
        endpoints = [
            (self.list_url, "get"), (self.list_url, "post"),
            (reverse("staff-question-summary"), "get"),
            (reverse("staff-question-template"), "get"),
            (reverse("staff-question-import-csv"), "post"),
        ]
        self.client.logout()
        for url, method in endpoints:
            self.assertEqual(getattr(self.client, method)(url).status_code, 403)
        self.client.force_login(self.candidate)
        for url, method in endpoints:
            self.assertEqual(getattr(self.client, method)(url).status_code, 403)
        self.client.force_login(self.viewer)
        self.assertEqual(self.client.get(self.list_url).status_code, 200)
        self.assertEqual(self.client.post(self.list_url).status_code, 403)
        self.assertEqual(self.client.get(reverse("staff-question-template")).status_code, 403)
        csrf_client = APIClient(enforce_csrf_checks=True)
        csrf_client.force_login(self.staff)
        self.assertEqual(csrf_client.post(self.list_url).status_code, 403)

    def test_csv_template_and_partial_import(self):
        template = self.client.get(reverse("staff-question-template"))
        self.assertEqual(template.status_code, 200)
        headers = next(csv.reader(io.StringIO(template.content.decode())))
        self.assertIn("options", headers)
        content = (
            "text,question_type,category,marks,difficulty,correct_boolean\r\n"
            "Valid question,true_false,DHL,1,easy,false\r\n"
            "Invalid question,true_false,EDI,0,easy,true\r\n"
            "Malformed,true_false\r\n"
        )
        upload = SimpleUploadedFile("questions.csv", content.encode(), content_type="text/csv")
        response = self.client.post(reverse("staff-question-import-csv"), {"file": upload}, format="multipart")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual((response.data["total"], response.data["successful"], response.data["failed"]), (3, 1, 2))
        self.assertEqual([failure["row"] for failure in response.data["failures"]], [3, 4])
        self.assertEqual(Question.objects.get().text, "Valid question")
        malformed = SimpleUploadedFile("malformed.csv", (content + '"unterminated').encode())
        result = self.client.post(reverse("staff-question-import-csv"), {"file": malformed}, format="multipart")
        self.assertEqual(result.status_code, 400)
        self.assertEqual(Question.objects.count(), 1)

    def test_partial_marking(self):
        correct = {1, 2, 3, 4}
        marks = Decimal("10.00")
        self.assertEqual(score_multiple_select([1, 2, 5], correct, marks), Decimal("2.50"))
        self.assertEqual(score_multiple_select([1, 5, 6], correct, marks), Decimal(0))
        self.assertEqual(score_multiple_select([1, 2, 3, 4, 4], correct, marks), marks)
