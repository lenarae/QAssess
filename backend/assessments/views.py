from django.contrib.auth import logout
from django.conf import settings
from django.core.cache import cache
from django.db import IntegrityError, connection, transaction
from django.db.models import Q
from django.http import JsonResponse
from django.middleware.csrf import get_token
from django.views.decorators.cache import never_cache
from rest_framework import status
from rest_framework.decorators import (
    api_view,
    authentication_classes,
    parser_classes,
    permission_classes,
    throttle_classes,
)
from rest_framework.parsers import JSONParser
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import AllowAny, IsAdminUser
from rest_framework.response import Response
from config.operations import event

from .models import Candidate, Category
from .delivery_security import EdgeRateThrottle
from .staff_preferences import avatar_url, preferences_for
from .serializers import CandidateRegistrationSerializer, CategorySerializer


def health(request):
    return JsonResponse({"service": "QAssess API", "status": "ok"})


@never_cache
def readiness(request):
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
        if getattr(settings, "QASSESS_ATOMIC_THROTTLES", False):
            key = "readiness:" + request.request_id
            cache.set(key, 1, timeout=5)
            if cache.get(key) != 1:
                raise RuntimeError("Cache probe missed")
    except Exception:
        event("readiness_failed", request_id=getattr(request, "request_id", None))
        return JsonResponse({"status": "unavailable"}, status=503)
    return JsonResponse({"status": "ready"})


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def categories(request):
    return Response(CategorySerializer(Category.objects.filter(is_archived=False), many=True).data)


class CandidateRegistrationThrottle(EdgeRateThrottle):
    scope = "candidate_registration"

    def get_cache_key(self, request, view):
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}


@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
@throttle_classes([CandidateRegistrationThrottle])
@parser_classes([JSONParser])
def register_candidate(request):
    serializer = CandidateRegistrationSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    data = serializer.validated_data

    try:
        with transaction.atomic():
            Candidate.objects.create(**data)
    except IntegrityError as error:
        # Keep existing records intact and return the same response on repeat requests.
        diagnostics = getattr(error.__cause__, "diag", None)
        if getattr(diagnostics, "constraint_name", None) not in {
            "candidate_employee_id_ci_unique",
            "candidate_email_ci_unique",
        }:
            raise

    return Response({"detail": "Registration received."}, status=status.HTTP_202_ACCEPTED)


@never_cache
@api_view(["GET"])
@permission_classes([IsAdminUser])
def staff_dashboard(request):
    preferences = preferences_for(request.user)
    return Response({
        "candidate_count": (
            Candidate.objects.count() if request.user.has_perm("assessments.view_candidate") else None
        ),
        "category_count": (
            Category.objects.count() if request.user.has_perm("assessments.view_category") else None
        ),
        "username": request.user.get_username(),
        "can_register_candidate": request.user.has_perm("assessments.add_candidate"),
        "avatar": avatar_url(preferences),
        "theme": preferences.theme,
        "is_superuser": request.user.is_superuser,
        "category_permissions": {
            action: request.user.has_perm(f"assessments.{action}_category") for action in ("add", "change")
        },
        "question_permissions": {
            action: request.user.has_perm(f"assessments.{action}_question")
            for action in ("view", "add", "change", "delete")
        },
        "exam_permissions": {
            action: request.user.has_perm(f"assessments.{action}_exam")
            for action in ("view", "add", "change", "delete")
        },
        "invitation_permissions": {
            action: request.user.has_perm(f"assessments.{action}_examinvitation")
            for action in ("view", "add", "change")
        },
        "evaluation_permissions": {
            "view": request.user.has_perm("assessments.view_evaluationtask"),
            "mark": request.user.has_perm("assessments.mark_evaluation"),
            "reevaluate": request.user.has_perm("assessments.reevaluate_evaluation"),
        },
        "reporting_permissions": {
            "view": request.user.has_perm("assessments.view_reporting"),
            "export": request.user.has_perm("assessments.export_reporting"),
        },
        "csrf_token": get_token(request),
    })


@never_cache
@api_view(["GET", "POST"])
@permission_classes([IsAdminUser])
def staff_candidates(request):
    if request.method == "POST":
        if not request.user.has_perm("assessments.add_candidate"):
            raise PermissionDenied()
        payload = CandidateRegistrationSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        if payload.validated_data["category"].is_archived:
            raise ValidationError({"detail": "Choose an active category."})
        try:
            with transaction.atomic():
                Candidate.objects.create(**payload.validated_data)
        except IntegrityError:
            return Response({"detail": "A candidate already uses this employee ID or email."}, status=409)
        return Response({"detail": "Candidate registered."}, status=201)
    if not request.user.has_perm("assessments.view_candidate"):
        raise PermissionDenied()
    records = Candidate.objects.order_by("-created_at", "-pk")
    search = request.query_params.get("search", "").strip()[:254]
    if search:
        records = records.filter(Q(name__icontains=search) | Q(employee_id__icontains=search) | Q(email__icontains=search))
    if category := request.query_params.get("category"):
        records = records.filter(category__code=category)
    paginator = PageNumberPagination()
    paginator.page_size = 25
    page = paginator.paginate_queryset(records.values("id", "name", "employee_id", "email", "category__code", "created_at"), request)
    return paginator.get_paginated_response(page)


@never_cache
@api_view(["GET"])
@permission_classes([IsAdminUser])
def staff_categories(request):
    if not request.user.has_perm("assessments.view_category"):
        raise PermissionDenied()
    return Response([{"id": category.pk, **CategorySerializer(category).data} for category in Category.objects.all()])


@never_cache
@api_view(["POST"])
@permission_classes([IsAdminUser])
def staff_logout(request):
    logout(request)
    return Response(status=status.HTTP_204_NO_CONTENT)
