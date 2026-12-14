from datetime import timedelta

from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response

from .evaluation_views import AuditSerializer, ResultSerializer
from .models import Candidate, ReportExport
from .question_views import QuestionPagination
from .report_exports import FORMATS, PDF_KINDS, TITLES, can_export
from .reporting import (
    ReportFilters, attempt_row, attempt_rows, candidate_population, current_results, dashboard,
    exam_metrics, filtered_attempts, question_groups, question_metrics, versions_for,
)


class ReportingPermission(IsAdminUser):
    def has_permission(self, request, view):
        return super().has_permission(request, view) and request.user.has_perm("assessments.view_reporting")


def result_detail(attempts, attempt_id):
    attempt = get_object_or_404(attempt_rows(attempts, finalized=True), pk=attempt_id)
    task = attempt.evaluation
    result = get_object_or_404(task.results, revision=task.revision)
    snapshots = {question["id"]: question for question in attempt.version.questions}
    questions = [{
        "question_id": row.question_id, "text": snapshots[row.question_id]["text"], "type": row.question_type,
        "method": row.method, "maximum_marks": str(row.maximum_marks), "marks": str(row.awarded_marks),
        "evaluator": row.evaluator.get_username() if row.evaluator else None, "comments": row.comments,
    } for row in task.questions.select_related("evaluator").order_by("id")]
    return {
        "attempt": attempt_row(attempt), "result": ResultSerializer(result).data, "questions": questions,
        "previous_results": ResultSerializer(task.results.exclude(revision=task.revision)[:25], many=True).data,
    }


@method_decorator(never_cache, name="dispatch")
class ReportingViewSet(viewsets.GenericViewSet):
    permission_classes = [ReportingPermission]
    pagination_class = QuestionPagination

    def filters(self):
        serializer = ReportFilters(data=self.request.query_params.dict())
        serializer.is_valid(raise_exception=True)
        return serializer.validated_data

    @action(detail=False, methods=["get"])
    def overview(self, request):
        return Response(dashboard(self.filters()))

    @action(detail=False, methods=["get"])
    def exams(self, request):
        filters = self.filters()
        attempts = filtered_attempts(filters)
        page = self.paginate_queryset(versions_for(filters, attempts))
        return self.get_paginated_response(list(exam_metrics(page, filters, attempts)))

    @action(detail=False, methods=["get"], url_path=r"exams/(?P<version_id>[0-9]+)")
    def exam(self, request, version_id):
        filters = self.filters() | {"version": serializers.IntegerField(min_value=1, max_value=2**63-1).run_validation(version_id)}
        attempts = filtered_attempts(filters)
        version = get_object_or_404(versions_for(filters, attempts), pk=filters["version"])
        page = self.paginate_queryset(attempt_rows(attempts))
        report = self.get_paginated_response([attempt_row(row) for row in page])
        report.data["exam"] = next(exam_metrics([version], filters, attempts))
        return report

    @action(detail=False, methods=["get"])
    def candidates(self, request):
        filters = self.filters()
        rows = candidate_population(filters, filtered_attempts(filters)).select_related("category").order_by("name", "pk")
        page = self.paginate_queryset(rows)
        return self.get_paginated_response([self.candidate_info(candidate) for candidate in page])

    @staticmethod
    def candidate_info(candidate):
        return {"id": candidate.pk, "candidate": candidate.name, "employee_id": candidate.employee_id,
                "email": candidate.email, "category": candidate.category.code}

    @action(detail=False, methods=["get"], url_path=r"candidates/(?P<candidate_id>[0-9]+)")
    def candidate(self, request, candidate_id):
        filters = self.filters() | {"candidate": serializers.IntegerField(min_value=1, max_value=2**63-1).run_validation(candidate_id)}
        candidate = get_object_or_404(Candidate.objects.select_related("category"), pk=filters["candidate"])
        rows = self.paginate_queryset(attempt_rows(filtered_attempts(filters)))
        report = self.get_paginated_response([attempt_row(row) for row in rows])
        report.data["candidate"] = self.candidate_info(candidate)
        return report

    @action(detail=False, methods=["get"])
    def questions(self, request):
        rows = self.paginate_queryset(question_groups(filtered_attempts(self.filters())))
        return self.get_paginated_response(list(question_metrics(rows)))

    @action(detail=False, methods=["get"])
    def results(self, request):
        rows = self.paginate_queryset(attempt_rows(filtered_attempts(self.filters()), finalized=True))
        return self.get_paginated_response([attempt_row(row) for row in rows])

    @action(detail=False, methods=["get"], url_path=r"results/(?P<attempt_id>[0-9a-f-]{36})")
    @transaction.atomic
    def result(self, request, attempt_id):
        from .models import EvaluationTask

        pk = serializers.UUIDField().run_validation(attempt_id)
        get_object_or_404(EvaluationTask.objects.select_for_update(), attempt_id=pk)
        return Response(result_detail(filtered_attempts(self.filters()), pk))

    @action(detail=False, methods=["get"], url_path=r"results/(?P<attempt_id>[0-9a-f-]{36})/audit")
    def audit(self, request, attempt_id):
        pk = serializers.UUIDField().run_validation(attempt_id)
        result = get_object_or_404(current_results(filtered_attempts(self.filters())), task__attempt_id=pk)
        rows = self.paginate_queryset(result.task.audit_logs.select_related("actor", "question"))
        return self.get_paginated_response(AuditSerializer(rows, many=True).data)

    @action(detail=False, methods=["get", "post"])
    def exports(self, request):
        if not can_export(request.user):
            raise PermissionDenied()
        rows = self.owned_exports(request)
        if request.method == "GET":
            return self.get_paginated_response([self.job_info(job) for job in self.paginate_queryset(rows)])
        serializer = ExportRequest(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        if ReportExport.objects.filter(requested_by=request.user, status__in=["queued", "running"]).count() >= 5:
            raise ValidationError({"detail": "Wait for your pending exports before starting another."})
        job = ReportExport.objects.create(
            requested_by=request.user, kind=data["kind"], file_format=data["file_format"],
            filters={key: str(value) if key in {"start", "end", "attempt"} else value for key, value in data["filters"].items()},
        )
        return Response(self.job_info(job), status=202)

    @staticmethod
    def owned_exports(request):
        return ReportExport.objects.filter(
            requested_by=request.user, created_at__gte=timezone.now() - timedelta(hours=24),
        ).defer("payload").order_by("-created_at", "-pk")

    @staticmethod
    def job_info(job):
        return {"id": str(job.pk), "kind": job.kind, "format": job.file_format, "status": job.status,
                "created_at": job.created_at, "filters": job.filters, "error": job.error}

    @action(detail=False, methods=["get"], url_path=r"exports/(?P<job_id>[0-9a-f-]{36})/download")
    def download(self, request, job_id):
        if not can_export(request.user):
            raise PermissionDenied()
        pk = serializers.UUIDField().run_validation(job_id)
        job = get_object_or_404(self.owned_exports(request).defer(None), pk=pk, status="ready")
        response = HttpResponse(bytes(job.payload), content_type=FORMATS[job.file_format])
        response["Content-Disposition"] = f'attachment; filename="qassess-{job.kind}.{job.file_format}"'
        response["X-Content-Type-Options"] = "nosniff"
        return response


class ExportRequest(serializers.Serializer):
    kind = serializers.ChoiceField(choices=list(TITLES))
    file_format = serializers.ChoiceField(choices=list(FORMATS))
    filters = ReportFilters()

    def validate(self, data):
        kind, file_format = data["kind"], data["file_format"]
        if (file_format == "pdf" and kind not in PDF_KINDS) or (kind == "result" and file_format != "pdf"):
            raise ValidationError({"file_format": "This format is unavailable for the selected report."})
        if kind == "result" and "attempt" not in data["filters"]:
            raise ValidationError({"filters": "Choose a finalized attempt for an individual PDF."})
        return data
