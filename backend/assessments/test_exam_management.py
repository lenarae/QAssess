from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient, APITestCase

from .models import Category, Exam, ExamVersion, Question, QuestionOption, QuestionTestCase


@override_settings(SECURE_SSL_REDIRECT=False, CSRF_COOKIE_SECURE=False, SESSION_COOKIE_SECURE=False)
class ExamManagementTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.staff = users.create_user(username="exam-author", is_staff=True)
        permissions = Permission.objects.filter(content_type__app_label="assessments", content_type__model="exam")
        cls.staff.user_permissions.add(*permissions)
        cls.candidate = users.create_user(username="exam-candidate")
        cls.candidate.user_permissions.add(*permissions)
        cls.viewer = users.create_user(username="exam-viewer", is_staff=True)
        cls.viewer.user_permissions.add(permissions.get(codename="view_exam"))
        edi = Category.objects.get(code="EDI")
        api = Category.objects.get(code="API")
        cls.choice = Question.objects.create(
            category=edi, text="Original MCQ", question_type="single_choice", difficulty="easy", marks="2.25",
            explanation="Original explanation",
        )
        QuestionOption.objects.create(question=cls.choice, text="Original correct option", is_correct=True)
        QuestionOption.objects.create(question=cls.choice, text="Another option", is_correct=False)
        cls.programming = Question.objects.create(
            category=edi, text="Program", question_type="programming", difficulty="medium", marks="4.50",
            language="python", input_description="One value", output_description="Echo the value", constraints="One line",
            sample_input="example", sample_output="example",
        )
        QuestionTestCase.objects.create(question=cls.programming, input_data="private input", expected_output="private output")
        cls.other = Question.objects.create(
            category=api, text="Another category", question_type="true_false",
            difficulty="easy", marks="1.00", correct_boolean=True,
        )

    def setUp(self):
        self.client.force_login(self.staff)
        self.list_url = reverse("staff-exam-list")
        now = timezone.now()
        self.payload = {
            "title": "Phase 3 exam", "description": "Description", "instructions": "Read the instructions",
            "category": "EDI", "duration_minutes": 60, "passing_percentage": "75.50", "max_attempts": 2,
            "starts_at": now.isoformat(), "ends_at": (now + timedelta(days=1)).isoformat(),
            "randomize_questions": True, "randomize_options": True,
            "question_ids": [self.programming.pk, self.choice.pk],
            "distribution": {"single_choice": 1, "programming": 1},
        }

    def create_exam(self, **overrides):
        response = self.client.post(self.list_url, self.payload | overrides, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        return response.data

    def detail(self, exam_id):
        return reverse("staff-exam-detail", args=[exam_id])

    def action(self, action, exam_id):
        return reverse(f"staff-exam-{action}", args=[exam_id])

    def test_create_select_and_calculate_marks_in_selection_order(self):
        exam = self.create_exam(total_marks="9999")
        self.assertEqual((exam["status"], exam["question_count"], exam["total_marks"]), ("draft", 2, "6.75"))
        self.assertEqual([question["id"] for question in exam["selected_questions"]], self.payload["question_ids"])
        self.assertEqual(exam["created_by"], self.staff.pk)
        self.assertTrue(exam["randomize_questions"])
        self.assertTrue(exam["randomize_options"])
        self.assertNotIn("correct_boolean", exam["selected_questions"][0])

    def test_update_draft_and_delete_eligible_draft(self):
        exam = self.create_exam()
        url = self.detail(exam["id"])
        response = self.client.patch(url, {
            "title": "Updated", "question_ids": [self.choice.pk], "distribution": {"single_choice": 1},
        }, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["title"], "Updated")
        self.assertEqual(response.data["total_marks"], "2.25")
        self.assertEqual(self.client.delete(url).status_code, 204)
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_reject_invalid_selection_distribution_and_limits(self):
        self.programming.is_active = False
        self.programming.save(update_fields=["is_active"])
        valid = {"question_ids": [self.choice.pk], "distribution": {"single_choice": 1}}
        cases = (
            ({"question_ids": [self.other.pk]}, "question_ids"),
            ({"question_ids": [self.choice.pk, self.choice.pk]}, "question_ids"),
            ({"question_ids": [self.programming.pk]}, "question_ids"),
            ({"question_ids": [2**62]}, "question_ids"),
            ({"distribution": {"single_choice": 2}}, "distribution"),
            ({"distribution": {"unsupported": 1}}, "distribution"),
            ({"duration_minutes": 0}, "duration_minutes"),
            ({"passing_percentage": "100.01"}, "passing_percentage"),
            ({"passing_percentage": "-0.01"}, "passing_percentage"),
            ({"max_attempts": 0}, "max_attempts"),
            ({"ends_at": self.payload["starts_at"]}, "ends_at"),
        )
        for change, field in cases:
            with self.subTest(change=change):
                result = self.client.post(self.list_url, self.payload | valid | change, format="json")
                self.assertEqual(result.status_code, 400, result.data)
                self.assertIn(field, result.data)
        self.assertFalse(Exam.objects.exists())
        self.assertEqual(self.create_exam(**valid, passing_percentage="0.00")["passing_percentage"], "0.00")

    def test_empty_expired_and_inactive_drafts_cannot_publish(self):
        empty = self.create_exam(question_ids=[], distribution={})
        response = self.client.post(self.action("publish", empty["id"]))
        self.assertEqual(response.status_code, 400)
        self.assertIn("question_ids", response.data)
        ended = self.create_exam(
            starts_at=(timezone.now() - timedelta(days=2)).isoformat(),
            ends_at=(timezone.now() - timedelta(days=1)).isoformat(),
        )
        response = self.client.post(self.action("publish", ended["id"]))
        self.assertEqual(response.status_code, 400)
        self.assertIn("ends_at", response.data)
        exam = self.create_exam()
        self.programming.is_active = False
        self.programming.save(update_fields=["is_active"])
        self.assertEqual(self.client.post(self.action("publish", exam["id"])).status_code, 400)
        self.assertFalse(ExamVersion.objects.exists())

    def test_publish_captures_redacted_preview_and_full_immutable_version(self):
        exam = self.create_exam()
        exam_id = exam["id"]
        result = self.client.post(self.action("publish", exam_id))
        self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual((result.data["status"], result.data["latest_version"], result.data["total_marks"]), ("published", 1, "6.75"))
        version = ExamVersion.objects.get(exam_id=exam_id)
        self.assertEqual(version.published_by, self.staff)
        self.assertTrue(version.configuration["randomize_options"])
        self.assertEqual(version.questions[0]["test_cases"][0]["expected_output"], "private output")
        self.assertEqual(version.questions[1]["explanation"], "Original explanation")
        self.assertTrue(version.questions[1]["options"][0]["is_correct"])

        self.choice.text = "Changed MCQ"
        self.choice.marks = "9.00"
        self.choice.save(update_fields=["text", "marks"])
        self.choice.options.first().delete()
        self.programming.delete()
        version.refresh_from_db()
        preview = self.client.get(self.action("preview", exam_id)).data
        self.assertEqual(preview["total_marks"], "6.75")
        self.assertEqual(preview["questions"][1]["text"], "Original MCQ")
        self.assertEqual(preview["questions"][1]["options"][0], {"text": "Original correct option"})
        self.assertNotIn("test_cases", preview["questions"][0])
        self.assertNotIn("explanation", preview["questions"][1])
        self.assertEqual(self.client.get(self.detail(exam_id)).data["question_count"], 2)
        self.assertEqual(self.client.patch(self.detail(exam_id), {"title": "Blocked"}, format="json").status_code, 409)
        self.assertEqual(self.client.post(self.action("publish", exam_id)).status_code, 409)

    def test_unpublish_reopen_republish_keeps_versions_and_disallows_deletion(self):
        exam_id = self.create_exam()["id"]
        self.assertEqual(self.client.post(self.action("publish", exam_id)).status_code, 200)
        self.assertEqual(self.client.post(self.action("unpublish", exam_id)).data["status"], "unpublished")
        self.assertEqual(self.client.patch(self.detail(exam_id), {"title": "Blocked"}, format="json").status_code, 409)
        self.assertEqual(self.client.post(self.action("reopen", exam_id)).data["status"], "draft")
        self.assertEqual(self.client.delete(self.detail(exam_id)).status_code, 409)
        self.choice.marks = "3.25"
        self.choice.save(update_fields=["marks"])
        self.assertEqual(self.client.patch(self.detail(exam_id), {"title": "Second edition"}, format="json").status_code, 200)
        republished = self.client.post(self.action("publish", exam_id))
        self.assertEqual((republished.data["latest_version"], republished.data["total_marks"]), (2, "7.75"))
        versions = self.client.get(self.action("versions", exam_id)).data["results"]
        self.assertEqual([version["number"] for version in versions], [2, 1])
        history = self.client.get(self.action("preview", exam_id), {"version": 1}).data
        self.assertEqual(history["configuration"]["title"], self.payload["title"])
        self.assertEqual(history["total_marks"], "6.75")

    def test_duplicate_uses_available_questions_and_has_no_publication_history(self):
        exam_id = self.create_exam()["id"]
        self.assertEqual(self.client.post(self.action("publish", exam_id)).status_code, 200)
        self.choice.delete()
        response = self.client.post(self.action("duplicate", exam_id))
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["status"], "draft")
        self.assertIsNone(response.data["latest_version"])
        self.assertEqual(response.data["omitted_question_count"], 1)
        self.assertEqual(response.data["question_count"], 1)
        self.assertEqual(response.data["distribution"]["programming"], 1)

    def test_expiry_summary_filters_and_pagination(self):
        exam = self.create_exam()
        self.assertEqual(self.client.post(self.action("publish", exam["id"])).status_code, 200)
        for index in range(11):
            self.create_exam(title=f"Draft search {index}")
        response = self.client.get(self.list_url, {"search": "draft SEARCH", "category": "EDI", "status": "draft"})
        self.assertEqual(response.data["count"], 11)
        self.assertEqual(len(response.data["results"]), 10)
        self.assertEqual(response.data["results"][0]["title"], "Draft search 10")
        second = self.client.get(self.list_url, {"search": "draft SEARCH", "category": "EDI", "status": "draft", "page": 2})
        self.assertEqual([item["title"] for item in second.data["results"]], ["Draft search 0"])
        with patch("assessments.exam_views.timezone.now", return_value=timezone.now() + timedelta(days=2)):
            expired = self.client.get(self.list_url, {"status": "expired"}).data["results"]
            self.assertEqual(len(expired), 1)
            self.assertEqual((expired[0]["status"], expired[0]["state"]), ("expired", "published"))
            self.assertEqual(self.client.get(reverse("staff-exam-summary")).data["expired"], 1)
        self.assertEqual(Exam.objects.get(pk=exam["id"]).state, Exam.State.PUBLISHED)

    def test_denies_anonymous_candidates_unauthorized_staff_and_missing_csrf(self):
        exam_id = self.create_exam()["id"]
        urls = [
            (self.list_url, "get"), (self.list_url, "post"),
            (self.detail(exam_id), "get"), (self.detail(exam_id), "delete"),
            (self.action("versions", exam_id), "get"), (self.action("preview", exam_id), "get"),
            (self.action("publish", exam_id), "post"), (self.action("duplicate", exam_id), "post"),
        ]
        for user in (None, self.candidate):
            self.client.logout()
            if user:
                self.client.force_login(user)
            for url, method in urls:
                self.assertEqual(getattr(self.client, method)(url).status_code, 403)
        self.client.force_login(self.viewer)
        self.assertEqual(self.client.get(self.list_url).status_code, 200)
        self.assertEqual(self.client.post(self.action("publish", exam_id)).status_code, 403)
        enforcing = APIClient(enforce_csrf_checks=True)
        enforcing.force_login(self.staff)
        self.assertEqual(enforcing.post(self.action("publish", exam_id)).status_code, 403)
