from decimal import Decimal

from django.db import transaction
from django.db.models import Sum
from rest_framework import serializers

from .exam_services import (
    MAX_EXAM_QUESTIONS, replace_questions, select_questions, selected_ids, validate_distribution,
)
from .models import Category, Exam, ExamVersion, Question


class ExamListSerializer(serializers.ModelSerializer):
    category = serializers.SlugRelatedField(slug_field="code", read_only=True)
    status = serializers.SerializerMethodField()
    question_count = serializers.SerializerMethodField()
    total_marks = serializers.SerializerMethodField()
    latest_version = serializers.SerializerMethodField()
    candidate_count = serializers.SerializerMethodField()

    class Meta:
        model = Exam
        fields = [
            "id", "title", "category", "duration_minutes", "passing_percentage", "max_attempts",
            "starts_at", "ends_at", "status", "state", "question_count", "total_marks",
            "latest_version", "created_by", "created_at", "updated_at", "access_mode", "candidate_count",
        ]

    def get_status(self, exam):
        return exam.status_at(self.context.get("now"))

    def get_candidate_count(self, exam):
        return getattr(exam, "candidate_count", None) or 0

    def get_latest_version(self, exam):
        if hasattr(exam, "version_number"):
            return exam.version_number
        return exam.versions.values_list("number", flat=True).first()

    def get_question_count(self, exam):
        if hasattr(exam, "draft_count"):
            return exam.draft_count if exam.state == Exam.State.DRAFT else exam.version_count
        if exam.state != Exam.State.DRAFT:
            return exam.versions.values_list("question_count", flat=True).first()
        return exam.selections.count()

    def get_total_marks(self, exam):
        if hasattr(exam, "draft_marks"):
            marks = exam.draft_marks if exam.state == Exam.State.DRAFT else exam.version_marks
        elif exam.state != Exam.State.DRAFT:
            marks = exam.versions.values_list("total_marks", flat=True).first()
        else:
            marks = exam.selections.aggregate(marks=Sum("question__marks"))["marks"]
        return format(marks or Decimal(0), ".2f")


class IntegrityPolicySerializer(serializers.Serializer):
    require_fullscreen = serializers.BooleanField(default=False)
    require_camera = serializers.BooleanField(default=False)
    require_microphone = serializers.BooleanField(default=False)
    live_monitoring = serializers.BooleanField(default=False)
    detect_faces = serializers.BooleanField(default=False)
    detect_audio_activity = serializers.BooleanField(default=False)
    snapshot_interval = serializers.IntegerField(min_value=30, max_value=300, allow_null=True, default=None)
    snapshot_retention_days = serializers.IntegerField(min_value=1, max_value=30, default=7)
    detect_tab_switches = serializers.BooleanField(default=True)
    detect_blur = serializers.BooleanField(default=True)
    submission_threshold = serializers.IntegerField(min_value=1, max_value=20, allow_null=True, default=None)

class ExamSerializer(ExamListSerializer):
    integrity_policy = IntegrityPolicySerializer(required=False)
    category = serializers.SlugRelatedField(slug_field="code", queryset=Category.objects.all())
    duration_minutes = serializers.IntegerField(min_value=1, max_value=2147483647)
    max_attempts = serializers.IntegerField(min_value=1, max_value=2147483647)
    passing_percentage = serializers.DecimalField(max_digits=5, decimal_places=2, min_value=Decimal(0), max_value=Decimal(100))
    distribution = serializers.DictField(child=serializers.IntegerField(min_value=0, max_value=MAX_EXAM_QUESTIONS))
    question_ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1, max_value=9223372036854775807),
        max_length=MAX_EXAM_QUESTIONS, write_only=True,
    )
    selected_questions = serializers.SerializerMethodField()

    class Meta(ExamListSerializer.Meta):
        fields = ExamListSerializer.Meta.fields + [
            "description", "instructions", "randomize_questions", "randomize_options",
            "distribution", "question_ids", "selected_questions", "integrity_policy",
        ]
        read_only_fields = ["state", "created_by", "created_at", "updated_at"]

    def get_selected_questions(self, exam):
        if exam.state != Exam.State.DRAFT:
            questions = exam.versions.values_list("questions", flat=True).first()
            keys = ("id", "text", "question_type", "difficulty", "marks", "category")
            return [{key: question[key] for key in keys} for question in questions]
        return [
            {
                "id": question.pk, "text": question.text, "question_type": question.question_type,
                "difficulty": question.difficulty, "marks": format(question.marks, ".2f"),
                "category": question.category.code, "is_active": question.is_active,
            }
            for selection in exam.selections.select_related("question__category")
            for question in (selection.question,)
        ]

    def validate_distribution(self, value):
        if set(value) - set(Question.Type.values):
            raise serializers.ValidationError("Use only supported question types.")
        return {code: value.get(code, 0) for code in Question.Type.values}

    def validate(self, attrs):
        if "integrity_policy" in attrs:
            existing = self.instance.integrity_policy if self.instance else {}
            policy = existing | attrs["integrity_policy"]
            if (policy.get("detect_faces") or policy.get("snapshot_interval")) and not policy.get("require_camera"):
                raise serializers.ValidationError({"integrity_policy": "Enable the camera check for face detection or snapshots."})
            if policy.get("detect_audio_activity") and not policy.get("require_microphone"):
                raise serializers.ValidationError({"integrity_policy": "Enable the microphone check for audio activity detection."})
            if policy.get("submission_threshold") and not policy.get("detect_tab_switches", True):
                raise serializers.ValidationError({
                    "integrity_policy": "Enable tab switch detection before setting a submission threshold.",
                })
            attrs["integrity_policy"] = policy

        def value(key):
            return attrs[key] if key in attrs else getattr(self.instance, key)

        if value("ends_at") <= value("starts_at"):
            raise serializers.ValidationError({"ends_at": "End time must be later than start time."})
        ids = attrs["question_ids"] if "question_ids" in attrs else selected_ids(self.instance)
        questions = select_questions(ids, value("category"), lock=True)
        validate_distribution(questions, value("distribution"))
        return attrs

    @transaction.atomic
    def create(self, validated_data):
        ids = validated_data.pop("question_ids")
        exam = super().create(validated_data)
        replace_questions(exam, ids)
        return exam

    @transaction.atomic
    def update(self, instance, validated_data):
        ids = validated_data.pop("question_ids", None)
        exam = super().update(instance, validated_data)
        if ids is not None:
            replace_questions(exam, ids)
        return exam


class ExamVersionSerializer(serializers.ModelSerializer):
    class Meta:
        model = ExamVersion
        fields = ["number", "configuration", "total_marks", "question_count", "published_at", "published_by"]
