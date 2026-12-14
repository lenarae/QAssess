from django.db import transaction
from django.db.models import Count
from django.http import HttpResponse
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.pagination import PageNumberPagination
from rest_framework.parsers import MultiPartParser
from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response

from .models import ExamQuestion, Question
from .question_csv import import_questions, sample_csv
from .question_serializers import QuestionSerializer, QuestionSummarySerializer


class QuestionPermission(IsAdminUser):
    def has_permission(self, request, view):
        permission = {
            "create": "add", "import_csv": "add", "template": "add", "update": "change",
            "partial_update": "change", "destroy": "delete",
        }.get(view.action, "view")
        return super().has_permission(request, view) and request.user.has_perm(
            f"assessments.{permission}_question"
        )


class QuestionPagination(PageNumberPagination):
    page_size = 10


class QuestionFilters(serializers.Serializer):
    category = serializers.CharField(max_length=16, required=False)
    question_type = serializers.ChoiceField(choices=Question.Type.choices, required=False)
    difficulty = serializers.ChoiceField(choices=Question.Difficulty.choices, required=False)
    is_active = serializers.BooleanField(required=False)
    is_demo = serializers.BooleanField(required=False)
    search = serializers.CharField(max_length=200, required=False, allow_blank=True)


class BulkQuestionAction(serializers.Serializer):
    action = serializers.ChoiceField(choices=["activate", "deactivate", "delete"])
    ids = serializers.ListField(child=serializers.IntegerField(min_value=1), min_length=1, max_length=100)


@method_decorator(never_cache, name="dispatch")
class QuestionViewSet(viewsets.ModelViewSet):
    queryset = Question.objects.all()
    serializer_class = QuestionSerializer
    permission_classes = [QuestionPermission]
    pagination_class = QuestionPagination

    def get_serializer_class(self):
        return QuestionSummarySerializer if self.action == "list" else QuestionSerializer

    def get_queryset(self):
        queryset = super().get_queryset().select_related("category")
        if self.action in {"update", "partial_update", "destroy"}:
            return queryset.select_for_update(of=("self",))
        if self.action == "retrieve":
            return queryset.prefetch_related("options", "test_cases")
        if self.action != "list":
            return queryset
        filters = QuestionFilters(data=self.request.query_params.dict())
        filters.is_valid(raise_exception=True)
        fields = {"category": "category__code", "search": "text__icontains"}
        return queryset.filter(**{
            fields.get(key, key): value for key, value in filters.validated_data.items()
        })

    def perform_create(self, serializer):
        serializer.save(created_by=self.request.user)

    @transaction.atomic
    def update(self, request, *args, **kwargs):
        return super().update(request, *args, **kwargs)

    @transaction.atomic
    def destroy(self, request, *args, **kwargs):
        return super().destroy(request, *args, **kwargs)

    @action(detail=False, methods=["post"], url_path="bulk-action")
    @transaction.atomic
    def bulk_action(self, request):
        payload = BulkQuestionAction(data=request.data)
        payload.is_valid(raise_exception=True)
        action_name = payload.validated_data["action"]
        permission = "delete" if action_name == "delete" else "change"
        if not request.user.has_perm(f"assessments.{permission}_question"):
            self.permission_denied(request)
        ids = set(payload.validated_data["ids"])
        questions = Question.objects.filter(pk__in=ids)
        locked_ids = list(questions.select_for_update().order_by("pk").values_list("pk", flat=True))
        if len(locked_ids) != len(ids):
            return Response({"detail": "Some selected questions no longer exist. Refresh and try again."}, status=409)
        if action_name == "delete":
            if ExamQuestion.objects.filter(question_id__in=locked_ids).exists():
                return Response({"detail": "Some selected questions belong to an exam. Deselect them or deactivate them instead."}, status=409)
            questions.delete()
        else:
            questions.update(is_active=action_name == "activate", updated_at=timezone.now())
        return Response({"count": len(locked_ids)})

    @action(detail=False, methods=["get"])
    def summary(self, request):
        totals = {"total": 0, "active": 0, "inactive": 0, "by_category": {}, "by_type": {}, "by_difficulty": {}}
        groups = Question.objects.values(
            "category__code", "question_type", "difficulty", "is_active"
        ).annotate(total=Count("id")).order_by()
        for group in groups:
            count = group["total"]
            totals["total"] += count
            totals["active" if group["is_active"] else "inactive"] += count
            for key, field in (("by_category", "category__code"), ("by_type", "question_type"), ("by_difficulty", "difficulty")):
                breakdown = totals[key]
                breakdown[group[field]] = breakdown.get(group[field], 0) + count
        return Response(totals)

    @action(detail=False, methods=["get"], url_path="csv-template")
    def template(self, request):
        response = HttpResponse(sample_csv(), content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = 'attachment; filename="qassess-question-template.csv"'
        return response

    @action(detail=False, methods=["post"], url_path="import", parser_classes=[MultiPartParser])
    def import_csv(self, request):
        file_field = serializers.FileField()
        if "file" not in request.FILES:
            raise serializers.ValidationError({"file": "Choose a CSV file."})
        upload = file_field.run_validation(request.FILES["file"])
        return Response(import_questions(upload, request.user))
