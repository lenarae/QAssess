from rest_framework import serializers

from .models import Category


class CategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = Category
        fields = ["code", "label", "default_passing_score", "is_archived"]


class CandidateRegistrationSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=150)
    employee_id = serializers.CharField(max_length=64)
    email = serializers.EmailField(max_length=254)
    category = serializers.SlugRelatedField(
        slug_field="code",
        queryset=Category.objects.all(),
    )

    def validate_employee_id(self, value):
        normalized = value.upper()
        if len(normalized) > 64:
            raise serializers.ValidationError("Employee ID must be at most 64 characters.")
        return normalized

    def validate_email(self, value):
        normalized = value.lower()
        if len(normalized) > 254:
            raise serializers.ValidationError("Email must be at most 254 characters.")
        return normalized
