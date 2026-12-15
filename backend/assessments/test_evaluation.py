from datetime import timedelta
from decimal import Decimal
from uuid import uuid4
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient, APITestCase

from .delivery_attempts import finish_attempt, presentation
from .descriptive_jobs import process_one
from .evaluation_services import grade_attempt, objective_marks
from .question_serializers import QuestionSerializer
from .exam_services import distribution_for, publish_exam, replace_questions
from .models import (
    Candidate, Category, EvaluationAuditLog, EvaluationTask, Exam, ExamAttempt, ExamResult,
    ProgrammingExecution, Question, QuestionEvaluation, QuestionOption, QuestionTestCase,
)


@override_settings(SECURE_SSL_REDIRECT=False, SESSION_COOKIE_SECURE=False, CSRF_COOKIE_SECURE=False)
class EvaluationTests(APITestCase):
    url = "/api/staff/evaluations/"

    @classmethod
    def setUpTestData(cls):
        category = Category.objects.get(code="EDI")
        users = get_user_model().objects
        cls.staff = users.create_user("grader", is_staff=True)
        cls.viewer = users.create_user("evaluation-viewer", is_staff=True)
        cls.nonstaff = users.create_user("evaluation-candidate")
        view = Permission.objects.get(codename="view_evaluationtask")
        mark = Permission.objects.get(codename="mark_evaluation")
        reopen = Permission.objects.get(codename="reevaluate_evaluation")
        cls.staff.user_permissions.add(view, mark)
        cls.viewer.user_permissions.add(view)
        cls.nonstaff.user_permissions.add(view, mark, reopen)
        cls.candidate = Candidate.objects.create(
            name="Evaluate Candidate", employee_id="EVAL-001", email="evaluate@example.org", category=category,
        )
        specs = [
            (Question.Type.SINGLE, "2.00"), (Question.Type.SINGLE, "2.00"),
            (Question.Type.MULTIPLE, "3.00"), (Question.Type.BOOLEAN, "1.00"),
            (Question.Type.DESCRIPTIVE, "4.00"), (Question.Type.PROGRAMMING, "2.00"),
        ]
        cls.questions = []
        cls.answers = {}
        for index, (kind, marks) in enumerate(specs):
            question = Question.objects.create(
                category=category, question_type=kind, text=f"Frozen question {index}", marks=marks, difficulty="medium",
                correct_boolean=False if kind == Question.Type.BOOLEAN else None,
                expected_answer="Frozen expected answer" if kind == Question.Type.DESCRIPTIVE else "",
                evaluation_guidelines="Frozen rubric" if kind == Question.Type.DESCRIPTIVE else "",
                language="python" if kind == Question.Type.PROGRAMMING else "",
                input_description="Input" if kind == Question.Type.PROGRAMMING else "",
                output_description="Output" if kind == Question.Type.PROGRAMMING else "",
                constraints="Bounded" if kind == Question.Type.PROGRAMMING else "",
            )
            if kind in (Question.Type.SINGLE, Question.Type.MULTIPLE):
                right = QuestionOption.objects.create(question=question, text="Frozen correct", is_correct=True)
                wrong = QuestionOption.objects.create(question=question, text="Frozen wrong")
                if kind == Question.Type.MULTIPLE:
                    QuestionOption.objects.create(question=question, text="Another correct", is_correct=True)
                value = [right.pk] if index != 1 else [wrong.pk]
            elif kind == Question.Type.BOOLEAN:
                value = False
            else:
                value = "Submitted response"
                if kind == Question.Type.PROGRAMMING:
                    QuestionTestCase.objects.create(question=question, input_data="private input", expected_output="private output")
            cls.questions.append(question)
            cls.answers[str(question.pk)] = {"value": value, "review": False, "revision": 1}
        now = timezone.now()
        cls.exam = Exam.objects.create(
            title="Frozen evaluation exam", category=category, duration_minutes=30,
            passing_percentage="50.00", max_attempts=2, starts_at=now-timedelta(minutes=1),
            ends_at=now+timedelta(hours=1), distribution=distribution_for(cls.questions),
        )
        replace_questions(cls.exam, [question.pk for question in cls.questions])
        publish_exam(cls.exam, cls.staff)
        cls.version = cls.exam.versions.first()

    def setUp(self):
        self.client.force_login(self.staff)

    def create_attempt(self, *, answers=None, submitted=True, version=None):
        version = version or self.version
        now = timezone.now()
        attempt = ExamAttempt.objects.create(
            exam=self.exam, candidate=self.candidate, version=version, start_key=uuid4(),
            order=presentation(version), answers=self.answers if answers is None else answers,
            deadline=now+timedelta(minutes=5),
        )
        if submitted:
            finish_attempt(attempt, now, "manual")
        return attempt

    def mark(self, attempt, question, action, **fields):
        return self.client.post(f"{self.url}{attempt.pk}/questions/{question.pk}/mark/", {"action": action} | fields, format="json")

    def test_objective_grading_snapshot_and_idempotency(self):
        self.questions[0].options.update(is_correct=False)
        self.questions[0].text = "Changed live question"
        self.questions[0].save(update_fields=["text"])
        attempt = self.create_attempt()
        task = grade_attempt(attempt.pk)
        self.assertEqual(task.status, EvaluationTask.Status.AWAITING)
        detail = self.client.get(f"{self.url}{attempt.pk}/").data
        self.assertEqual(detail["questions"][0]["text"], "Frozen question 0")
        self.assertEqual([row["marks"] for row in detail["questions"]], ["2.00", "0.00", "1.50", "1.00", None, None])
        self.assertFalse(detail["result"])
        self.assertEqual(QuestionEvaluation.objects.count(), 6)
        self.assertEqual(EvaluationAuditLog.objects.count(), 1)
        self.assertEqual(ExamResult.objects.count(), 0)
        self.assertEqual(ProgrammingExecution.objects.get().status, "disabled")
        self.assertEqual(
            detail["questions"][-2]["automatic_details"]["fallback_reason"],
            "automatic_grading_unavailable",
        )
        programming = detail["questions"][-1]
        self.assertEqual(programming["test_cases"][0]["expected_output"], "private output")
        self.assertEqual(programming["answer"], "Submitted response")
        self.assertEqual(ExamAttempt.objects.get(pk=attempt.pk).answers, self.answers)

    def test_evaluation_mode_is_frozen_and_manual_programming_skips_execution(self):
        question = self.questions[-1]
        self.exam.state = Exam.State.DRAFT
        self.exam.save(update_fields=["state"])
        question.evaluation_mode = Question.EvaluationMode.MANUAL
        question.save(update_fields=["evaluation_mode"])
        version = publish_exam(self.exam, self.staff).versions.first()
        question.evaluation_mode = Question.EvaluationMode.AUTO
        question.save(update_fields=["evaluation_mode"])

        attempt = self.create_attempt(version=version)
        task = grade_attempt(attempt.pk)
        row = task.questions.get(question_id=question.pk)
        self.assertEqual(row.method, QuestionEvaluation.Method.MANUAL)
        self.assertIsNone(row.awarded_marks)
        self.assertFalse(ProgrammingExecution.objects.filter(evaluation=row).exists())
        self.assertEqual(version.questions[-1]["evaluation_mode"], "manual")
        self.assertNotIn("evaluation_mode", str(presentation(version)))

    @patch.dict("os.environ", {"DESCRIPTIVE_GRADING_PROVIDER": "openai", "DESCRIPTIVE_GRADING_MODEL": "test-model"})
    def test_descriptive_proposal_is_audited_and_requires_staff_finalization(self):
        attempt = self.create_attempt()
        provider = Mock()
        provider.propose.return_value = {"awarded_marks": "3.00", "model": "test-model"}
        process_one(provider)
        process_one(provider)
        task = grade_attempt(attempt.pk)
        row = task.questions.get(question_id=self.questions[-2].pk)
        self.assertEqual(row.automatic_details["proposal"]["awarded_marks"], "3.00")
        self.assertIsNone(row.awarded_marks)
        self.assertFalse(task.results.exists())
        self.assertEqual(task.audit_logs.filter(action="ai_grading_proposed").count(), 1)
        provider.propose.assert_called_once()
        rubric, answer, maximum = provider.propose.call_args.args
        self.assertEqual(rubric["evaluation_guidelines"], "Frozen rubric")
        self.assertEqual(answer, "Submitted response")
        self.assertEqual(maximum, Decimal("4.00"))
        self.assertNotIn("employee_id", rubric)

    def test_objective_question_rejects_manual_mode(self):
        serializer = QuestionSerializer(
            self.questions[0], data={"evaluation_mode": "manual"}, partial=True,
        )
        self.assertFalse(serializer.is_valid())
        self.assertIn("evaluation_mode", serializer.errors)

    def test_partial_marking_floor_cap_invalid_ids_and_unanswered(self):
        question = self.version.questions[2]
        correct = [option["id"] for option in question["options"] if option["is_correct"]]
        wrong = next(option["id"] for option in question["options"] if not option["is_correct"])
        max_marks = Decimal("3.00")
        for choice, earned, reason in (
            ([wrong], "0.00", "partial_marking"), ([correct[0], correct[0]], "1.50", "partial_marking"),
            (correct + [correct[0]], "3.00", "partial_marking"), ([999999], "0.00", "invalid_option"),
            ([], "0.00", "unanswered"),
        ):
            with self.subTest(choice=choice):
                score, details = objective_marks(question, choice, max_marks)
                self.assertEqual(score, Decimal(earned))
                self.assertEqual(details["outcome"], reason)
        attempt = self.create_attempt(answers={})
        self.assertEqual(attempt.evaluation.questions.filter(awarded_marks=0, method="automatic").count(), 4)

    def test_manual_validation_progress_finalize_boundary_and_audit(self):
        attempt = self.create_attempt()
        descriptive, programming = self.questions[-2:]
        self.assertEqual(self.mark(attempt, descriptive, "save", marks="-0.01").status_code, 400)
        self.assertEqual(self.mark(attempt, descriptive, "save", marks="4.01").status_code, 400)
        saved = self.mark(attempt, descriptive, "save", marks="2.00", comments="Draft comment")
        self.assertEqual(saved.status_code, 200, saved.data)
        self.assertEqual(saved.data["status"], EvaluationTask.Status.IN_PROGRESS)
        self.assertIsNone(saved.data["result"])
        finalized = self.mark(attempt, descriptive, "finalize", marks="2.50", comments="Awarded")
        self.assertEqual(finalized.status_code, 200, finalized.data)
        self.assertIsNone(finalized.data["result"])
        complete = self.mark(attempt, programming, "finalize", marks="0.00", comments="Manual programming mark")
        self.assertEqual(complete.status_code, 200, complete.data)
        self.assertEqual(complete.data["status"], EvaluationTask.Status.COMPLETED)
        result = complete.data["result"]
        self.assertEqual((result["maximum_marks"], result["automatic_marks"], result["manual_marks"]), ("14.00", "4.50", "2.50"))
        self.assertEqual((result["obtained_marks"], result["percentage"], result["passing_threshold"], result["passed"]), ("7.00", "50.00", "50.00", True))
        self.assertEqual(self.mark(attempt, programming, "finalize", marks="0.00", comments="Manual programming mark").status_code, 200)
        audit = self.client.get(f"{self.url}{attempt.pk}/audit/").data["results"]
        self.assertEqual(len(audit), 4)
        self.assertEqual(audit[1]["before"]["marks"], "2.00")
        self.assertEqual(audit[1]["after"]["marks"], "2.50")
        self.assertEqual(audit[1]["actor"], self.staff.username)
        self.assertEqual(audit[1]["after"]["actor_username"], self.staff.username)
        self.assertEqual(self.mark(attempt, descriptive, "save", marks="3").status_code, 409)

    def test_re_evaluation_preserves_previous_result_and_requires_permission(self):
        attempt = self.create_attempt()
        descriptive, programming = self.questions[-2:]
        self.mark(attempt, descriptive, "finalize", marks="2.50")
        self.mark(attempt, programming, "finalize", marks="0")
        self.assertEqual(self.mark(attempt, descriptive, "reopen", reason="Review requested").status_code, 403)
        self.staff.user_permissions.add(Permission.objects.get(codename="reevaluate_evaluation"))
        self.client.force_login(get_user_model().objects.get(pk=self.staff.pk))
        reopened = self.mark(attempt, descriptive, "reopen", reason="Review requested")
        self.assertEqual(reopened.status_code, 200, reopened.data)
        self.assertIsNone(reopened.data["result"])
        self.assertEqual(reopened.data["previous_results"][0]["percentage"], "50.00")
        revised = self.mark(attempt, descriptive, "finalize", marks="2.49")
        self.assertEqual(revised.data["result"]["revision"], 2)
        self.assertEqual(revised.data["result"]["percentage"], "49.93")
        self.assertFalse(revised.data["result"]["passed"])
        self.assertEqual(ExamResult.objects.count(), 2)
        self.assertTrue(ExamResult.objects.get(revision=1).passed)

    def test_permissions_candidate_payload_and_invalid_option_rejection(self):
        attempt = self.create_attempt(submitted=False)
        candidate_client = APIClient()
        session = candidate_client.session
        session["candidate_delivery"] = {
            "candidate": self.candidate.pk, "invitation": None, "category": "EDI",
            "expires": (timezone.now()+timedelta(minutes=10)).timestamp(),
        }
        session.save()
        endpoint = f"/api/delivery/attempts/{attempt.pk}/"
        invalid = {str(self.questions[0].pk): {"value": [999999], "review": False, "revision": 2}}
        self.assertEqual(candidate_client.patch(endpoint, {"answers": invalid}, format="json").status_code, 400)
        submitted = candidate_client.post(endpoint, {}, format="json").data
        self.assertTrue(submitted["submitted"])
        self.assertFalse({"questions", "score", "result", "passed", "answers"}.intersection(submitted))
        self.assertEqual(candidate_client.get(self.url).status_code, 403)
        self.client.force_login(self.nonstaff)
        self.assertEqual(self.client.get(f"{self.url}{attempt.pk}/").status_code, 403)
        self.client.force_login(self.viewer)
        self.assertEqual(self.client.get(self.url).status_code, 200)
        self.assertEqual(self.mark(attempt, self.questions[-2], "save", marks="1").status_code, 403)
        self.assertEqual(self.client.post(f"{self.url}{attempt.pk}/execute/", {}, format="json").status_code, 404)

    def test_expiry_backfill_summary_and_auto_only_result(self):
        objective_version = self.exam.versions.create(
            number=2, configuration=self.version.configuration, questions=self.version.questions[:4],
            total_marks="8.00", question_count=4,
        )
        attempt = self.create_attempt(submitted=False, version=objective_version)
        now = timezone.now()
        ExamAttempt.objects.filter(pk=attempt.pk).update(deadline=now-timedelta(seconds=1))
        call_command("expire_exam_attempts")
        attempt.refresh_from_db()
        self.assertEqual(attempt.submission_reason, "deadline")
        self.assertEqual(attempt.evaluation.status, EvaluationTask.Status.AUTO_GRADED)
        self.assertEqual(attempt.evaluation.results.get().percentage, Decimal("56.25"))

        legacy = self.create_attempt(submitted=False)
        ExamAttempt.objects.filter(pk=legacy.pk).update(submitted_at=now, submission_reason="manual")
        self.assertEqual(self.client.get(self.url + "summary/").data["pending"], 1)
        call_command("expire_exam_attempts")
        summary = self.client.get(self.url + "summary/").data
        self.assertEqual((summary["pending"], summary["auto_graded"], summary["completed"], summary["awaiting_manual"]), (0, 1, 1, 1))
        filtered = self.client.get(self.url, {"search": "EVAL-001", "category": "EDI", "status": "awaiting_manual"})
        self.assertEqual(filtered.data["count"], 1)

    def test_c_source_stays_inert_and_private_during_manual_grading(self):
        source_question = self.questions[-1]
        serializer = QuestionSerializer(instance=source_question, data={"language": "c"}, partial=True)
        self.assertTrue(serializer.is_valid(), serializer.errors)
        serializer.save()
        self.exam.state = Exam.State.DRAFT
        self.exam.save(update_fields=["state"])
        self.exam = publish_exam(self.exam, self.staff)
        version = self.exam.versions.first()
        self.assertEqual(self.version.questions[-1]["language"], "python")
        self.assertEqual(version.questions[-1]["language"], "c")

        attempt = self.create_attempt(version=version, submitted=False)
        candidate = APIClient()
        session = candidate.session
        session["candidate_delivery"] = {
            "candidate": self.candidate.pk, "invitation": None, "category": "EDI",
            "expires": (timezone.now() + timedelta(minutes=10)).timestamp(),
        }
        session.save()
        endpoint = f"/api/delivery/attempts/{attempt.pk}/"
        source = "int main(void) { for (;;) {} }"
        active_question = candidate.get(endpoint).data["questions"][-1]
        self.assertEqual(active_question["language"], "c")
        self.assertNotIn("test_cases", active_question)
        self.assertEqual(candidate.post(endpoint + "execute/", {}, format="json").status_code, 404)
        response = candidate.post(endpoint, {
            "answers": {str(source_question.pk): {"value": source, "revision": 2, "review": False}},
        }, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertTrue(response.data["submitted"])
        self.assertFalse({"answers", "questions", "execution", "marks", "result"} & response.data.keys())

        detail_url = f"{self.url}{attempt.pk}/"
        self.assertEqual(candidate.get(detail_url).status_code, 403)
        self.assertEqual(self.client.post(detail_url + "execute/", {}, format="json").status_code, 404)
        row = self.client.get(detail_url).data["questions"][-1]
        self.assertEqual(row["answer"], source)
        self.assertEqual(row["execution"]["status"], "disabled")
        self.assertEqual(row["execution"]["test_case_results"], [])
        self.assertEqual(row["status"], EvaluationTask.Status.AWAITING)
        self.assertEqual(self.mark(attempt, source_question, "finalize", marks="1.00").status_code, 200)
        self.assertEqual(ProgrammingExecution.objects.get(evaluation__task__attempt=attempt).status, "disabled")

    def test_disabled_execution_rejects_outcomes_even_on_direct_write(self):
        attempt = self.create_attempt()
        rows = ProgrammingExecution.objects.filter(evaluation__task__attempt=attempt)
        for fields in (
            {"status": "queued"}, {"passed_cases": 1}, {"failed_cases": 1},
            {"test_case_results": [{"status": "accepted"}]},
        ):
            with self.subTest(fields=fields), self.assertRaises(IntegrityError), transaction.atomic():
                rows.update(**fields)
        self.assertEqual(rows.values_list("status", "passed_cases", "failed_cases", "test_case_results").get(),
                         ("disabled", 0, 0, []))
