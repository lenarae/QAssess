from datetime import timedelta
from io import BytesIO
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import override_settings
from django.utils import timezone
from openpyxl import load_workbook
from rest_framework.test import APITestCase

from . import test_evaluation
from .delivery_attempts import presentation
from .evaluation_services import update_mark
from .models import ExamAttempt, ReportExport
from .report_exports import build_export, safe_text


@override_settings(SECURE_SSL_REDIRECT=False)
class ReportingTests(APITestCase):
    base = "/api/staff/reporting/"

    @classmethod
    def setUpTestData(cls):
        test_evaluation.EvaluationTests.setUpTestData.__func__(cls)
        users = get_user_model().objects
        cls.reporter = users.create_user("reporter", is_staff=True)
        cls.exporter = users.create_user("exporter", is_staff=True)
        cls.other = users.create_user("other-exporter", is_staff=True)
        view = Permission.objects.get(codename="view_reporting")
        export = Permission.objects.get(codename="export_reporting")
        cls.reporter.user_permissions.add(view)
        cls.nonstaff.user_permissions.add(view, export)
        cls.exporter.user_permissions.add(view, export)
        cls.other.user_permissions.add(view, export)

    def setUp(self):
        self.client.force_login(self.exporter)
        self.final = test_evaluation.EvaluationTests.create_attempt(self)
        from decimal import Decimal
        for question in self.questions[-2:]:
            update_mark(self.final.evaluation.pk, question.pk, self.staff, "finalize", marks=Decimal("1.00"))
        version = self.exam.versions.create(
            number=2, configuration=self.version.configuration | {"title": "Second frozen edition"},
            questions=self.version.questions, total_marks=self.version.total_marks, question_count=self.version.question_count,
        )
        self.pending = test_evaluation.EvaluationTests.create_attempt(self, version=version)
        now = timezone.now()
        ExamAttempt.objects.filter(pk=self.pending.pk).update(submission_reason="deadline", started_at=now - timedelta(days=3))
        ExamAttempt.objects.create(
            exam=self.exam, version=version, candidate=self.candidate, start_key=uuid4(),
            order=presentation(version), deadline=now+timedelta(minutes=5),
        )

    def get(self, path, filters=None):
        response = self.client.get(self.base + path, filters or {})
        self.assertEqual(response.status_code, 200, getattr(response, "data", None))
        return response.data

    def test_overview_categories_date_and_scoped_outcome(self):
        data = self.get("overview/")
        self.assertEqual((data["registered"], data["candidates"], data["published"]), (1, 1, 1))
        self.assertEqual((data["started"], data["submitted"], data["expired"], data["pending"], data["finalized"]), (3, 2, 1, 1, 1))
        self.assertEqual((data["average"], data["pass_rate"], data["completion_rate"]), ("46.43", "0.00", "66.67"))
        self.assertEqual(len(data["categories"]), 5)
        edi = next(row for row in data["categories"] if row["category"] == "EDI")
        self.assertEqual((edi["registered"], edi["finalized"], edi["fail_rate"]), (1, 1, "100.00"))
        self.assertEqual(self.get("overview/", {"category": "ACE"})["started"], 0)
        self.assertEqual(self.get("overview/", {"start": timezone.localdate().isoformat()})["submitted"], 1)
        self.assertEqual(self.get("overview/", {"exam": self.exam.pk, "outcome": "fail"})["finalized"], 1)
        self.assertEqual(self.get("overview/", {"outcome": "pass"})["finalized"], 0)
        self.assertEqual(len(data["trend"]), 1)

    def test_version_reports_candidate_history_and_finalized_detail(self):
        versions = self.get("exams/", {"exam": self.exam.pk})["results"]
        self.assertEqual([(row["version"], row["started"], row["finalized"]) for row in versions], [(2, 2, 0), (1, 1, 1)])
        self.assertEqual(self.get(f"exams/{self.version.pk}/")["exam"]["title"], self.version.configuration["title"])
        history = self.get(f"candidates/{self.candidate.pk}/", {"employee_id": self.candidate.employee_id})
        self.assertEqual(history["candidate"]["email"], self.candidate.email)
        self.assertEqual(history["count"], 3)
        self.assertEqual(self.get("results/")["count"], 1)
        self.assertEqual(self.client.get(f"{self.base}results/{self.pending.pk}/").status_code, 404)
        detail = self.get(f"results/{self.final.pk}/")
        self.assertEqual(len(detail["questions"]), 6)
        self.assertEqual(detail["result"]["percentage"], "46.43")
        self.assertEqual(self.get(f"results/{self.final.pk}/audit/")["count"], 3)

    def test_question_snapshot_correctness_and_reopened_exclusion(self):
        self.questions[0].text = "Changed bank prompt"
        self.questions[0].save(update_fields=["text"])
        rows = self.get("questions/")["results"]
        by_id = {row["question_id"]: row for row in rows}
        self.assertEqual(by_id[self.questions[0].pk]["text"], "Frozen question 0")
        self.assertEqual(by_id[self.questions[0].pk]["correct_rate"], "100.00")
        self.assertEqual(by_id[self.questions[1].pk]["correct_rate"], "0.00")
        self.assertIsNone(by_id[self.questions[-2].pk]["correct_rate"])
        update_mark(self.final.evaluation.pk, self.questions[-2].pk, self.staff, "reopen", reason="Audit")
        self.assertEqual(self.get("results/")["count"], 0)
        self.assertEqual(self.get("questions/")["count"], 0)
        self.assertEqual(self.get("overview/")["pending"], 2)

    def test_exports_and_permissions(self):
        endpoint = self.base + "exports/"
        self.client.force_login(self.nonstaff)
        self.assertEqual(self.client.get(self.base + "overview/").status_code, 403)
        self.client.force_login(self.reporter)
        self.assertEqual(self.client.get(endpoint).status_code, 403)
        self.client.force_login(self.exporter)
        for kind, formats in {
            "candidate": ["csv", "xlsx"], "exam": ["csv", "xlsx", "pdf"], "category": ["csv", "xlsx", "pdf"],
            "question": ["csv", "xlsx"], "evaluation": ["csv", "xlsx"], "result": ["pdf"],
        }.items():
            for file_format in formats:
                with self.subTest(kind=kind, file_format=file_format):
                    filters = {"category": "EDI"}
                    if kind == "result":
                        filters["attempt"] = str(self.final.pk)
                    response = self.client.post(endpoint, {"kind": kind, "file_format": file_format, "filters": filters}, format="json")
                    self.assertEqual(response.status_code, 202, response.data)
                    job = ReportExport.objects.get(pk=response.data["id"])
                    payload = build_export(job)
                    job.payload, job.status = payload, "ready"
                    job.save(update_fields=["payload", "status"])
                    if file_format == "csv":
                        self.assertIn("QAssess", payload.decode("utf-8-sig"))
                        self.assertIn("EDI", payload.decode("utf-8-sig"))
                    elif file_format == "xlsx":
                        workbook = load_workbook(BytesIO(payload), read_only=True)
                        self.assertEqual(workbook["Report"]["A1"].value, "QAssess")
                        workbook.close()
                    else:
                        self.assertTrue(payload.startswith(b"%PDF"))
        url = f"{endpoint}{job.pk}/download/"
        self.assertEqual(self.client.get(url).content, payload)
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(safe_text("  =1+1"), "'  =1+1")
