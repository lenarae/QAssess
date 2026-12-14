from base64 import b32encode
from hashlib import sha256
from secrets import compare_digest, token_bytes, token_urlsafe
from time import time
from uuid import uuid4

import pyotp
from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.contrib.admin.forms import AdminAuthenticationForm
from django.contrib.auth import get_user_model, login, logout
from django.contrib.auth.views import LoginView
from django.db import transaction
from django.http import HttpResponse
from django.middleware.csrf import rotate_token
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_http_methods

from config.operations import bucket, client_address, event

from .models import StaffMFA, StaffMFAAudit


PENDING = "staff_mfa_pending"
VERIFIED = "staff_mfa_generation"
CHALLENGE_SECONDS = 300


def digest(value):
    return sha256(value.encode()).hexdigest()


def audit(staff_id, action, reference=""):
    StaffMFAAudit.objects.create(staff_id=staff_id, action=action, reference=reference)
    event("staff_mfa", action=action, staff_id=staff_id)


def encryption():
    return Fernet(settings.QASSESS_MFA_KEY)


class StaffMFASession:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = request.user
        if user.is_authenticated and user.is_staff:
            generation = StaffMFA.objects.filter(user=user).values_list("generation", flat=True).first()
            verified = generation and request.session.get(VERIFIED) == str(generation)
            if not verified and (generation or settings.QASSESS_MFA_REQUIRED):
                logout(request)
        return self.get_response(request)


class StaffLogin(LoginView):
    authentication_form = AdminAuthenticationForm
    template_name = "assessments/staff_login.html"
    next_page = "/django-admin/"

    def get_context_data(self, **kwargs):
        return super().get_context_data(app_path=self.request.path, **kwargs)

    def form_valid(self, form):
        user = form.get_user()
        existing = StaffMFA.objects.filter(user=user).exists()
        if not existing and not settings.QASSESS_MFA_REQUIRED:
            return super().form_valid(form)
        try:
            encryption()
        except (TypeError, ValueError):
            return HttpResponse("Staff verification is temporarily unavailable.", status=503)
        if self.request.user.is_authenticated:
            logout(self.request)
        self.request.session.cycle_key()
        rotate_token(self.request)
        self.request.session[PENDING] = {
            "id": user.pk, "password_state": user.get_session_auth_hash(),
            "backend": user.backend, "expires": int(time()) + CHALLENGE_SECONDS,
            "next": self.get_success_url(),
        }
        return redirect("staff_mfa")


def match_totp(seed, value, previous):
    if len(value) != 6 or not value.isascii() or not value.isdecimal():
        return None
    current = int(time()) // 30
    totp = pyotp.TOTP(seed)
    for step in (current, current - 1, current + 1):
        if step > previous and compare_digest(totp.generate_otp(step), value):
            return step
    return None


def grant_valid(profile, value):
    return bool(
        profile.grant_digest and profile.grant_expires and profile.grant_expires > timezone.now()
        and compare_digest(profile.grant_digest, value)
    )


def complete_login(request, user, pending, profile):
    request.session.pop(PENDING, None)
    login(request, user, backend=pending["backend"])
    request.session[VERIFIED] = str(profile.generation)


@never_cache
@csrf_protect
@require_http_methods(["GET", "POST"])
def challenge(request):
    pending = request.session.get(PENDING, {})
    if pending.get("expires", 0) <= int(time()):
        request.session.pop(PENDING, None)
        return redirect("staff_login")
    user = get_user_model().objects.filter(pk=pending["id"], is_staff=True, is_active=True).first()
    if not user or not compare_digest(user.get_session_auth_hash(), pending["password_state"]):
        request.session.pop(PENDING, None)
        return redirect("staff_login")
    if request.method == "POST":
        try:
            allowed = bucket("mfa-user", str(user.pk), 300, 10) and bucket(
                "mfa-ip", client_address(request), 300, 40,
            )
        except Exception:
            event("staff_mfa_limiter_unavailable")
            return HttpResponse("Staff verification is temporarily unavailable.", status=503)
        if not allowed:
            event("staff_mfa_throttled", staff_id=user.pk)
            return HttpResponse("Too many verification attempts.", status=429, headers={"Retry-After": "300"})
    try:
        cipher = encryption()
        with transaction.atomic():
            return verify(request, pending, user, cipher)
    except (TypeError, ValueError, InvalidToken):
        event("staff_mfa_key_error", staff_id=user.pk)
        return HttpResponse("Staff verification is temporarily unavailable.", status=503)


def verify(request, pending, user, cipher):
    profile = StaffMFA.objects.select_for_update().filter(user=user).first()
    if not profile:
        return render(request, "assessments/staff_mfa.html", {"contact": True})
    secret = pending.get("secret")
    enrolling = not profile.encrypted_seed
    seed = ""
    error = False
    value = request.POST.get("code", "").strip()[:128]
    if enrolling:
        if secret and grant_valid(profile, pending.get("grant", "")):
            seed = cipher.decrypt(secret.encode()).decode()
            if request.method == "POST":
                step = match_totp(seed, value, -1)
                if step is not None:
                    recovery = [token_urlsafe(18) for _ in range(10)]
                    profile.encrypted_seed = secret
                    profile.last_step = step
                    profile.recovery_digests = [digest(code) for code in recovery]
                    profile.grant_digest = ""
                    profile.grant_expires = None
                    profile.generation = uuid4()
                    profile.save()
                    audit(user.pk, "enrolled", profile.generation.hex)
                    complete_login(request, user, pending, profile)
                    return render(request, "assessments/staff_mfa.html", {
                        "recovery": recovery, "next": pending["next"],
                    })
                error = True
        elif request.method == "POST":
            supplied = digest(request.POST.get("grant", "").strip()[:128])
            if grant_valid(profile, supplied):
                seed = b32encode(token_bytes(20)).decode()
                request.session[PENDING] = pending | {
                    "secret": cipher.encrypt(seed.encode()).decode(), "grant": supplied,
                }
            else:
                error = True
    elif request.method == "POST":
        current_seed = cipher.decrypt(profile.encrypted_seed.encode()).decode()
        step = match_totp(current_seed, value, profile.last_step)
        recovery_digest = digest(value)
        used_recovery = next(
            (item for item in profile.recovery_digests if compare_digest(item, recovery_digest)), None,
        )
        if step is not None or used_recovery:
            if used_recovery:
                profile.recovery_digests.remove(used_recovery)
                profile.generation = uuid4()
                audit(user.pk, "recovery_used", profile.generation.hex)
            else:
                profile.last_step = step
                event("staff_mfa_verified", staff_id=user.pk)
            profile.save(update_fields=["last_step", "recovery_digests", "generation"])
            complete_login(request, user, pending, profile)
            return redirect(pending["next"])
        error = True
    if error:
        event("staff_mfa_failed", staff_id=user.pk)
    return render(request, "assessments/staff_mfa.html", {"enrolling": enrolling, "seed": seed, "error": error})
