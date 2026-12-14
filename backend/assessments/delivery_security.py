import hashlib
from secrets import randbelow, token_urlsafe

from django.conf import settings
from django.core.mail import send_mail
from django.utils.crypto import salted_hmac
from rest_framework.authentication import SessionAuthentication
from rest_framework.exceptions import APIException
from rest_framework.permissions import AllowAny, IsAdminUser
from rest_framework.throttling import SimpleRateThrottle
from config.operations import bucket, client_address, event


class RateLimitUnavailable(APIException):
    status_code = 503
    default_detail = "Verification is temporarily unavailable."


class EdgeRateThrottle(SimpleRateThrottle):
    def allow_request(self, request, view):
        if not getattr(settings, "QASSESS_ATOMIC_THROTTLES", False):
            return super().allow_request(request, view)
        try:
            return self.rate is None or bucket(self.scope, client_address(request), self.duration, self.num_requests)
        except Exception as error:
            event("candidate_limiter_unavailable", request_id=getattr(request, "request_id", None))
            raise RateLimitUnavailable() from error

    def wait(self):
        if getattr(settings, "QASSESS_ATOMIC_THROTTLES", False):
            return self.duration
        return super().wait()


class DeliveryThrottle(EdgeRateThrottle):
    scope = "candidate_delivery"
    rate = "30/hour"

    def get_cache_key(self, request, view):
        # The proxy is local by default. Do not accept a client-supplied forwarding header.
        return self.cache_format % {"scope": self.scope, "ident": request.META.get("REMOTE_ADDR", "")}


class CandidateCSRF(AllowAny):
    def has_permission(self, request, view):
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            SessionAuthentication().enforce_csrf(request)
        return True


class InvitationStaff(IsAdminUser):
    def has_permission(self, request, view):
        action = getattr(view, "action", None) or getattr(view, "name", None)
        permission = {
            "list": "view", "create": "add", "eligible_exams": "add",
        }.get(action, "change")
        if action == "delivery_settings":
            return super().has_permission(request, view) and any(
                request.user.has_perm(f"assessments.{item}_examinvitation") for item in ("view", "add", "change")
            )
        return super().has_permission(request, view) and request.user.has_perm(
            f"assessments.{permission}_examinvitation"
        )


class DeliveryConflict(APIException):
    status_code = 409
    default_detail = "This exam or invitation is not available."


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def new_token():
    return token_urlsafe(32)


def challenge_code():
    return f"{randbelow(100_000_000):08d}"


def code_hash(challenge, code):
    return salted_hmac("qassess.candidate.verification", f"{challenge.pk}:{code}", algorithm="sha256").hexdigest()


def bundle_code_hash(invitation, code):
    return salted_hmac("qassess.invitation.bundle", f"{invitation.pk}:{invitation.token_hash}:{code}", algorithm="sha256").hexdigest()


def send_message(email, subject, body):
    try:
        return send_mail(subject, body, settings.DEFAULT_FROM_EMAIL, [email], fail_silently=True) == 1
    except (OSError, ValueError):
        return False
