import ipaddress
import json
import logging
from time import monotonic, time
from uuid import uuid4

from django.conf import settings
from django.contrib.auth import logout
from django.contrib.auth.signals import user_login_failed
from django.core.cache import cache
from django.http import HttpResponse
from django.dispatch import receiver
from django.utils.crypto import salted_hmac

logger = logging.getLogger("qassess")


def event(name, **fields):
    logger.info(json.dumps({"event": name, **fields}, separators=(",", ":")))


@receiver(user_login_failed)
def staff_authentication_failure(sender, request=None, **kwargs):
    if getattr(request, "request_id", None):
        event("staff_login_failed", request_id=request.request_id)


def heartbeat(worker, **metrics):
    if getattr(settings, "QASSESS_ATOMIC_THROTTLES", False):
        cache.set(f"worker:{worker}", {"at": time(), **metrics}, timeout=1800)


def client_address(request):
    supplied = (
        request.META.get("HTTP_X_QASSESS_CLIENT_IP") if getattr(settings, "QASSESS_TRUST_EDGE_IP", False)
        else request.META.get("REMOTE_ADDR")
    )
    try:
        return str(ipaddress.ip_address(supplied))
    except ValueError:
        return "unknown"


def bucket(scope, identity, seconds, limit):
    slot = int(time()) // seconds
    digest = salted_hmac("qassess.rate", identity, algorithm="sha256").hexdigest()
    key = f"allow:{scope}:{slot}:{digest}"
    for _ in range(2):
        if cache.add(key, 1, timeout=seconds + 1):
            return True
        try:
            return cache.incr(key) <= limit
        except ValueError:
            continue
    return False


class RequestEvents:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.request_id = uuid4().hex
        start = monotonic()
        response = self.get_response(request)
        response["X-Request-ID"] = request.request_id
        route = request.resolver_match.view_name if request.resolver_match else "unmatched"
        if route not in {"readiness", "health"}:
            event("http", request_id=request.request_id, route=route, method=request.method,
                  status=response.status_code, duration_ms=round((monotonic() - start) * 1000, 1))
        return response


class StaffSessionPolicy:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        now = int(time())
        was_staff = request.user.is_authenticated and request.user.is_staff
        if was_staff:
            signed_in = request.session.get("staff_signed_in", now)
            seen = request.session.get("staff_seen", now)
            if now - seen >= settings.QASSESS_STAFF_IDLE_SECONDS or now - signed_in >= settings.QASSESS_STAFF_MAX_AGE_SECONDS:
                logout(request)
                was_staff = False
            elif "staff_signed_in" not in request.session or now - seen >= 60:
                request.session.update({"staff_signed_in": signed_in, "staff_seen": now})
        response = self.get_response(request)
        if not was_staff and request.user.is_authenticated and request.user.is_staff:
            request.session.update({"staff_signed_in": now, "staff_seen": now})
        return response

    def process_view(self, request, view_func, view_args, view_kwargs):
        if request.method != "POST" or request.resolver_match.view_name not in {"admin:login", "staff_login"}:
            return None
        address = client_address(request)
        username = request.POST.get("username", "").strip().casefold()[:150]
        try:
            allowed = bucket("staff-ip", address, 300, 25) and bucket("staff-login", f"{address}/{username}", 300, 8)
        except Exception:
            event("staff_login_limiter_unavailable", request_id=request.request_id)
            return HttpResponse("Sign-in is temporarily unavailable.", status=503)
        if not allowed:
            event("staff_login_throttled", request_id=request.request_id)
            return HttpResponse("Too many sign-in attempts. Try again later.", status=429, headers={"Retry-After": "300"})
        return None
