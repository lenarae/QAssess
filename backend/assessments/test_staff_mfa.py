from datetime import timedelta
from io import StringIO
from unittest.mock import patch

import pyotp
from cryptography.fernet import Fernet
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import StaffMFA, StaffMFAAudit
from .staff_mfa import PENDING, digest


@override_settings(
    SECURE_SSL_REDIRECT=False, SESSION_COOKIE_SECURE=False, CSRF_COOKIE_SECURE=False,
    QASSESS_MFA_KEY=Fernet.generate_key().decode(),
)
class StaffMFATests(TestCase):
    password = "Synthetic long test password 24"

    def setUp(self):
        cache.clear()
        self.staff = get_user_model().objects.create_user("mfa-staff", password=self.password, is_staff=True)
        self.login_url = reverse("staff_login")
        self.mfa_url = reverse("staff_mfa")
        self.dashboard_url = reverse("staff_dashboard")

    def password_step(self, client=None):
        client = client or self.client
        return client.post(self.login_url, {
            "username": self.staff.username, "password": self.password, "next": "/admin/",
        })

    def issue(self, *, reset=False):
        stdout = StringIO()
        call_command("staff_mfa", self.staff.username, reset=reset, ticket="TEST-42", stdout=stdout)
        return stdout.getvalue().strip()

    def enroll(self, now=1_800_000_000):
        grant = self.issue()
        with patch("assessments.staff_mfa.time", return_value=now):
            self.assertRedirects(self.password_step(), self.mfa_url)
            self.assertEqual(self.client.get(self.dashboard_url).status_code, 403)
            setup = self.client.post(self.mfa_url, {"grant": grant})
            seed = setup.context["seed"]
            self.assertTrue(seed)
            self.assertNotIn(seed, str(self.client.session[PENDING]))
            result = self.client.post(self.mfa_url, {"code": pyotp.TOTP(seed).at(now)})
        self.assertTrue(result.has_header("Cache-Control"))
        recovery = result.context["recovery"]
        self.assertEqual(len(recovery), 10)
        profile = StaffMFA.objects.get(user=self.staff)
        self.assertNotIn(seed, profile.encrypted_seed)
        self.assertEqual(profile.recovery_digests, [digest(code) for code in recovery])
        self.assertEqual(profile.grant_digest, "")
        return seed, recovery

    def test_rollout_keeps_legacy_account_available_and_enforcement_blocks_bypass(self):
        self.assertEqual(self.password_step().status_code, 302)
        self.assertEqual(self.client.get(self.dashboard_url).status_code, 200)
        with self.settings(QASSESS_MFA_REQUIRED=True):
            self.assertEqual(self.client.get(self.dashboard_url).status_code, 403)
            self.assertRedirects(self.password_step(), self.mfa_url)
            self.assertContains(self.client.get(self.mfa_url), "Contact the QAssess operator")
            self.assertEqual(self.client.get(self.dashboard_url).status_code, 403)

    def test_enrollment_totp_replay_recovery_and_operator_reset(self):
        now = 1_800_000_000
        seed, recovery = self.enroll(now)
        self.assertEqual(self.client.get(self.dashboard_url).status_code, 200)
        with self.assertRaises(CommandError):
            self.issue()
        self.client.logout()
        with patch("assessments.staff_mfa.time", return_value=now):
            self.password_step()
            result = self.client.post(self.mfa_url, {"code": pyotp.TOTP(seed).at(now)})
            self.assertContains(result, "invalid, expired or already used")
        with patch("assessments.staff_mfa.time", return_value=now + 30):
            response = self.client.post(self.mfa_url, {"code": pyotp.TOTP(seed).at(now + 30)})
            self.assertRedirects(response, "/admin/", fetch_redirect_response=False)
            other = Client()
            self.password_step(other)
            response = other.post(self.mfa_url, {"code": recovery[0]})
            self.assertRedirects(response, "/admin/", fetch_redirect_response=False)
            self.assertEqual(self.client.get(self.dashboard_url).status_code, 403)
            self.password_step()
            response = self.client.post(self.mfa_url, {"code": recovery[0]})
            self.assertContains(response, "invalid, expired or already used")
            reset_grant = self.issue(reset=True)
            self.assertEqual(other.get(self.dashboard_url).status_code, 403)
            self.assertNotEqual(reset_grant, recovery[0])
            self.password_step()
            new_seed = self.client.post(self.mfa_url, {"grant": reset_grant}).context["seed"]
            self.assertNotEqual(new_seed, seed)
            self.assertEqual(self.client.post(self.mfa_url, {"code": pyotp.TOTP(new_seed).at(now + 30)}).status_code, 200)
            self.assertEqual(self.client.get(self.dashboard_url).status_code, 200)
        self.assertEqual(
            list(StaffMFAAudit.objects.order_by("pk").values_list("action", flat=True)),
            ["enrollment_issued", "enrolled", "recovery_used", "reset_issued", "enrolled"],
        )

    def test_expired_grant_and_password_change_and_csrf(self):
        grant = self.issue()
        secure = Client(enforce_csrf_checks=True)
        csrf = secure.get(self.login_url).cookies["csrftoken"].value
        self.assertEqual(secure.post(self.login_url, {
            "username": self.staff.username, "password": self.password, "csrfmiddlewaretoken": csrf,
        }).status_code, 302)
        self.assertEqual(secure.post(self.mfa_url, {"grant": grant}).status_code, 403)
        self.password_step()
        StaffMFA.objects.filter(user=self.staff).update(grant_expires=timezone.now() - timedelta(seconds=1))
        self.assertContains(self.client.post(self.mfa_url, {"grant": grant}), "invalid, expired or already used")
        self.staff.set_password("new synthetic password")
        self.staff.save()
        self.assertRedirects(self.client.get(self.mfa_url), self.login_url)

    def test_brute_force_is_limited_even_across_new_password_challenges(self):
        self.issue()
        self.password_step()
        with patch("config.operations.time", return_value=1800000000):
            for _ in range(9):
                self.assertEqual(self.client.post(self.mfa_url, {"grant": "invalid"}).status_code, 200)
            self.password_step()
            self.assertEqual(self.client.post(self.mfa_url, {"grant": "invalid"}).status_code, 200)
            self.assertEqual(self.client.post(self.mfa_url, {"grant": "invalid"}).status_code, 429)
