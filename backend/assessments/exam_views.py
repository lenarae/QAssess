from decimal import Decimal

from django.db import transaction
from django.db.models import Count, OuterRef, Q, Subquery, Sum
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework import serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound
from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response

from .exam_serializers import ExamListSerializer, ExamSerializer, ExamVersionSerializer
from .exam_services import (
    ExamConflict, distribution_for, exam_configuration, publish_exam, replace_questions, require_state, selected_ids,
)
from .models import Exam, ExamAttempt, ExamVersion, Question
from .question_serializers import QuestionSerializer
from .question_views import QuestionPagination


class ExamPermission(IsAdminUser):
    def has_permission(self, request, view):
        permission = {
            "create": "add", "duplicate": "add", "destroy": "delete", "update": "change",
            "partial_update": "change", "publish": "change", "unpublish": "change", "reopen": "change",
        }.get(view.action, "view")
        if not super().has_permission(request, view) or not request.user.has_perm(f"assessments.{permission}_exam"):
            return False
        return view.action != "duplicate" or request.user.has_perm("assessments.view_exam")


class ExamFilters(serializers.Serializer):
    category = serializers.CharField(max_length=16, required=False)
    status = serializers.ChoiceField(choices=[*Exam.State.values, "expired"], required=False)
    search = serializers.CharField(max_length=200, required=False, allow_blank=True)


def status_filter(status_value, now):
    if status_value == "expired":
        return Q(state=Exam.State.PUBLISHED, ends_at__lte=now)
    if status_value == Exam.State.PUBLISHED:
        return Q(state=Exam.State.PUBLISHED, ends_at__gt=now)
    return Q(state=status_value)


def preview_question(data):
    fields = (
        "id", "text", "question_type", "category", "difficulty", "marks", "language",
        "input_description", "output_description", "constraints", "sample_input", "sample_output",
    )
    result = {key: data[key] for key in fields}
    result["options"] = [{"text": option["text"]} for option in data["options"]]
    return result


@method_decorator(never_cache, name="dispatch")
class ExamViewSet(viewsets.ModelViewSet):
    queryset = Exam.objects.all()
    serializer_class = ExamSerializer
    permission_classes = [ExamPermission]
    pagination_class = QuestionPagination

    def initial(self, request, *args, **kwargs):
        self.now = timezone.now()
        super().initial(request, *args, **kwargs)

    def get_serializer_context(self):
        return super().get_serializer_context() | {"now": self.now}

    def get_serializer_class(self):
        return ExamListSerializer if self.action == "list" else ExamSerializer

    def get_queryset(self):
        queryset = super().get_queryset().select_related("category")
        if self.action in {"update", "partial_update", "destroy", "unpublish", "reopen", "duplicate"}:
            return queryset.select_for_update(of=("self",))
        if self.action != "list":
            return queryset
        filters = ExamFilters(data=self.request.query_params.dict())
        filters.is_valid(raise_exception=True)
        criteria = filters.validated_data
        if self.request.query_params.get("default_departments") == "1":
            preferences = getattr(self.request.user, "staffpreference", None)
            departments = list(preferences.departments.values_list("pk", flat=True)) if preferences else []
            if departments:
                queryset = queryset.filter(category_id__in=departments)
        if "category" in criteria:
            queryset = queryset.filter(category__code=criteria["category"])
        if criteria.get("search"):
            term = criteria["search"]
            queryset = queryset.filter(Q(title__icontains=term) | Q(description__icontains=term))
        if "status" in criteria:
            queryset = queryset.filter(status_filter(criteria["status"], self.now))
        if self.request.query_params.get("recent_runs") == "1":
            queryset = queryset.filter(Q(state=Exam.State.DRAFT) | status_filter(Exam.State.PUBLISHED, self.now))
        latest = ExamVersion.objects.filter(exam_id=OuterRef("pk")).order_by("-number")
        candidate_counts = ExamAttempt.objects.filter(exam_id=OuterRef("pk")).order_by().values("exam_id").annotate(
            total=Count("candidate", distinct=True),
        ).values("total")
        return queryset.annotate(
            draft_count=Count("selections"), draft_marks=Sum("selections__question__marks"),
            version_number=Subquery(latest.values("number")[:1]),
            version_count=Subquery(latest.values("question_count")[:1]),
            version_marks=Subquery(latest.values("total_marks")[:1]),
            candidate_count=Subquery(candidate_counts[:1]),
        ).order_by("-created_at", "-id")

    @transaction.atomic
    def create(self, request, *args, **kwargs):
        return super().create(request, *args, **kwargs)

    def perform_create(self, serializer):
        serializer.save(created_by=self.request.user)

    @transaction.atomic
    def update(self, request, *args, **kwargs):
        return super().update(request, *args, **kwargs)

    def get_object(self):
        exam = super().get_object()
        if self.action in {"update", "partial_update"}:
            require_state(exam, Exam.State.DRAFT)
        return exam

    @transaction.atomic
    def destroy(self, request, *args, **kwargs):
        return super().destroy(request, *args, **kwargs)

    def perform_destroy(self, exam):
        require_state(exam, Exam.State.DRAFT)
        if exam.versions.exists():
            raise ExamConflict("An exam with publication history cannot be deleted.")
        exam.delete()

    @action(detail=False, methods=["get"])
    def summary(self, request):
        return Response(Exam.objects.aggregate(
            total=Count("pk"),
            **{value: Count("pk", filter=status_filter(value, self.now)) for value in [*Exam.State.values, "expired"]},
        ))

    @action(detail=True, methods=["post"])
    def publish(self, request, pk=None):
        exam = publish_exam(self.get_object(), request.user)
        return Response(self.get_serializer(exam).data)

    @action(detail=True, methods=["post"])
    @transaction.atomic
    def unpublish(self, request, pk=None):
        exam = self.get_object()
        require_state(exam, Exam.State.PUBLISHED)
        exam.state = Exam.State.UNPUBLISHED
        exam.save(update_fields=["state", "updated_at"])
        return Response(self.get_serializer(exam).data)

    @action(detail=True, methods=["post"])
    @transaction.atomic
    def reopen(self, request, pk=None):
        exam = self.get_object()
        require_state(exam, Exam.State.UNPUBLISHED)
        exam.state = Exam.State.DRAFT
        exam.save(update_fields=["state", "updated_at"])
        return Response(self.get_serializer(exam).data)

    @action(detail=True, methods=["post"])
    @transaction.atomic
    def duplicate(self, request, pk=None):
        exam = self.get_object()
        if exam.state == Exam.State.DRAFT:
            ids = selected_ids(exam)
        else:
            ids = [question["id"] for question in exam.versions.first().questions]
        available = {
            question.pk: question for question in Question.objects.select_for_update().filter(
                pk__in=ids, category_id=exam.category_id, is_active=True,
            ).order_by("pk")
        }
        questions = [available[pk] for pk in ids if pk in available]
        configuration = exam_configuration(exam)
        serializer = self.get_serializer(data=configuration | {
            "title": f"Copy of {exam.title}"[:200], "distribution": distribution_for(questions),
            "question_ids": [question.pk for question in questions],
        })
        serializer.is_valid(raise_exception=True)
        copy = serializer.save(created_by=request.user)
        return Response(self.get_serializer(copy).data | {
            "omitted_question_count": len(ids) - len(questions),
        }, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["get"])
    def versions(self, request, pk=None):
        versions = self.get_object().versions.defer("questions")
        page = self.paginate_queryset(versions)
        return self.get_paginated_response(ExamVersionSerializer(page, many=True).data)

    @action(detail=True, methods=["get"])
    def preview(self, request, pk=None):
        exam = self.get_object()
        requested = request.query_params.get("version")
        version = None
        if requested is not None:
            number = serializers.IntegerField(min_value=1, max_value=2147483647).run_validation(requested)
            version = exam.versions.filter(number=number).first()
            if version is None:
                raise NotFound("This published version does not exist.")
        elif exam.state != Exam.State.DRAFT:
            version = exam.versions.first()
        if version:
            configuration, questions = version.configuration, version.questions
        else:
            configuration = exam_configuration(exam)
            selections = exam.selections.select_related("question__category").prefetch_related(
                "question__options", "question__test_cases",
            )
            questions = QuestionSerializer([selection.question for selection in selections], many=True).data
        return Response({
            "configuration": configuration,
            "version": version.number if version else None,
            "total_marks": (
                format(version.total_marks, ".2f") if version else format(sum(
                    (Decimal(question["marks"]) for question in questions), Decimal(0),
                ), ".2f")
            ),
            "questions": [preview_question(question) for question in questions],
        })
