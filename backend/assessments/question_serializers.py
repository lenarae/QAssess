from decimal import Decimal

from django.core.validators import MinValueValidator
from django.db import transaction
from rest_framework import serializers

from .models import Category, Question, QuestionOption, QuestionTestCase


class QuestionOptionSerializer(serializers.ModelSerializer):
    is_correct = serializers.BooleanField()

    class Meta:
        model = QuestionOption
        fields = ["id", "text", "is_correct"]


class QuestionTestCaseSerializer(serializers.ModelSerializer):
    input_data = serializers.CharField(max_length=8000, allow_blank=True, trim_whitespace=False)
    expected_output = serializers.CharField(max_length=8000, allow_blank=True, trim_whitespace=False)

    class Meta:
        model = QuestionTestCase
        fields = ["id", "input_data", "expected_output"]


class QuestionSummarySerializer(serializers.ModelSerializer):
    category = serializers.SlugRelatedField(slug_field="code", read_only=True)
    is_demo = serializers.BooleanField(read_only=True)

    class Meta:
        model = Question
        fields = ["id", "text", "category", "question_type", "difficulty", "marks", "is_active", "is_demo", "created_at"]


class QuestionSerializer(QuestionSummarySerializer):
    category = serializers.SlugRelatedField(slug_field="code", queryset=Category.objects.all())
    marks = serializers.DecimalField(max_digits=7, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))])
    options = QuestionOptionSerializer(many=True, required=False, max_length=30)
    test_cases = QuestionTestCaseSerializer(many=True, required=False, max_length=30)
    sample_input = serializers.CharField(max_length=8000, allow_blank=True, required=False, trim_whitespace=False)
    sample_output = serializers.CharField(max_length=8000, allow_blank=True, required=False, trim_whitespace=False)

    class Meta(QuestionSummarySerializer.Meta):
        fields = QuestionSummarySerializer.Meta.fields + [
            "explanation", "correct_boolean", "expected_answer", "evaluation_guidelines", "language",
            "input_description", "output_description", "constraints", "sample_input", "sample_output",
            "options", "test_cases", "created_by", "updated_at", "evaluation_mode",
        ]
        read_only_fields = ["created_by", "updated_at"]

    def validate_options(self, options):
        if any(not {"text", "is_correct"} <= option.keys() for option in options):
            raise serializers.ValidationError("Every option requires text and an explicit correctness value.")
        return options

    def validate_test_cases(self, cases):
        if any(not {"input_data", "expected_output"} <= case.keys() for case in cases):
            raise serializers.ValidationError("Every test case requires input and expected output fields.")
        return cases

    def validate(self, attrs):
        current_type = self.instance.question_type if self.instance else None
        question_type = attrs.get("question_type", current_type)
        type_changed = self.instance and question_type != current_type
        programming_fields = (
            "language", "input_description", "output_description", "constraints", "sample_input", "sample_output",
        )
        descriptive_fields = ("expected_answer", "evaluation_guidelines")
        applicable_fields = {
            Question.Type.SINGLE: {"options"},
            Question.Type.MULTIPLE: {"options"},
            Question.Type.BOOLEAN: {"correct_boolean"},
            Question.Type.DESCRIPTIVE: set(descriptive_fields),
            Question.Type.PROGRAMMING: {*programming_fields, "test_cases"},
        }[question_type]
        defaults = dict.fromkeys((*programming_fields, *descriptive_fields), "")
        defaults.update(options=[], test_cases=[], correct_boolean=None)
        errors = {}
        if question_type not in (Question.Type.DESCRIPTIVE, Question.Type.PROGRAMMING):
            if attrs.get("evaluation_mode") == Question.EvaluationMode.MANUAL:
                errors["evaluation_mode"] = "Objective questions must be evaluated automatically."
            elif type_changed:
                attrs["evaluation_mode"] = Question.EvaluationMode.AUTO

        def effective(field):
            if field in attrs:
                return attrs[field]
            if not self.instance or type_changed:
                return defaults[field]
            if field == "options":
                return [{"text": option.text, "is_correct": option.is_correct} for option in self.instance.options.all()]
            if field == "test_cases":
                return [
                    {"input_data": case.input_data, "expected_output": case.expected_output}
                    for case in self.instance.test_cases.all()
                ]
            return getattr(self.instance, field)

        for field, default in defaults.items():
            if field not in applicable_fields:
                if field in attrs and attrs[field] != default:
                    errors[field] = "This field does not apply to the selected question type."
                elif type_changed:
                    attrs[field] = default

        if "options" in applicable_fields:
            options = effective("options")
            correct_count = sum(option["is_correct"] for option in options)
            if len(options) < 2:
                errors["options"] = "Provide at least two options."
            elif len({option["text"].casefold() for option in options}) != len(options):
                errors["options"] = "Option text must be distinct."
            elif question_type == Question.Type.SINGLE and correct_count != 1:
                errors["options"] = "Select exactly one correct option."
            elif correct_count == 0:
                errors["options"] = "Select at least one correct option."
        elif question_type == Question.Type.BOOLEAN and effective("correct_boolean") is None:
            errors["correct_boolean"] = "Choose True or False."
        elif question_type == Question.Type.DESCRIPTIVE and not any(effective(field) for field in descriptive_fields):
            errors["expected_answer"] = "Provide an expected answer or evaluation guidelines."
        elif question_type == Question.Type.PROGRAMMING:
            for field in ("language", "input_description", "output_description", "constraints"):
                if not effective(field):
                    errors[field] = "This field is required for programming questions."
            if not effective("test_cases"):
                errors["test_cases"] = "Provide at least one test case."

        if errors:
            raise serializers.ValidationError(errors)
        return attrs

    @transaction.atomic
    def create(self, validated_data):
        options = validated_data.pop("options", [])
        cases = validated_data.pop("test_cases", [])
        question = super().create(validated_data)
        self.save_children(question, options, cases)
        return question

    @transaction.atomic
    def update(self, instance, validated_data):
        options = validated_data.pop("options", None)
        cases = validated_data.pop("test_cases", None)
        question = super().update(instance, validated_data)
        self.save_children(question, options, cases)
        return question

    @staticmethod
    def save_children(question, options, cases):
        for records, manager, model in (
            (options, question.options, QuestionOption),
            (cases, question.test_cases, QuestionTestCase),
        ):
            if records is not None:
                manager.all().delete()
                manager.bulk_create([model(question=question, **record) for record in records])
