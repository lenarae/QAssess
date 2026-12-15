from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from .delivery_security import DeliveryConflict
from .descriptive_grading import configured_provider
from .models import EvaluationAuditLog, EvaluationTask, ExamAttempt, ExamResult, ProgrammingExecution, Question, QuestionEvaluation
from .question_scoring import score_multiple_select

CENT = Decimal("0.01")
ZERO = Decimal("0.00")
Status = EvaluationTask.Status
Method = QuestionEvaluation.Method


def round_marks(value):
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def objective_marks(question, value, maximum):
    if value is None or (isinstance(value, list) and not value):
        return ZERO, {"outcome": "unanswered"}
    if question["question_type"] == Question.Type.BOOLEAN:
        correct = type(value) is bool and value is question["correct_boolean"]
        return (maximum if correct else ZERO), {"outcome": "correct" if correct else "incorrect"}
    options = {item["id"] for item in question["options"]}
    if not isinstance(value, list) or any(type(item) is not int or item not in options for item in value):
        return ZERO, {"outcome": "invalid_option"}
    correct_ids = {item["id"] for item in question["options"] if item["is_correct"]}
    selected = set(value)
    if question["question_type"] == Question.Type.SINGLE:
        correct = len(value) == 1 and selected == correct_ids
        return (maximum if correct else ZERO), {"outcome": "correct" if correct else "incorrect"}
    marks = round_marks(score_multiple_select(selected, correct_ids, maximum))
    return min(maximum, marks), {
        "outcome": "partial_marking", "correct_selections": len(selected & correct_ids),
        "incorrect_selections": len(selected - correct_ids), "correct_options": len(correct_ids),
    }


def refresh_result(task):
    rows = list(task.questions.all())
    manual = [row for row in rows if row.method != Method.AUTOMATIC]
    if any(row.status != Status.COMPLETED for row in manual):
        task.status = (
            Status.IN_PROGRESS if any(row.awarded_marks is not None for row in manual) else Status.AWAITING
        )
    else:
        automatic_marks = sum((row.awarded_marks for row in rows if row.method == Method.AUTOMATIC), ZERO)
        manual_marks = sum((row.awarded_marks for row in manual), ZERO)
        maximum = sum((row.maximum_marks for row in rows), ZERO)
        obtained = automatic_marks + manual_marks
        threshold = Decimal(str(task.attempt.version.configuration["passing_percentage"]))
        ExamResult.objects.get_or_create(task=task, revision=task.revision, defaults={
            "maximum_marks": maximum, "automatic_marks": automatic_marks, "manual_marks": manual_marks,
            "obtained_marks": obtained, "percentage": round_marks(obtained * 100 / maximum) if maximum else ZERO,
            "passing_threshold": threshold, "passed": bool(maximum and obtained * 100 >= threshold * maximum),
        })
        task.status = Status.COMPLETED if manual else Status.AUTO_GRADED
    task.save(update_fields=["status", "updated_at"])


@transaction.atomic
def grade_attempt(attempt_id):
    attempt = ExamAttempt.objects.select_for_update(of=("self",)).select_related("version").get(pk=attempt_id)
    if not attempt.submitted_at:
        return None
    task, created = EvaluationTask.objects.get_or_create(attempt=attempt)
    if not created:
        return task
    now = timezone.now()
    rows = []
    descriptive_provider = configured_provider(require_key=False)
    for question in attempt.version.questions:
        kind = question["question_type"]
        maximum = Decimal(question["marks"])
        value = attempt.answers.get(str(question["id"]), {}).get("value")
        row = QuestionEvaluation(task=task, question_id=question["id"], question_type=kind, maximum_marks=maximum)
        if kind in (Question.Type.SINGLE, Question.Type.MULTIPLE, Question.Type.BOOLEAN):
            row.method, row.status = Method.AUTOMATIC, Status.AUTO_GRADED
            row.awarded_marks, row.automatic_details = objective_marks(question, value, maximum)
            row.evaluated_at = row.finalized_at = now
        else:
            mode = question.get("evaluation_mode")
            if kind == Question.Type.PROGRAMMING and mode != Question.EvaluationMode.MANUAL:
                row.method = Method.PROGRAMMING
            else:
                row.method = Method.MANUAL
            if (
                kind == Question.Type.DESCRIPTIVE and mode == Question.EvaluationMode.AUTO
                and descriptive_provider and isinstance(value, str) and value.strip()
            ):
                row.automatic_details = {"job": "queued", "attempts": 0, "available_at": int(now.timestamp())}
            elif mode == Question.EvaluationMode.AUTO:
                row.automatic_details = {"fallback_reason": "automatic_grading_unavailable"}
            row.status = Status.AWAITING
        rows.append(row)
    rows = QuestionEvaluation.objects.bulk_create(rows)
    ProgrammingExecution.objects.bulk_create([
        ProgrammingExecution(evaluation=row) for row in rows if row.method == Method.PROGRAMMING
    ])
    refresh_result(task)
    EvaluationAuditLog.objects.create(
        task=task, action="automatic_grading", revision=task.revision, after={"status": task.status},
    )
    return task


def marking_snapshot(row):
    return {
        "marks": str(row.awarded_marks) if row.awarded_marks is not None else None,
        "comments": row.comments, "status": row.status, "evaluator": row.evaluator_id,
        "evaluated_at": row.evaluated_at.isoformat() if row.evaluated_at else None,
        "finalized_at": row.finalized_at.isoformat() if row.finalized_at else None,
    }


@transaction.atomic
def update_mark(task_id, question_id, actor, action, *, marks=None, comments="", reason=""):
    task = EvaluationTask.objects.select_for_update(of=("self",)).select_related("attempt__version").get(pk=task_id)
    row = task.questions.filter(question_id=question_id).first()
    if not row or row.method == Method.AUTOMATIC:
        raise ValidationError({"question": "Choose a question that requires manual evaluation."})
    before = marking_snapshot(row)
    if action == "reopen":
        if row.status != Status.COMPLETED:
            raise DeliveryConflict("Only a finalized question can be reopened.")
        if task.results.filter(revision=task.revision).exists():
            task.revision += 1
            task.save(update_fields=["revision"])
        row.status = Status.IN_PROGRESS
        row.finalized_at = None
    else:
        if row.status == Status.COMPLETED:
            if action == "finalize" and row.awarded_marks == marks and row.comments == comments:
                return task
            raise DeliveryConflict("Reopen this evaluation before changing finalized marks.")
        if not ZERO <= marks <= row.maximum_marks:
            raise ValidationError({"marks": "Enter marks between zero and the published question maximum."})
        if row.automatic_details.get("job") == "queued":
            row.automatic_details = {"fallback_reason": "staff_marking_started"}
        now = timezone.now()
        row.awarded_marks = marks
        row.comments = comments
        row.evaluator = actor
        row.evaluated_at = now
        row.status = Status.COMPLETED if action == "finalize" else Status.IN_PROGRESS
        row.finalized_at = now if action == "finalize" else None
    row.save()
    after = marking_snapshot(row)
    after["actor_username"] = actor.get_username()
    if reason:
        after["reason"] = reason
    EvaluationAuditLog.objects.create(
        task=task, question=row, actor=actor, action=action, revision=task.revision, before=before, after=after,
    )
    refresh_result(task)
    return task
