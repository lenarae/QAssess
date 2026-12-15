from collections import Counter
from decimal import Decimal

from django.db import transaction
from django.db.models import prefetch_related_objects
from django.utils import timezone
from rest_framework.exceptions import APIException, ValidationError

from .models import Exam, ExamQuestion, Question
from .question_serializers import QuestionSerializer

MAX_EXAM_QUESTIONS = 250


class ExamConflict(APIException):
    status_code = 409
    default_detail = "The exam is not in the required state."


def distribution_for(questions):
    counts = Counter(question.question_type for question in questions)
    return {code: counts[code] for code in Question.Type.values}


def selected_ids(exam):
    return list(exam.selections.values_list("question_id", flat=True))


def select_questions(ids, category, *, lock=False):
    queryset = Question.objects.filter(pk__in=ids).order_by("pk")
    if lock:
        queryset = queryset.select_for_update()
    questions = {question.pk: question for question in queryset}
    if len(questions) != len(ids):
        raise ValidationError({"question_ids": "Select distinct questions that still exist in the Question Bank."})
    if any(question.category_id != category.pk or not question.is_active for question in questions.values()):
        raise ValidationError({"question_ids": "Every selected question must be active and belong to the exam category."})
    return [questions[pk] for pk in ids]


def validate_distribution(questions, distribution):
    if distribution != distribution_for(questions):
        raise ValidationError({"distribution": "The configured counts must match the selected questions by type."})


def replace_questions(exam, ids):
    exam.selections.all().delete()
    ExamQuestion.objects.bulk_create([
        ExamQuestion(exam=exam, question_id=pk, position=position) for position, pk in enumerate(ids)
    ])


def exam_configuration(exam):
    return {
        "title": exam.title, "description": exam.description, "instructions": exam.instructions,
        "category": exam.category.code, "duration_minutes": exam.duration_minutes,
        "passing_percentage": str(exam.passing_percentage), "max_attempts": exam.max_attempts,
        "starts_at": exam.starts_at.isoformat(), "ends_at": exam.ends_at.isoformat(),
        "randomize_questions": exam.randomize_questions, "randomize_options": exam.randomize_options,
        "distribution": exam.distribution,
        "access_mode": exam.access_mode,
        "integrity_policy": exam.integrity_policy,
    }


def require_state(exam, *states):
    if exam.state not in states:
        raise ExamConflict("This action is unavailable for the exam's current publication state.")


@transaction.atomic
def publish_exam(exam, user):
    # All transitions lock the exam row before deriving the next version.
    exam = Exam.objects.select_for_update().get(pk=exam.pk)
    require_state(exam, Exam.State.DRAFT)
    if exam.ends_at <= timezone.now():
        raise ValidationError({"ends_at": "The exam must end in the future before it can be published."})
    questions = select_questions(selected_ids(exam), exam.category, lock=True)
    if not questions:
        raise ValidationError({"question_ids": "Select at least one question before publishing."})
    validate_distribution(questions, exam.distribution)
    prefetch_related_objects(questions, "category", "options", "test_cases")
    for question in questions:
        if question.question_type not in Question.Type.values:
            raise ValidationError({"question_ids": f"Question {question.pk} has an unsupported type."})
        try:
            QuestionSerializer(instance=question).validate({})
        except ValidationError as error:
            raise ValidationError({"question_ids": {str(question.pk): error.detail}}) from error
    latest = exam.versions.first()
    exam.versions.create(
        number=latest.number + 1 if latest else 1,
        configuration=exam_configuration(exam),
        questions=list(QuestionSerializer(questions, many=True).data),
        total_marks=sum((question.marks for question in questions), Decimal(0)),
        question_count=len(questions),
        published_by=user,
    )
    exam.state = Exam.State.PUBLISHED
    exam.save(update_fields=["state", "updated_at"])
    return exam
