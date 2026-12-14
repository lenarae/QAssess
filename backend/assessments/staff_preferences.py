from base64 import b64decode, b64encode
from binascii import Error as Base64Error
from decimal import Decimal
from io import BytesIO
from datetime import timedelta
from secrets import token_urlsafe
from uuid import uuid4

from cryptography.fernet import InvalidToken
from django.conf import settings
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
from PIL import Image, ImageOps, UnidentifiedImageError

from config.operations import bucket

from .models import CandidateChallenge, Category, ExamAttempt, ExamInvitation, StaffMFA, StaffPreference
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
    submission_alerts = serializers.BooleanField()
    digest_alerts = serializers.BooleanField()
    expiry_alerts = serializers.BooleanField()
    integrity_alerts = serializers.BooleanField()
    bio = serializers.CharField(max_length=500, allow_blank=True)
    employee_id = serializers.CharField(max_length=64, allow_blank=True)
    theme = serializers.ChoiceField(choices=["light", "dark"])
    avatar = serializers.CharField(max_length=1_400_000, allow_blank=True)

    def validate_avatar(self, value):
        if not value:
            return ""
        try:
            with Image.open(BytesIO(b64decode(value, validate=True)), formats=("PNG", "JPEG", "WEBP")) as image:
                if image.width * image.height > 4_000_000:
                    raise ValueError("Image too large")
                image = ImageOps.exif_transpose(image)
                image.thumbnail((160, 160))
                output = BytesIO()
                image.convert("RGB").save(output, format="JPEG", quality=85)
        except (Base64Error, ValueError, UnidentifiedImageError, OSError, Image.DecompressionBombError):
            raise serializers.ValidationError("Choose a PNG, JPEG or WebP image up to 1 MB and four megapixels.") from None
        return b64encode(output.getvalue()).decode("ascii")


def preferences_for(user):
    return StaffPreference.objects.filter(user=user).first() or StaffPreference(user=user)


def profile_payload(user, preferences):
    return {
        "username": user.get_username(), "first_name": user.first_name, "last_name": user.last_name,
        "email": user.email,
        "departments": list(preferences.departments.values_list("code", flat=True)) if preferences.pk else [],
        "evaluation_alerts": preferences.evaluation_alerts, "invitation_alerts": preferences.invitation_alerts,
        "submission_alerts": preferences.submission_alerts, "digest_alerts": preferences.digest_alerts,
        "expiry_alerts": preferences.expiry_alerts, "integrity_alerts": preferences.integrity_alerts,
        "theme": preferences.theme, "bio": preferences.bio, "employee_id": preferences.employee_id,
        "avatar": avatar_url(preferences),
        "role": "Super administrator" if user.is_superuser else "Staff",
        "mfa_enabled": StaffMFA.objects.filter(user=user).exclude(encrypted_seed="").exists(),
        "mfa_required": settings.QASSESS_MFA_REQUIRED,
    }


def avatar_url(preferences):
    return f"data:image/jpeg;base64,{preferences.avatar}" if preferences.avatar else ""


@never_cache
@api_view(["GET", "PATCH"])
@permission_classes([IsAdminUser])
@transaction.atomic
def profile(request):
    user = request.user
    if request.method == "PATCH":
        user = get_user_model().objects.select_for_update().get(pk=user.pk)
        serializer = ProfileInput(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        departments = data.pop("departments", None)
        if "employee_id" in data and not user.is_superuser:
            raise PermissionDenied()
        profile_fields = {field: data.pop(field) for field in ("first_name", "last_name", "email") if field in data}
        if profile_fields:
            for field, value in profile_fields.items():
                setattr(user, field, value)
            user.save(update_fields=profile_fields)
        preferences, _ = StaffPreference.objects.update_or_create(user=user, defaults=data)
        if departments is not None:
            preferences.departments.set(departments)
    else:
        preferences = preferences_for(user)
    return Response(profile_payload(user, preferences))


class CredentialInput(serializers.Serializer):
    current_password = serializers.CharField(max_length=4096, trim_whitespace=False, write_only=True)
    new_password = serializers.CharField(max_length=4096, trim_whitespace=False, write_only=True, required=False)
    code = serializers.RegexField(r"\A[0-9]{6}\Z", required=False, write_only=True)
    disable_mfa = serializers.BooleanField(required=False)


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
    if data.get("disable_mfa"):
        if settings.QASSESS_MFA_REQUIRED or not mfa:
            raise PermissionDenied("This account's MFA cannot be turned off here.")
        mfa.delete()
        user.set_password(data["current_password"])
        user.save(update_fields=["password"])
        update_session_auth_hash(request, user)
        request.session.pop(VERIFIED, None)
        audit(user.pk, "mfa_disabled")
        return Response({"detail": "Two-factor authentication turned off.", "mfa_enabled": False})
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
    now = timezone.now()
    if preferences.submission_alerts and user.has_perm("assessments.view_evaluationtask"):
        submissions = ExamAttempt.objects.filter(submitted_at__gte=now - timedelta(days=1))
        if departments:
            submissions = submissions.filter(version__configuration__category__in=departments)
        items.append({"label": "Submissions in the last 24 hours", "count": submissions.count(), "href": "/admin/evaluations/"})
    if preferences.expiry_alerts and user.has_perm("assessments.view_examinvitation"):
        invites = ExamInvitation.objects.filter(
            expires_at__gt=now, expires_at__lte=now + timedelta(days=1),
            revoked_at__isnull=True, completed_at__isnull=True,
        )
        if departments:
            invites = invites.filter(version__configuration__category__in=departments)
        items.append({"label": "Invitations expiring in the next 24 hours", "count": invites.count(), "href": "/admin/invitations/"})
    return Response(items)


class CategoryInput(serializers.Serializer):
    code = serializers.RegexField(r"\A[A-Z0-9][A-Z0-9_-]*\Z", max_length=16, required=False)
    label = serializers.CharField(max_length=100)
    default_passing_score = serializers.DecimalField(max_digits=5, decimal_places=2, min_value=Decimal("0"),
                                                     max_value=Decimal("100"), required=False)
    is_archived = serializers.BooleanField(required=False)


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
    values = dict(payload.validated_data)
    code = values.pop("code", None)
    if creating:
        if not code or Category.objects.filter(code__iexact=code).exists():
            raise ValidationError({"code": "Enter a unique category code."})
        try:
            category = Category.objects.create(code=code, **values)
        except IntegrityError as error:
            raise ValidationError({"code": "This category code already exists."}) from error
    else:
        category = get_object_or_404(Category, pk=pk)
        for field, value in values.items():
            setattr(category, field, value)
        category.save(update_fields=values)
    return Response({
        "id": category.pk, "code": category.code, "label": category.label,
        "default_passing_score": str(category.default_passing_score), "is_archived": category.is_archived,
    }, status=201 if creating else 200)
