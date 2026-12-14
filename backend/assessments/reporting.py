from datetime import date, datetime, time, timedelta
from decimal import Decimal, ROUND_HALF_UP

from django.db.models import Avg, CharField, Count, F, Func, JSONField, Max, Min, OuterRef, Q, Subquery, Value
from django.db.models.functions import Cast, TruncDate
from django.utils import timezone
from rest_framework import serializers

from .models import Candidate, Category, EvaluationTask, Exam, ExamAttempt, ExamInvitation, ExamResult, ExamVersion, QuestionEvaluation


class ReportFilters(serializers.Serializer):
    attempt = serializers.UUIDField(required=False)
    start = serializers.DateField(required=False)
    end = serializers.DateField(required=False)
    category = serializers.ChoiceField(choices=["EDI", "ACE", "API", "Fullstack", "DHL"], required=False)
    exam = serializers.IntegerField(min_value=1, max_value=2**63-1, required=False)
    version = serializers.IntegerField(min_value=1, max_value=2**63-1, required=False)
    candidate = serializers.IntegerField(min_value=1, max_value=2**63-1, required=False)
    employee_id = serializers.CharField(max_length=64, required=False)
    status = serializers.ChoiceField(choices=EvaluationTask.Status.choices, required=False)
    outcome = serializers.ChoiceField(choices=["pass", "fail"], required=False)
    mode = serializers.ChoiceField(choices=Exam.Access.choices, required=False)
    search = serializers.CharField(max_length=200, required=False, allow_blank=True)

    def validate(self, data):
        if data.get("start") and data.get("end") and data["start"] > data["end"]:
            raise serializers.ValidationError({"end": "Choose an end date on or after the start date."})
        if data.get("end") == date.max:
            raise serializers.ValidationError({"end": "Choose an earlier end date."})
        return data


def date_scope(rows, column, filters):
    zone = timezone.get_current_timezone()
    if filters.get("start"):
        rows = rows.filter(**{f"{column}__gte": datetime.combine(filters["start"], time.min, zone)})
    if filters.get("end"):
        upper = datetime.combine(filters["end"] + timedelta(days=1), time.min, zone)
        rows = rows.filter(**{f"{column}__lt": upper})
    return rows


def filtered_attempts(filters):
    rows = ExamAttempt.objects.all()
    fields = {
        "category": "version__configuration__category", "exam": "exam_id", "version": "version_id",
        "candidate": "candidate_id", "employee_id": "candidate__employee_id__iexact", "attempt": "pk",
    }
    rows = date_scope(rows.filter(**{field: filters[key] for key, field in fields.items() if key in filters}), "started_at", filters)
    if filters.get("search"):
        term = filters["search"]
        rows = rows.filter(Q(candidate__name__icontains=term) | Q(candidate__employee_id__icontains=term)
                           | Q(version__configuration__title__icontains=term))
    if filters.get("mode"):
        rows = rows.filter(invitation__isnull=filters["mode"] == Exam.Access.OPEN)
    if filters.get("status") == EvaluationTask.Status.PENDING:
        rows = rows.filter(submitted_at__isnull=False).filter(
            Q(evaluation__isnull=True) | Q(evaluation__status=EvaluationTask.Status.PENDING)
        )
    elif filters.get("status"):
        rows = rows.filter(evaluation__status=filters["status"])
    if filters.get("outcome"):
        matching = current_results(rows).filter(passed=filters["outcome"] == "pass")
        rows = rows.filter(pk__in=Subquery(matching.order_by().values("task__attempt_id")))
    return rows


def current_results(attempts):
    return ExamResult.objects.filter(
        task__attempt_id__in=Subquery(attempts.order_by().values("pk")),
        revision=F("task__revision"),
        task__status__in=[EvaluationTask.Status.COMPLETED, EvaluationTask.Status.AUTO_GRADED],
    )


def candidate_population(filters, attempts):
    rows = Candidate.objects.all()
    if set(filters) & {"start", "end", "exam", "version", "status", "outcome", "mode", "search", "attempt"}:
        return rows.filter(pk__in=Subquery(attempts.order_by().values("candidate_id")))
    if filters.get("category"):
        rows = rows.filter(category__code=filters["category"])
    if filters.get("candidate"):
        rows = rows.filter(pk=filters["candidate"])
    if filters.get("employee_id"):
        rows = rows.filter(employee_id__iexact=filters["employee_id"])
    return rows


def percentage(numerator, denominator):
    return rounded(Decimal(numerator) * 100 / denominator) if denominator else None


def rounded(value):
    return str(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)) if value is not None else None


ATTEMPT_COUNTS = {
    "started": Count("pk"), "candidates": Count("candidate", distinct=True),
    "submitted": Count("pk", filter=Q(submitted_at__isnull=False)),
    "expired": Count("pk", filter=Q(submission_reason="deadline")),
}
RESULT_COUNTS = {
    "finalized": Count("pk"), "passed": Count("pk", filter=Q(passed=True)),
    "average": Avg("percentage"), "highest": Max("percentage"), "lowest": Min("percentage"),
}


def metrics(attempts, results):
    return combine_metrics(attempts.aggregate(**ATTEMPT_COUNTS), results.aggregate(**RESULT_COUNTS))


def combine_metrics(counts, scores):
    return counts | {
        "finalized": scores["finalized"], "pending": counts["submitted"] - scores["finalized"],
        "average": rounded(scores["average"]), "highest": rounded(scores["highest"]), "lowest": rounded(scores["lowest"]),
        "pass_rate": percentage(scores["passed"], scores["finalized"]),
        "fail_rate": percentage(scores["finalized"] - scores["passed"], scores["finalized"]),
        "completion_rate": percentage(counts["submitted"], counts["started"]),
    }


def versions_for(filters, attempts):
    versions = ExamVersion.objects.select_related("exam").defer("questions").order_by("exam_id", "-number")
    fields = {"category": "configuration__category", "exam": "exam_id", "version": "pk", "mode": "configuration__access_mode"}
    versions = versions.filter(**{field: filters[key] for key, field in fields.items() if key in filters})
    if set(filters) & {"candidate", "employee_id", "status", "outcome", "start", "end", "search", "attempt"}:
        versions = versions.filter(pk__in=Subquery(attempts.order_by().values("version_id")))
    return versions


def filtered_invitations(filters, attempts):
    rows = ExamInvitation.objects.all()
    if filters.get("mode") == Exam.Access.OPEN:
        return rows.none()
    rows = date_scope(rows, "created_at", filters)
    if filters.get("candidate"):
        rows = rows.filter(candidate_id=filters["candidate"])
    if filters.get("employee_id"):
        rows = rows.filter(candidate__employee_id__iexact=filters["employee_id"])
    if set(filters) & {"outcome", "status", "search", "attempt"}:
        rows = rows.filter(pk__in=Subquery(attempts.order_by().values("invitation_id")))
    return rows


def exam_metrics(versions, filters, attempts):
    versions = list(versions)
    ids = [version.pk for version in versions]
    attempts = attempts.filter(version_id__in=ids)
    counts = {row["version_id"]: row for row in attempts.order_by().values("version_id").annotate(**ATTEMPT_COUNTS)}
    scores = {row["task__attempt__version_id"]: row for row in current_results(attempts).order_by().values(
        "task__attempt__version_id"
    ).annotate(**RESULT_COUNTS)}
    invites = {row["version_id"]: row["total"] for row in filtered_invitations(filters, attempts).filter(
        version_id__in=ids,
    ).order_by().values("version_id").annotate(total=Count("pk"))}
    for version in versions:
        version_id = version.pk
        yield {
            "id": version.exam_id, "version_id": version_id, "version": version.number,
            "title": version.configuration["title"], "category": version.configuration["category"],
            "mode": version.configuration.get("access_mode"), "invitations": invites.get(version_id, 0),
        } | combine_metrics(
            {key: counts.get(version_id, {}).get(key, 0) for key in ATTEMPT_COUNTS},
            {key: scores.get(version_id, {}).get(key, 0 if key in ("finalized", "passed") else None) for key in RESULT_COUNTS},
        )


def attempt_rows(attempts, *, finalized=False):
    results = current_results(attempts).filter(task__attempt_id=OuterRef("pk"))
    if finalized:
        attempts = attempts.filter(pk__in=Subquery(current_results(attempts).order_by().values("task__attempt_id")))
    fields = ("revision", "obtained_marks", "maximum_marks", "percentage", "passed")
    return attempts.select_related("candidate", "candidate__category", "version", "evaluation").defer(
        "answers", "order", "version__questions",
    ).annotate(**{
        "report_" + key: Subquery(results.order_by().values(key)[:1]) for key in fields
    }).order_by("-started_at", "-pk")


def attempt_row(attempt):
    task = getattr(attempt, "evaluation", None)
    return {
        "id": str(attempt.pk), "candidate_id": attempt.candidate_id, "candidate": attempt.candidate.name,
        "employee_id": attempt.candidate.employee_id, "email": attempt.candidate.email,
        "registered_category": attempt.candidate.category.code, "exam_id": attempt.exam_id,
        "exam": attempt.version.configuration["title"], "version": attempt.version.number, "version_id": attempt.version_id,
        "category": attempt.version.configuration["category"], "mode": Exam.Access.INVITATION if attempt.invitation_id else Exam.Access.OPEN,
        "started_at": attempt.started_at.isoformat(), "submitted_at": attempt.submitted_at.isoformat() if attempt.submitted_at else None,
        "submission_reason": attempt.submission_reason or None,
        "status": task.status if task else EvaluationTask.Status.PENDING if attempt.submitted_at else "started",
        "revision": attempt.report_revision, "obtained_marks": rounded(attempt.report_obtained_marks),
        "maximum_marks": rounded(attempt.report_maximum_marks), "percentage": rounded(attempt.report_percentage),
        "passed": attempt.report_passed,
    }


def category_metrics(filters):
    categories = Category.objects.all()
    if filters.get("category"):
        categories = categories.filter(code=filters["category"])
    for category in categories:
        scope = filters | {"category": category.code}
        attempts = filtered_attempts(scope)
        yield {"category": category.code, "registered": candidate_population(scope, attempts).count()} | metrics(
            attempts, current_results(attempts)
        )


def dashboard(filters):
    attempts = filtered_attempts(filters)
    results = current_results(attempts)
    version_ids = versions_for(filters, attempts).order_by().values("pk")
    latest = ExamVersion.objects.filter(exam_id=OuterRef("pk")).order_by("-number").values("pk")[:1]
    trends = results.annotate(day=TruncDate("task__attempt__started_at")).values("day").annotate(
        score=Avg("percentage"), count=Count("pk"),
    ).order_by("-day")[:366]
    return metrics(attempts, results) | {
        "registered": candidate_population(filters, attempts).count(),
        "published": Exam.objects.annotate(report_version=Subquery(latest)).filter(
            state=Exam.State.PUBLISHED, ends_at__gt=timezone.now(), report_version__in=Subquery(version_ids),
        ).count(),
        "categories": list(category_metrics(filters)),
        "trend": [{"day": row["day"], "average": rounded(row["score"]), "finalized": row["count"]} for row in reversed(list(trends))],
    }


def question_groups(attempts):
    results = current_results(attempts)
    answer = Func(
        F("task__attempt__answers"), Cast("question_id", CharField()), Value("value"),
        function="jsonb_extract_path", output_field=JSONField(),
    )
    rows = QuestionEvaluation.objects.filter(
        task_id__in=Subquery(results.order_by().values("task_id")),
    ).annotate(answer_text=Cast(answer, CharField()))
    answered = Q(answer_text__isnull=False) & ~Q(answer_text__in=["null", "[]", '""'])
    fully_correct = (
        Q(automatic_details__outcome="correct")
        | Q(automatic_details__outcome="partial_marking", automatic_details__incorrect_selections=0,
            automatic_details__correct_selections=F("automatic_details__correct_options"))
    )
    return rows.values("task__attempt__version_id", "question_id", "maximum_marks", "method").annotate(
        responses=Count("pk", filter=answered),
        correct=Count("pk", filter=answered & fully_correct),
        average=Avg("awarded_marks"), evaluated=Count("pk"),
    ).order_by("task__attempt__version_id", "question_id")


def question_metrics(groups):
    groups = list(groups)
    versions = ExamVersion.objects.in_bulk({row["task__attempt__version_id"] for row in groups})
    snapshots = {pk: {question["id"]: question for question in version.questions} for pk, version in versions.items()}
    for row in groups:
        version_id = row["task__attempt__version_id"]
        question = snapshots[version_id][row["question_id"]]
        yield {
            "version_id": version_id, "version": versions[version_id].number, "question_id": row["question_id"],
            "exam": versions[version_id].configuration["title"], "text": question["text"],
            "type": question["question_type"], "category": question["category"], "difficulty": question["difficulty"],
            "method": row["method"], "responses": row["responses"], "evaluated": row["evaluated"],
            "correct_rate": percentage(row["correct"], row["responses"]) if row["method"] == "automatic" else None,
            "average_awarded": rounded(row["average"]), "maximum_marks": rounded(row["maximum_marks"]),
        }
