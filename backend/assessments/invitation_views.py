from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework import mixins, serializers, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from .delivery_attempts import invitation_available
from .delivery_security import DeliveryConflict, InvitationStaff, bundle_code_hash, challenge_code, code_hash, new_token, send_message, token_hash
from .models import Candidate, CandidateChallenge, Exam, ExamInvitation
from .question_views import QuestionPagination


class InvitationInput(serializers.Serializer):
    exam = serializers.IntegerField(min_value=1, max_value=2**63-1)
    email = serializers.EmailField(max_length=254)
    candidate = serializers.PrimaryKeyRelatedField(queryset=Candidate.objects.all(), allow_null=True, required=False)
    expires_at = serializers.DateTimeField()
    max_attempts = serializers.IntegerField(min_value=1, max_value=2147483647)

    def validate(self, data):
        candidate = data.get("candidate")
        data["email"] = data["email"].lower()
        if candidate and candidate.email.lower() != data["email"]:
            raise serializers.ValidationError({"email": "Recipient email must match the assigned candidate."})
        if data["expires_at"] <= timezone.now():
            raise serializers.ValidationError({"expires_at": "Choose a future expiry."})
        return data


class InvitationDetails(serializers.ModelSerializer):
    exam = serializers.IntegerField(source="version.exam_id")
    version = serializers.IntegerField(source="version.number")
    status = serializers.CharField(read_only=True)

    class Meta:
        model = ExamInvitation
        fields = [
            "id", "exam", "version", "candidate", "email", "expires_at", "max_attempts",
            "attempts_used", "status", "delivery_state", "created_at", "first_opened_at",
            "last_opened_at", "revoked_at", "completed_at",
        ]


def invitation_link(raw):
    return f"{settings.QASSESS_PUBLIC_URL}/invite/#{raw}"


@method_decorator(never_cache, name="dispatch")
class InvitationViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    queryset = ExamInvitation.objects.select_related("version").order_by("-created_at", "-id")
    serializer_class = InvitationDetails
    permission_classes = [InvitationStaff]
    pagination_class = QuestionPagination

    def get_queryset(self):
        queryset = super().get_queryset()
        exam = self.request.query_params.get("exam")
        if exam is not None:
            exam_id = serializers.IntegerField(min_value=1, max_value=2**63-1).run_validation(exam)
            queryset = queryset.filter(version__exam_id=exam_id)
        return queryset

    @transaction.atomic
    def create(self, request):
        serializer = InvitationInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data.copy()
        exam = get_object_or_404(Exam.objects.select_for_update(), pk=data.pop("exam"))
        version = exam.versions.first()
        if exam.state != Exam.State.PUBLISHED or not version or version.configuration.get("access_mode") != Exam.Access.INVITATION or exam.ends_at <= timezone.now():
            raise DeliveryConflict("Publish an invitation-only exam with an upcoming or current availability window.")
        raw = new_token()
        invitation = ExamInvitation.objects.create(
            version=version, created_by=request.user, token_hash=token_hash(raw), **data,
        )
        return Response(InvitationDetails(invitation).data | {"link": invitation_link(raw)}, status=201)

    def rotate(self, pk, expiry=None):
        with transaction.atomic():
            invitation = get_object_or_404(ExamInvitation.objects.select_for_update(), pk=pk)
            if invitation.revoked_at:
                raise DeliveryConflict("A revoked invitation cannot be reissued.")
            if invitation.expires_at <= timezone.now() and expiry is None:
                raise DeliveryConflict("Choose a new expiry to reissue this expired invitation.")
            raw = new_token()
            invitation.token_hash = token_hash(raw)
            invitation.bundle_code_hash = ""
            if expiry is not None:
                invitation.expires_at = expiry
            invitation.delivery_state = "not_requested"
            invitation.save(update_fields=["token_hash", "expires_at", "delivery_state"])
        return invitation, invitation_link(raw)

    @action(detail=True, methods=["post"], url_path="bundle")
    @transaction.atomic
    def issue_bundle(self, request, pk=None):
        if request.data.get("identity_checked") is not True:
            raise ValidationError({"detail": "Confirm independent verification of the recipient first."})
        invitation = get_object_or_404(ExamInvitation.objects.select_for_update().select_related("version"), pk=pk)
        if invitation.status not in {"pending", "opened"} or invitation.attempts_used:
            raise DeliveryConflict("A bundle can only be issued before the assessment starts.")
        raw, code = new_token(), challenge_code()
        invitation.token_hash = token_hash(raw)
        invitation.bundle_code_hash = bundle_code_hash(invitation, code)
        invitation.delivery_state = "not_requested"
        invitation.save(update_fields=["token_hash", "bundle_code_hash", "delivery_state"])
        config = invitation.version.configuration
        return Response({
            "link": invitation_link(raw), "code": code, "expires_at": invitation.expires_at,
            "title": config["title"], "category": config["category"],
        })

    @action(detail=True, methods=["post"])
    def reissue(self, request, pk=None):
        expiry = request.data.get("expires_at")
        if expiry is not None:
            expiry = serializers.DateTimeField().run_validation(expiry)
            if expiry <= timezone.now():
                raise ValidationError({"expires_at": "Choose a future expiry."})
        invitation, link = self.rotate(pk, expiry)
        return Response(InvitationDetails(invitation).data | {"link": link})

    @action(detail=True, methods=["post"])
    def resend(self, request, pk=None):
        if not settings.QASSESS_EMAIL_ENABLED:
            raise DeliveryConflict("Email delivery is unavailable. Use Reissue and copy the new link.")
        invitation, link = self.rotate(pk)
        accepted = send_message(invitation.email, "Your QAssess invitation", f"Open {link} to verify your identity and access your assessment.")
        invitation.delivery_state = "pending_delivery" if accepted else "failed"
        ExamInvitation.objects.filter(pk=invitation.pk, token_hash=invitation.token_hash).update(delivery_state=invitation.delivery_state)
        return Response(InvitationDetails(invitation).data | {"link": link})

    @action(detail=True, methods=["post"])
    @transaction.atomic
    def revoke(self, request, pk=None):
        invitation = get_object_or_404(ExamInvitation.objects.select_for_update(), pk=pk)
        if not invitation.revoked_at:
            invitation.revoked_at = timezone.now()
            invitation.save(update_fields=["revoked_at"])
        return Response(InvitationDetails(invitation).data)

    @action(detail=False, methods=["get"], url_path="settings")
    def delivery_settings(self, request):
        return Response({"email_enabled": settings.QASSESS_EMAIL_ENABLED})

    @action(detail=False, methods=["get"], url_path="eligible-exams")
    def eligible_exams(self, request):
        search = request.query_params.get("search", "").strip()[:200]
        exams = Exam.objects.filter(
            state=Exam.State.PUBLISHED, access_mode=Exam.Access.INVITATION, ends_at__gt=timezone.now(),
        ).filter(Q(title__icontains=search) | Q(category__code__icontains=search) | Q(category__label__icontains=search))
        return Response(list(exams.order_by("title", "pk").values("id", "title", "category__code")[:30]))

    @action(detail=False, methods=["get"])
    def challenges(self, request):
        queryset = CandidateChallenge.objects.filter(
            expires_at__gt=timezone.now(), consumed_at__isnull=True, failures__lt=5,
        ).order_by("-expires_at")
        page = self.paginate_queryset(queryset)
        return self.get_paginated_response([
            {"id": row.pk, "email": row.identity["email"], "employee_id": row.identity["employee_id"],
             "expires_at": row.expires_at, "invitation": row.invitation_id}
            for row in page
        ])

    @action(detail=False, methods=["post"], url_path=r"challenges/(?P<challenge_id>[0-9a-f-]{36})/issue")
    @transaction.atomic
    def issue_code(self, request, challenge_id=None):
        identity_checked = request.data.get("identity_checked")
        if identity_checked is not True:
            raise ValidationError({"identity_checked": "Confirm independent verification of the recipient first."})
        challenge = get_object_or_404(CandidateChallenge.objects.select_for_update(), pk=challenge_id)
        if challenge.consumed_at or challenge.expires_at <= timezone.now() or challenge.failures >= 5:
            raise DeliveryConflict("The candidate must request a new verification challenge.")
        if challenge.invitation_id and (
            not invitation_available(challenge.invitation, timezone.now())
            or challenge.invitation_hash != challenge.invitation.token_hash
        ):
            raise DeliveryConflict("The invitation is no longer available.")
        code = challenge_code()
        challenge.code_hash = code_hash(challenge, code)
        challenge.expires_at = min(challenge.expires_at, timezone.now() + timedelta(minutes=10))
        challenge.save(update_fields=["code_hash", "expires_at"])
        return Response({"code": code, "expires_at": challenge.expires_at})
