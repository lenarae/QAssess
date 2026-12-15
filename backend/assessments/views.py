import csv
import io

from django.conf import settings
from django.contrib.auth import logout
from django.core.cache import cache
from django.db import IntegrityError, connection, transaction
from django.db.models import Q
from django.db.models.deletion import ProtectedError
from django.http import HttpResponse, JsonResponse
from django.middleware.csrf import get_token
from django.shortcuts import get_object_or_404
from django.views.decorators.cache import never_cache
from rest_framework import status
from rest_framework.decorators import (
    api_view,
    authentication_classes,
    parser_classes,
    permission_classes,
    throttle_classes,
)
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.parsers import JSONParser, MultiPartParser
from rest_framework.permissions import AllowAny, IsAdminUser
from rest_framework.response import Response
from config.operations import event

from .delivery_security import EdgeRateThrottle
from .models import Candidate, Category, EvaluationTask, ExamAttempt, ExamInvitation, ExamResult
from .serializers import CandidateRegistrationSerializer, CategorySerializer
from .staff_preferences import avatar_url, preferences_for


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
            Candidate.objects.filter(is_archived=False).count()
            if request.user.has_perm("assessments.view_candidate")
            else None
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


def _candidate_row(candidate):
    latest_attempt = (
        ExamAttempt.objects.filter(candidate=candidate)
        .select_related("exam", "evaluation")
        .order_by("-started_at")
        .first()
    )
    latest_invite = (
        ExamInvitation.objects.filter(Q(candidate=candidate) | Q(email__iexact=candidate.email))
        .select_related("version__exam")
        .order_by("-created_at")
        .first()
    )

    exam_status = "registered"
    exam_title = None
    exam_progress = None

    if latest_attempt:
        exam_title = latest_attempt.exam.title
        if not latest_attempt.submitted_at:
            exam_status = "testing"
            total_q = len(latest_attempt.order or [])
            answered_q = len(latest_attempt.answers or {})
            pct = int(round((answered_q / total_q) * 100)) if total_q else 0
            exam_progress = f"{pct}% completed"
        else:
            task = getattr(latest_attempt, "evaluation", None)
            if task and task.status == EvaluationTask.Status.COMPLETED:
                exam_status = "completed"
                result = ExamResult.objects.filter(task=task).order_by("-revision").first()
                if result:
                    verdict = "Passed" if result.passed else "Failed"
                    exam_progress = f"{verdict} · {result.obtained_marks:g}/{result.maximum_marks:g}"
                else:
                    exam_progress = "Completed"
            else:
                exam_status = "evaluating"
                exam_progress = "Awaiting Evaluation"
    elif latest_invite and latest_invite.status in {"pending", "opened"}:
        exam_status = "invited"
        exam_title = latest_invite.version.exam.title
        exam_progress = "Not started"

    return {
        "id": candidate.id,
        "name": candidate.name,
        "employee_id": candidate.employee_id,
        "email": candidate.email,
        "category__code": candidate.category.code,
        "category_label": candidate.category.label,
        "is_archived": candidate.is_archived,
        "created_at": candidate.created_at,
        "status": exam_status,
        "exam_title": exam_title,
        "exam_progress": exam_progress,
    }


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
                candidate = Candidate.objects.create(**payload.validated_data)
        except IntegrityError:
            return Response({"detail": "A candidate already uses this employee ID or email."}, status=409)
        return Response({"detail": "Candidate registered.", "candidate": _candidate_row(candidate)}, status=201)

    if not request.user.has_perm("assessments.view_candidate"):
        raise PermissionDenied()

    include_archived = request.query_params.get("archived") == "1"
    base_qs = (
        Candidate.objects.select_related("category")
        .filter(is_archived=include_archived)
        .order_by("-created_at", "-pk")
    )

    search = request.query_params.get("search", "").strip()[:254]
    if search:
        base_qs = base_qs.filter(
            Q(name__icontains=search) | Q(employee_id__icontains=search) | Q(email__icontains=search)
        )
    if category := request.query_params.get("category"):
        base_qs = base_qs.filter(category__code=category)

    rows = [_candidate_row(c) for c in base_qs]

    all_active_rows = [_candidate_row(c) for c in Candidate.objects.select_related("category").filter(is_archived=False)]
    summary = {
        "total": len(all_active_rows),
        "invited": sum(1 for r in all_active_rows if r["status"] == "invited"),
        "testing": sum(1 for r in all_active_rows if r["status"] == "testing"),
        "evaluating": sum(1 for r in all_active_rows if r["status"] == "evaluating"),
    }

    status_filter = request.query_params.get("status", "").strip().lower()
    if status_filter:
        rows = [r for r in rows if r["status"] == status_filter]

    paginator = PageNumberPagination()
    paginator.page_size = 15
    page = paginator.paginate_queryset(rows, request)
    response = paginator.get_paginated_response(page)
    response.data["summary"] = summary
    return response


@never_cache
@api_view(["PATCH", "DELETE"])
@permission_classes([IsAdminUser])
def staff_candidate_detail(request, pk):
    candidate = get_object_or_404(Candidate, pk=pk)
    if request.method == "PATCH":
        if not request.user.has_perm("assessments.change_candidate"):
            raise PermissionDenied()
        if "is_archived" in request.data and len(request.data) == 1:
            candidate.is_archived = bool(request.data["is_archived"])
            candidate.save(update_fields=["is_archived"])
            return Response(_candidate_row(candidate))
        payload = CandidateRegistrationSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        for field, value in payload.validated_data.items():
            setattr(candidate, field, value)
        try:
            with transaction.atomic():
                candidate.save()
        except IntegrityError:
            return Response({"detail": "Another candidate already uses this employee ID or email."}, status=409)
        return Response(_candidate_row(candidate))

    if not request.user.has_perm("assessments.delete_candidate"):
        raise PermissionDenied()
    try:
        with transaction.atomic():
            ExamInvitation.objects.filter(candidate=candidate).update(candidate=None)
            candidate.delete()
    except ProtectedError:
        return Response(
            {
                "detail": (
                    "This candidate has existing exam attempts and cannot be permanently deleted. "
                    "Archive them instead."
                )
            },
            status=409,
        )
    return Response(status=status.HTTP_204_NO_CONTENT)


@never_cache
@api_view(["POST"])
@permission_classes([IsAdminUser])
def staff_candidates_bulk(request):
    action_type = request.data.get("action")
    ids = request.data.get("ids") or []
    if not isinstance(ids, list) or not ids:
        raise ValidationError({"detail": "Select at least one candidate."})

    qs = Candidate.objects.filter(pk__in=ids)
    if action_type == "archive":
        if not request.user.has_perm("assessments.change_candidate"):
            raise PermissionDenied()
        updated = qs.update(is_archived=True)
        return Response({"detail": f"{updated} candidate(s) archived."})

    if action_type == "unarchive":
        if not request.user.has_perm("assessments.change_candidate"):
            raise PermissionDenied()
        updated = qs.update(is_archived=False)
        return Response({"detail": f"{updated} candidate(s) restored."})

    if action_type == "delete":
        if not request.user.has_perm("assessments.delete_candidate"):
            raise PermissionDenied()
        deleted = 0
        skipped = 0
        for cand in qs:
            try:
                with transaction.atomic():
                    ExamInvitation.objects.filter(candidate=cand).update(candidate=None)
                    cand.delete()
                deleted += 1
            except ProtectedError:
                skipped += 1
        msg = f"{deleted} candidate(s) deleted."
        if skipped:
            msg += f" {skipped} skipped (has existing exam attempts — use Archive instead)."
        return Response({"detail": msg})

    raise ValidationError({"detail": "Invalid bulk action."})


@never_cache
@api_view(["POST"])
@permission_classes([IsAdminUser])
@parser_classes([MultiPartParser])
def staff_candidates_import(request):
    if not request.user.has_perm("assessments.add_candidate"):
        raise PermissionDenied()
    upload = request.FILES.get("file")
    if not upload:
        raise ValidationError({"file": "Choose a CSV file to upload."})
    if upload.size > 1024 * 1024:
        raise ValidationError({"file": "CSV must be 1 MiB or smaller."})

    try:
        reader = csv.DictReader(io.StringIO(upload.read().decode("utf-8-sig"), newline=""))
    except Exception:
        raise ValidationError({"file": "Upload a valid UTF-8 CSV file."})

    required = {"name", "employee_id", "email", "category"}
    if not reader.fieldnames or not required.issubset({h.strip().lower() for h in reader.fieldnames}):
        raise ValidationError({"file": "CSV must include headers: name, employee_id, email, category"})

    created, skipped = 0, 0
    errors = []
    for idx, raw_row in enumerate(reader, start=2):
        row = {k.strip().lower(): (v or "").strip() for k, v in raw_row.items() if k}
        serializer = CandidateRegistrationSerializer(data=row)
        if not serializer.is_valid():
            errors.append(f"Row {idx}: {serializer.errors}")
            continue
        try:
            with transaction.atomic():
                Candidate.objects.create(**serializer.validated_data)
            created += 1
        except IntegrityError:
            skipped += 1

    return Response({
        "detail": f"Imported {created} candidate(s). {skipped} duplicate(s) skipped.",
        "created": created,
        "skipped": skipped,
        "errors": errors[:10],
    })


@never_cache
@api_view(["GET"])
@permission_classes([IsAdminUser])
def staff_candidates_export(request):
    if not request.user.has_perm("assessments.view_candidate"):
        raise PermissionDenied()
    response = HttpResponse(content_type="text/csv")
    response["Content-Disposition"] = 'attachment; filename="qassess_candidates.csv"'
    writer = csv.writer(response)
    writer.writerow(["Name", "Employee ID", "Email", "Department", "Status", "Registered At"])
    for cand in Candidate.objects.select_related("category").filter(is_archived=False).order_by("-created_at"):
        row = _candidate_row(cand)
        writer.writerow([
            row["name"],
            row["employee_id"],
            row["email"],
            row["category__code"],
            row["status"].title(),
            cand.created_at.strftime("%Y-%m-%d"),
        ])
    return response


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