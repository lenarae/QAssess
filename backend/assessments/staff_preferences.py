from secrets import token_urlsafe
from uuid import uuid4

from cryptography.fernet import InvalidToken
from django.contrib.auth import get_user_model, update_session_auth_hash
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import PermissionDenied, Throttled, ValidationError
from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response

from config.operations import bucket

from .models import CandidateChallenge, Category, ExamAttempt, StaffMFA, StaffPreference
from .staff_mfa import VERIFIED, audit, digest, encryption, match_totp


class ProfileInput(serializers.Serializer):
    first_name = serializers.CharField(max_length=150, allow_blank=True)
    last_name = serializers.CharField(max_length=150, allow_blank=True)
    email = serializers.EmailField(allow_blank=True)
    departments = serializers.SlugRelatedField(
        slug_field="code", queryset=Category.objects.all(), many=True,
    )
    evaluation_alerts = serializers.BooleanField()
    invitation_alerts = serializers.BooleanField()


def preferences_for(user):
    return StaffPreference.objects.filter(user=user).first() or StaffPreference(user=user)


def profile_payload(user, preferences):
    return {
        "username": user.get_username(), "first_name": user.first_name, "last_name": user.last_name,
        "email": user.email,
        "departments": list(preferences.departments.values_list("code", flat=True)) if preferences.pk else [],
        "evaluation_alerts": preferences.evaluation_alerts, "invitation_alerts": preferences.invitation_alerts,
        "mfa_enabled": StaffMFA.objects.filter(user=user).exclude(encrypted_seed="").exists(),
    }


@never_cache
@api_view(["GET", "PATCH"])
@permission_classes([IsAdminUser])
@transaction.atomic
def profile(request):
    user = request.user
    if request.method == "PATCH":
        user = get_user_model().objects.select_for_update().get(pk=user.pk)
        serializer = ProfileInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        for field in ("first_name", "last_name", "email"):
            setattr(user, field, data[field])
        user.save(update_fields=["first_name", "last_name", "email"])
        preferences, _ = StaffPreference.objects.update_or_create(
            user=user, defaults={field: data[field] for field in ("evaluation_alerts", "invitation_alerts")},
        )
        preferences.departments.set(data["departments"])
    else:
        preferences = preferences_for(user)
    return Response(profile_payload(user, preferences))


class CredentialInput(serializers.Serializer):
    current_password = serializers.CharField(max_length=4096, trim_whitespace=False, write_only=True)
    new_password = serializers.CharField(max_length=4096, trim_whitespace=False, write_only=True, required=False)
    code = serializers.RegexField(r"\A[0-9]{6}\Z", required=False, write_only=True)


@never_cache
@api_view(["POST"])
@permission_classes([IsAdminUser])
@transaction.atomic
def credentials(request):
    serializer = CredentialInput(data=request.data)
    serializer.is_valid(raise_exception=True)
    data = serializer.validated_data
    if not bucket("staff-settings-credentials", str(request.user.pk), 300, 8):
        raise Throttled(wait=300)
    user = get_user_model().objects.select_for_update().get(pk=request.user.pk)
    if not user.check_password(data["current_password"]):
        raise ValidationError({"detail": "Current password is incorrect."})
    mfa = StaffMFA.objects.select_for_update().filter(user=user).exclude(encrypted_seed="").first()
    if mfa:
        try:
            seed = encryption().decrypt(mfa.encrypted_seed.encode()).decode()
        except (ValueError, InvalidToken):
            raise ValidationError({"detail": "Contact the operator for MFA recovery."}) from None
        step = match_totp(seed, data.get("code", ""), mfa.last_step)
        if step is None:
            raise ValidationError({"detail": "Enter a fresh authenticator code."})
        mfa.last_step = step
    if "new_password" in data:
        try:
            validate_password(data["new_password"], user)
        except DjangoValidationError as exc:
            raise ValidationError({"detail": " ".join(exc.messages)}) from exc
        user.set_password(data["new_password"])
        user.save(update_fields=["password"])
        if mfa:
            mfa.save(update_fields=["last_step"])
        update_session_auth_hash(request, user)
        audit(user.pk, "password_changed")
        return Response({"detail": "Password changed."})
    if not mfa:
        raise ValidationError({"detail": "Enroll in MFA before replacing recovery codes."})
    codes = [token_urlsafe(18) for _ in range(10)]
    mfa.recovery_digests = [digest(code) for code in codes]
    mfa.generation = uuid4()
    mfa.save(update_fields=["recovery_digests", "generation", "last_step"])
    request.session.cycle_key()
    request.session[VERIFIED] = str(mfa.generation)
    audit(user.pk, "recovery_replaced")
    return Response({"recovery_codes": codes})


@never_cache
@api_view(["GET"])
@permission_classes([IsAdminUser])
def alerts(request):
    user = request.user
    preferences = preferences_for(user)
    departments = list(preferences.departments.values_list("code", flat=True)) if preferences.pk else []
    items = []
    if preferences.evaluation_alerts and user.has_perm("assessments.view_evaluationtask"):
        attempts = ExamAttempt.objects.filter(submitted_at__isnull=False).filter(
            Q(evaluation__isnull=True) | Q(evaluation__status__in=["pending", "awaiting_manual", "in_progress"]),
        )
        if departments:
            attempts = attempts.filter(version__configuration__category__in=departments)
        items.append({"label": "Attempts awaiting evaluation", "count": attempts.count(), "href": "/admin/evaluations/"})
    if preferences.invitation_alerts and user.has_perm("assessments.change_examinvitation"):
        challenges = CandidateChallenge.objects.filter(
            expires_at__gt=timezone.now(), consumed_at__isnull=True, failures__lt=5, invitation__isnull=False,
        )
        if departments:
            challenges = challenges.filter(identity__category__in=departments)
        items.append({"label": "Invitation verification requests", "count": challenges.count(), "href": "/admin/invitations/"})
    return Response(items)


class CategoryInput(serializers.Serializer):
    code = serializers.RegexField(r"\A[A-Z0-9][A-Z0-9_-]*\Z", max_length=16, required=False)
    label = serializers.CharField(max_length=100)


@never_cache
@api_view(["POST", "PATCH"])
@permission_classes([IsAdminUser])
def change_category(request, pk=None):
    creating = request.method == "POST"
    if creating != (pk is None):
        return Response(status=405)
    if not request.user.has_perm("assessments.add_category" if creating else "assessments.change_category"):
        raise PermissionDenied()
    payload = CategoryInput(data=request.data)
    payload.is_valid(raise_exception=True)
    if creating:
        code = payload.validated_data.get("code")
        if not code or Category.objects.filter(code__iexact=code).exists():
            raise ValidationError({"code": "Enter a unique category code."})
        try:
            category = Category.objects.create(code=code, label=payload.validated_data["label"])
        except IntegrityError as error:
            raise ValidationError({"code": "This category code already exists."}) from error
    else:
        category = get_object_or_404(Category, pk=pk)
        category.label = payload.validated_data["label"]
        category.save(update_fields=["label"])
    return Response({"id": category.pk, "code": category.code, "label": category.label}, status=201 if creating else 200)
