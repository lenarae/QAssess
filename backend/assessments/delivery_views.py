from datetime import timedelta
from functools import wraps

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.middleware.csrf import get_token
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.crypto import constant_time_compare
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.decorators import api_view, authentication_classes, permission_classes, throttle_classes
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.response import Response

from .delivery_attempts import (
    attempt_payload, finalize_if_due, finish_attempt, invitation_available, save_answers,
    start_attempt, version_available,
)
from .delivery_security import (
    CandidateCSRF, DeliveryConflict, DeliveryThrottle, bundle_code_hash, challenge_code, code_hash, new_token,
    send_message, token_hash,
)
from .models import Candidate, CandidateChallenge, Category, Exam, ExamAttempt, ExamInvitation
from .serializers import CandidateRegistrationSerializer


def candidate_view(methods, *, throttle=False):
    def decorate(view):
        original = view
        @wraps(view)
        def object_body(request, *args, **kwargs):
            if request.method in ("POST", "PATCH") and not isinstance(request.data, dict):
                raise ValidationError({"detail": "Provide a JSON object."})
            return original(request, *args, **kwargs)
        view = object_body
        if throttle:
            view = throttle_classes([DeliveryThrottle])(view)
        response = never_cache(api_view(methods)(authentication_classes([])(permission_classes([CandidateCSRF])(view))))
        def private_response(*args, **kwargs):
            result = response(*args, **kwargs)
            result["Referrer-Policy"] = "no-referrer"
            return result
        # These endpoints use explicit CSRF checks even though DRF exempts its dispatch.
        private_response.csrf_exempt = True
        return private_response
    return decorate


def current_identity(request):
    identity = request.session.get("candidate_delivery")
    now = timezone.now().timestamp()
    if not identity or identity["expires"] <= now:
        raise PermissionDenied("Verify your candidate identity to continue.")
    return identity


@candidate_view(["GET"])
def delivery_session(request):
    identity = request.session.get("candidate_delivery")
    if identity and identity["expires"] <= timezone.now().timestamp():
        request.session.pop("candidate_delivery", None)
        identity = None
    return Response({
        "csrf_token": get_token(request), "verified": bool(identity),
        "invited": bool(request.session.get("candidate_invitation") or (identity and identity["invitation"])),
    })


@candidate_view(["POST"])
def end_delivery_session(request):
    for key in ("candidate_delivery", "candidate_nonce", "candidate_invitation"):
        request.session.pop(key, None)
    return Response(status=204)


@candidate_view(["POST"], throttle=True)
def exchange_invitation(request):
    token = serializers.CharField(max_length=100, min_length=32).run_validation(request.data.get("token"))
    invitation = ExamInvitation.objects.filter(token_hash=token_hash(token)).first()
    now = timezone.now()
    if not invitation_available(invitation, now):
        raise NotFound("This invitation is unavailable.")
    request.session.pop("candidate_delivery", None)
    request.session["candidate_nonce"] = new_token()
    request.session["candidate_invitation"] = {"id": invitation.pk, "hash": invitation.token_hash}
    return Response({"invited": True})


@candidate_view(["POST"], throttle=True)
def request_verification(request):
    pending = request.session.get("candidate_invitation")
    payload = request.data.copy()
    invitation = None
    if pending:
        invitation = ExamInvitation.objects.select_related("version").filter(pk=pending["id"], token_hash=pending["hash"]).first()
        if not invitation_available(invitation, timezone.now()):
            raise NotFound("This invitation is unavailable.")
        payload["category"] = invitation.version.configuration["category"]
    serializer = CandidateRegistrationSerializer(data=payload)
    serializer.is_valid(raise_exception=True)
    data = serializer.validated_data
    if invitation and data["email"] != invitation.email:
        raise ValidationError({"email": "Enter the email address to which the invitation was issued."})
    request.session.pop("candidate_delivery", None)
    nonce = request.session.setdefault("candidate_nonce", new_token())
    identity = {key: data[key] for key in ("name", "email", "employee_id")}
    identity["category"] = data["category"].code
    now = timezone.now()
    with transaction.atomic():
        CandidateChallenge.objects.filter(session_nonce=nonce, consumed_at__isnull=True).update(consumed_at=now)
        if invitation:
            invitation = ExamInvitation.objects.select_for_update().filter(
                pk=invitation.pk, token_hash=pending["hash"],
            ).first()
            if not invitation_available(invitation, now):
                raise NotFound("This invitation is unavailable.")
            invitation.first_opened_at = invitation.first_opened_at or now
            invitation.last_opened_at = now
            invitation.save(update_fields=["first_opened_at", "last_opened_at"])
        challenge = CandidateChallenge.objects.create(
            session_nonce=nonce, identity=identity, invitation=invitation, invitation_hash=pending["hash"] if pending else "",
            expires_at=now + timedelta(minutes=15),
        )
        email_code = settings.QASSESS_EMAIL_ENABLED and not (invitation and invitation.bundle_code_hash)
        if email_code:
            code = challenge_code()
            challenge.code_hash = code_hash(challenge, code)
            challenge.save(update_fields=["code_hash"])
    emailed = email_code and send_message(data["email"], "QAssess verification code", f"Your verification code is {code}. It expires in 15 minutes.")
    return Response({"challenge": challenge.pk, "delivery": "email" if emailed else "staff"}, status=202)


def associate_candidate(identity, invitation):
    matches = list(Candidate.objects.select_for_update().filter(
        Q(email__iexact=identity["email"]) | Q(employee_id__iexact=identity["employee_id"])
    ).order_by("pk"))
    if matches:
        candidate = matches[0]
        if (
            len(matches) != 1 or candidate.email.lower() != identity["email"]
            or candidate.employee_id.upper() != identity["employee_id"]
        ):
            raise DeliveryConflict("The employee ID and email do not match a single registration. Contact staff.")
    else:
        if invitation and invitation.candidate_id:
            raise DeliveryConflict("The identity does not match the assigned candidate.")
        candidate = Candidate.objects.create(
            name=identity["name"], email=identity["email"], employee_id=identity["employee_id"],
            category_id=identity["category_id"],
        )
    if invitation:
        if invitation.candidate_id and invitation.candidate_id != candidate.pk:
            raise DeliveryConflict("The identity does not match the assigned candidate.")
        invitation.candidate = candidate
        invitation.save(update_fields=["candidate"])
    return candidate


@candidate_view(["POST"], throttle=True)
def start_open_session(request):
    serializer = CandidateRegistrationSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    data = serializer.validated_data
    if data["category"].is_archived:
        raise ValidationError({"category": "Choose an active category."})
    identity = {key: data[key] for key in ("name", "email", "employee_id")}
    identity["category_id"] = data["category"].pk
    try:
        with transaction.atomic():
            candidate = associate_candidate(identity, None)
    except IntegrityError as error:
        raise DeliveryConflict("The candidate registration changed. Please try again.") from error
    previous = request.session.get("candidate_delivery", {})
    scope = (
        previous.get("open_scope") if previous.get("candidate") == candidate.pk
        and previous.get("expires", 0) > timezone.now().timestamp() else None
    )
    for key in ("candidate_nonce", "candidate_invitation"):
        request.session.pop(key, None)
    request.session.cycle_key()
    request.session["candidate_delivery"] = {
        "candidate": candidate.pk, "category": data["category"].code,
        "invitation": None, "invitation_hash": "", "open_scope": scope or new_token(),
        "attempt_ids": previous.get("attempt_ids", []) if scope else [],
        "expires": (timezone.now() + timedelta(hours=12)).timestamp(),
    }
    return Response({"verified": True})


@candidate_view(["POST"], throttle=True)
def verify_identity(request):
    challenge_id = serializers.UUIDField().run_validation(request.data.get("challenge"))
    code = serializers.RegexField(r"\A[0-9]{8}\Z").run_validation(request.data.get("code"))
    nonce = request.session.get("candidate_nonce")
    try:
        with transaction.atomic():
            challenge = CandidateChallenge.objects.select_for_update().filter(pk=challenge_id, session_nonce=nonce).first()
            now = timezone.now()
            if not challenge or challenge.consumed_at or challenge.expires_at <= now or challenge.failures >= 5:
                raise PermissionDenied("This code is no longer available. Request a new code.")
            challenge_valid = bool(challenge.code_hash and constant_time_compare(challenge.code_hash, code_hash(challenge, code)))
            invitation = None
            if challenge.invitation_id:
                # Lock an associated candidate before locking the invitation.
                identity = challenge.identity
                list(Candidate.objects.select_for_update().filter(
                    Q(email__iexact=identity["email"]) | Q(employee_id__iexact=identity["employee_id"])
                ).order_by("pk"))
                invitation = ExamInvitation.objects.select_for_update().filter(
                    pk=challenge.invitation_id, token_hash=challenge.invitation_hash,
                ).first()
                if not invitation_available(invitation, now) or invitation.attempts_used >= invitation.max_attempts:
                    raise PermissionDenied("This invitation is no longer available.")
            bundle_valid = bool(invitation and invitation.bundle_code_hash and
                                constant_time_compare(invitation.bundle_code_hash, bundle_code_hash(invitation, code)))
            if not challenge_valid and not bundle_valid:
                challenge.failures += 1
                challenge.save(update_fields=["failures"])
                return Response({"detail": "The verification code is invalid."}, status=400)
            identity = challenge.identity
            identity["category_id"] = Category.objects.get(code=identity["category"]).pk
            candidate = associate_candidate(identity, invitation)
            if invitation and invitation.bundle_code_hash:
                invitation.bundle_code_hash = ""
                invitation.save(update_fields=["bundle_code_hash"])
            challenge.consumed_at = now
            challenge.save(update_fields=["consumed_at"])
    except IntegrityError as error:
        raise DeliveryConflict("The candidate registration changed. Verify again or contact staff.") from error
    request.session.cycle_key()
    request.session["candidate_delivery"] = {
        "candidate": candidate.pk, "category": identity["category"], "invitation": challenge.invitation_id,
        "invitation_hash": challenge.invitation_hash, "expires": (now + timedelta(hours=12)).timestamp(),
    }
    return Response({"verified": True})


def card(version):
    config = version.configuration
    return {"exam_id": version.exam_id, "version_id": version.pk, **{
        key: config[key] for key in ("title", "description", "instructions", "duration_minutes", "starts_at", "ends_at")
    }}


@candidate_view(["GET"])
def catalogue(request):
    identity = current_identity(request)
    now = timezone.now()
    if identity["invitation"]:
        invitation = ExamInvitation.objects.select_related("version", "version__exam").filter(
            pk=identity["invitation"], candidate_id=identity["candidate"], token_hash=identity["invitation_hash"],
        ).first()
        versions = [invitation.version] if (
            invitation_available(invitation, now) and invitation.version.exam.state == Exam.State.PUBLISHED
            and version_available(invitation.version, Exam.Access.INVITATION, now)
            and invitation.attempts_used < invitation.max_attempts
        ) else []
    else:
        versions = []
        for exam in Exam.objects.filter(category__code=identity["category"], state=Exam.State.PUBLISHED):
            version = exam.versions.defer("questions").first()
            if version and version_available(version, Exam.Access.OPEN, now):
                versions.append(version)
    exams = [
        card(version) | {"can_start": ExamAttempt.objects.filter(
            candidate_id=identity["candidate"], exam_id=version.exam_id,
        ).count() < version.configuration["max_attempts"]}
        for version in versions
    ]
    active_attempts = ExamAttempt.objects.filter(
        candidate_id=identity["candidate"], invitation_id=identity["invitation"], submitted_at__isnull=True,
    )
    if "open_scope" in identity:
        active_attempts = active_attempts.filter(pk__in=identity["attempt_ids"])
    active = active_attempts.values_list("id", flat=True).first()
    return Response({"exams": exams, "active_attempt": active})


@candidate_view(["POST"])
def begin_attempt(request, exam_id):
    identity = current_identity(request)
    key = serializers.UUIDField().run_validation(request.data.get("start_key"))
    version = serializers.IntegerField(min_value=1, max_value=2**63-1).run_validation(request.data.get("version_id"))
    record = start_attempt(identity, exam_id, key, version)
    if "open_scope" in identity and str(record.pk) not in identity["attempt_ids"]:
        identity["attempt_ids"] = [*identity["attempt_ids"], str(record.pk)]
    request.session["candidate_delivery"] = identity | {
        "expires": max(identity["expires"], (record.deadline + timedelta(hours=1)).timestamp()),
    }
    return Response(attempt_payload(record))


@candidate_view(["GET", "PATCH", "POST"])
def attempt(request, attempt_id):
    identity = current_identity(request)
    if "open_scope" in identity and str(attempt_id) not in identity["attempt_ids"]:
        raise NotFound()
    with transaction.atomic():
        record = get_object_or_404(
            ExamAttempt.objects.select_for_update(of=("self",)).select_related("version"),
            pk=attempt_id, candidate_id=identity["candidate"], invitation_id=identity["invitation"],
        )
        now = timezone.now()
        finalize_if_due(record, now)
        if record.submitted_at:
            return Response(attempt_payload(record))
        if request.method in ("PATCH", "POST"):
            answers = serializers.DictField(required=False).run_validation(request.data.get("answers", {}))
            if len(answers) > 250:
                raise ValidationError({"answers": "Too many answers."})
            if answers:
                save_answers(record, answers)
            tab_events = serializers.ListField(
                child=serializers.UUIDField(), max_length=100,
            ).run_validation(request.data.get("tab_events", []))
            tab_returns = serializers.ListField(
                child=serializers.UUIDField(), max_length=100,
            ).run_validation(request.data.get("tab_returns", []))
            if tab_events or tab_returns:
                logged = dict(record.tab_events)
                for event_id in tab_events:
                    if len(logged) >= 200:
                        break
                    logged.setdefault(str(event_id), {"left_tab_at": now.isoformat(), "returned_at": None})
                for event_id in tab_returns:
                    key = str(event_id)
                    if key in logged:
                        event = logged[key]
                        if isinstance(event, str):
                            event = {"left_tab_at": event, "returned_at": None}
                        if event["returned_at"] is None:
                            logged[key] = {**event, "returned_at": now.isoformat()}
                if logged != record.tab_events:
                    record.tab_events = logged
                    record.save(update_fields=["tab_events"])
        if request.method == "POST":
            finish_attempt(record, now, "manual")
        return Response(attempt_payload(record))
