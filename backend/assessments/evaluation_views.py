from decimal import Decimal

from django.db.models import Count, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework import mixins, serializers, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response

from .evaluation_services import Method, Status, update_mark
from .integrity import counted_tab_switches
from .models import EvaluationAuditLog, EvaluationTask, ExamAttempt, ExamResult
from .question_views import QuestionPagination
from config.operations import event


class EvaluationPermission(IsAdminUser):
    def has_permission(self, request, view):
        return super().has_permission(request, view) and request.user.has_perm("assessments.view_evaluationtask")


class QueueFilters(serializers.Serializer):
    search = serializers.CharField(max_length=200, required=False, allow_blank=True)
    status = serializers.ChoiceField(choices=Status.choices, required=False)
    category = serializers.CharField(max_length=16, required=False)


class MarkInput(serializers.Serializer):
    action = serializers.ChoiceField(choices=["save", "finalize", "reopen"])
    marks = serializers.DecimalField(max_digits=7, decimal_places=2, min_value=Decimal(0), required=False)
    comments = serializers.CharField(max_length=8000, required=False, allow_blank=True, default="")
    reason = serializers.CharField(max_length=2000, required=False)

    def validate(self, data):
        if data["action"] == "reopen":
            if not data.get("reason"):
                raise serializers.ValidationError({"reason": "Provide a reason for re-evaluation."})
        elif "marks" not in data:
            raise serializers.ValidationError({"marks": "Enter the marks to award."})
        return data


class ResultSerializer(serializers.ModelSerializer):
    class Meta:
        model = ExamResult
        fields = [
            "revision", "maximum_marks", "automatic_marks", "manual_marks",
            "obtained_marks", "percentage", "passing_threshold", "passed", "finalized_at",
        ]


class AuditSerializer(serializers.ModelSerializer):
    question_id = serializers.IntegerField(source="question.question_id", allow_null=True)
    actor = serializers.SerializerMethodField()

    class Meta:
        model = EvaluationAuditLog
        fields = ["id", "question_id", "actor", "action", "revision", "before", "after", "created_at"]

    def get_actor(self, event):
        return event.after.get("actor_username") or (event.actor.get_username() if event.actor else None)


def queue_row(attempt):
    task = getattr(attempt, "evaluation", None)
    config = attempt.version.configuration
    return {
        "id": attempt.pk, "candidate": attempt.candidate.name, "employee_id": attempt.candidate.employee_id,
        "exam": config["title"], "category": config["category"], "version": attempt.version.number,
        "submitted_at": attempt.submitted_at, "status": task.status if task else Status.PENDING,
        "evaluated_questions": attempt.evaluated_questions, "total_questions": attempt.version.question_count,
    }


def detail_payload(attempt):
    task = getattr(attempt, "evaluation", None)
    revision = task.revision if task else None
    results = list(task.results.all()) if task else []
    result = next((item for item in results if item.revision == revision), None)
    rows = {row.question_id: row for row in task.questions.select_related("evaluator", "execution")} if task else {}
    questions = []
    for snapshot in attempt.version.questions:
        question_id = snapshot["id"]
        row = rows.get(question_id)
        question = {
            "id": question_id, "text": snapshot["text"], "type": snapshot["question_type"],
            "options": snapshot["options"], "correct_boolean": snapshot["correct_boolean"],
            "explanation": snapshot["explanation"], "expected_answer": snapshot["expected_answer"],
            "evaluation_guidelines": snapshot["evaluation_guidelines"], "language": snapshot["language"],
            "test_cases": snapshot["test_cases"], "maximum_marks": snapshot["marks"],
            "answer": attempt.answers.get(str(question_id), {}).get("value"),
            "method": row.method if row else None, "status": row.status if row else Status.PENDING,
            "marks": str(row.awarded_marks) if row and row.awarded_marks is not None else None,
            "comments": row.comments if row else "",
            "evaluator": row.evaluator.username if row and row.evaluator else None,
            "evaluated_at": row.evaluated_at if row else None,
            "finalized_at": row.finalized_at if row else None,
            "automatic_details": row.automatic_details if row else {},
        }
        if row and row.method == Method.PROGRAMMING:
            execution = row.execution
            question["execution"] = {
                "status": execution.status, "test_case_results": execution.test_case_results,
                "passed_cases": execution.passed_cases, "failed_cases": execution.failed_cases,
                "disabled_reason": "No verified isolated runtime is configured. Review the submission and award marks manually.",
            }
        questions.append(question)
    return queue_row(attempt) | {
        "revision": revision, "questions": questions, "integrity_submitted": attempt.submission_reason == "integrity",
        "snapshots": list(attempt.integrity_snapshots.filter(expires_at__gt=timezone.now())
                          .order_by("captured_at").values("id", "captured_at")),
        "tab_switches": sorted(
            ({"left_tab_at": value, "returned_at": None} if isinstance(value, str) else value
             for value in attempt.tab_events.values()), key=lambda event: event["left_tab_at"],
        ),
        "result": ResultSerializer(result).data if result else None,
        "previous_results": ResultSerializer([item for item in results if item.revision != revision], many=True).data,
    }


@method_decorator(never_cache, name="dispatch")
class EvaluationViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    permission_classes = [EvaluationPermission]
    pagination_class = QuestionPagination

    @action(detail=True, url_path=r"snapshots/(?P<snapshot_id>[0-9]+)")
    def snapshot(self, request, pk=None, snapshot_id=None):
        attempt = self.get_object()
        image = get_object_or_404(attempt.integrity_snapshots, pk=snapshot_id, expires_at__gt=timezone.now())
        event("integrity_snapshot_viewed", staff_id=request.user.pk, attempt_id=str(attempt.pk), snapshot_id=image.pk)
        response = HttpResponse(bytes(image.image), content_type="image/jpeg")
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response

    @action(detail=False)
    def live(self, request):
        attempts = ExamAttempt.objects.filter(
            submitted_at__isnull=True, deadline__gt=timezone.now(),
            version__configuration__integrity_policy__live_monitoring=True,
        ).select_related("candidate", "version").defer("answers", "order", "version__questions").order_by("deadline", "pk")
        page = self.paginate_queryset(attempts)
        return self.get_paginated_response([{
            "id": str(attempt.pk), "candidate": attempt.candidate.name,
            "exam": attempt.version.configuration["title"], "deadline": attempt.deadline,
            "events": len(attempt.tab_events), "counted": counted_tab_switches(attempt),
        } for attempt in page])
    lookup_value_regex = "[0-9a-fA-F-]{36}"
    queryset = ExamAttempt.objects.filter(submitted_at__isnull=False)

    def get_queryset(self):
        queryset = super().get_queryset().select_related("candidate", "version", "evaluation").annotate(
            evaluated_questions=Count("evaluation__questions", filter=Q(
                evaluation__questions__status__in=[Status.AUTO_GRADED, Status.COMPLETED],
            )),
        )
        return queryset.order_by("-submitted_at", "-pk")

    def get_object(self):
        pk = serializers.UUIDField().run_validation(self.kwargs["pk"])
        return get_object_or_404(self.get_queryset(), pk=pk)

    def list(self, request, *args, **kwargs):
        filters = QueueFilters(data=request.query_params.dict())
        filters.is_valid(raise_exception=True)
        data = filters.validated_data
        queryset = self.get_queryset().defer("answers", "version__questions", "order")
        if data.get("search"):
            term = data["search"]
            queryset = queryset.filter(
                Q(candidate__name__icontains=term)
                | Q(candidate__employee_id__icontains=term)
                | Q(version__configuration__title__icontains=term)
            )
        if data.get("category"):
            queryset = queryset.filter(version__configuration__category=data["category"])
        if data.get("status") == Status.PENDING:
            queryset = queryset.filter(Q(evaluation__isnull=True) | Q(evaluation__status=Status.PENDING))
        elif data.get("status"):
            queryset = queryset.filter(evaluation__status=data["status"])
        return self.get_paginated_response([queue_row(item) for item in self.paginate_queryset(queryset)])

    def retrieve(self, request, pk=None):
        return Response(detail_payload(self.get_object()))

    @action(detail=False, methods=["get"])
    def summary(self, request):
        return Response(self.queryset.aggregate(
            total=Count("pk"),
            pending=Count("pk", filter=Q(evaluation__isnull=True) | Q(evaluation__status=Status.PENDING)),
            auto_graded=Count("pk", filter=Q(evaluation__status=Status.AUTO_GRADED)),
            awaiting_manual=Count("pk", filter=Q(evaluation__status=Status.AWAITING)),
            in_progress=Count("pk", filter=Q(evaluation__status=Status.IN_PROGRESS)),
            completed=Count("pk", filter=Q(evaluation__status__in=[Status.AUTO_GRADED, Status.COMPLETED])),
        ))

    @action(detail=True, methods=["get"])
    def audit(self, request, pk=None):
        attempt = self.get_object()
        task = getattr(attempt, "evaluation", None)
        if not task:
            return Response({"count": 0, "next": None, "previous": None, "results": []})
        rows = task.audit_logs.select_related("actor", "question")
        return self.get_paginated_response(AuditSerializer(self.paginate_queryset(rows), many=True).data)

    @action(detail=True, methods=["post"], url_path=r"questions/(?P<question_id>[0-9]+)/mark")
    def mark(self, request, pk=None, question_id=None):
        serializer = MarkInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data.copy()
        operation = data.pop("action")
        permission = "reevaluate_evaluation" if operation == "reopen" else "mark_evaluation"
        if not request.user.has_perm(f"assessments.{permission}"):
            raise PermissionDenied()
        attempt = self.get_object()
        task = get_object_or_404(EvaluationTask, attempt=attempt)
        question_id = serializers.IntegerField(min_value=1, max_value=2**63-1).run_validation(question_id)
        update_mark(task.pk, question_id, request.user, operation, **data)
        return Response(detail_payload(self.get_object()))
