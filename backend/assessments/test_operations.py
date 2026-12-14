from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from config.operations import bucket, client_address
from .models import ReportExport
from .report_exports import claim_export, recover_exports, update_claim


@override_settings(
    SECURE_SSL_REDIRECT=False, SESSION_COOKIE_SECURE=False, CSRF_COOKIE_SECURE=False,
    QASSESS_STAFF_IDLE_SECONDS=1800, QASSESS_STAFF_MAX_AGE_SECONDS=43200,
    MIDDLEWARE=["config.operations.RequestEvents", *settings.MIDDLEWARE, "config.operations.StaffSessionPolicy"],
)
class OperationalSecurityTests(TestCase):
    def setUp(self):
        cache.clear()
        self.staff = get_user_model().objects.create_user("operations-reviewer", is_staff=True)

    def test_login_limits_and_redacts_credentials(self):
        with self.assertLogs("qassess", level="INFO") as logs:
            for _ in range(8):
                result = self.client.post(reverse("admin:login"), {"username": "operations-reviewer", "password": "private-input"})
                self.assertEqual(result.status_code, 200)
            result = self.client.post(reverse("admin:login"), {"username": "operations-reviewer", "password": "private-input"})
        self.assertEqual(result.status_code, 429)
        self.assertIn("X-Request-ID", result)
        self.assertIn("staff_login_throttled", "\n".join(logs.output))
        self.assertNotIn("private-input", "\n".join(logs.output))
        self.assertNotIn("operations-reviewer", "\n".join(logs.output))

    def test_staff_idle_timeout_and_deactivation(self):
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(reverse("staff_dashboard")).status_code, 200)
        session = self.client.session
        session["staff_seen"] = int(timezone.now().timestamp()) - 1900
        session.save()
        self.assertEqual(self.client.get(reverse("staff_dashboard")).status_code, 403)
        self.client.force_login(self.staff)
        self.staff.is_active = False
        self.staff.save(update_fields=["is_active"])
        self.assertEqual(self.client.get(reverse("staff_dashboard")).status_code, 403)

    def test_proxy_address_uses_only_the_configured_trust_boundary(self):
        request = RequestFactory().get("/", HTTP_X_FORWARDED_FOR="203.0.113.10",
                                      HTTP_X_QASSESS_CLIENT_IP="192.0.2.8", REMOTE_ADDR="127.0.0.1")
        self.assertEqual(client_address(request), "127.0.0.1")
        with self.settings(QASSESS_TRUST_EDGE_IP=True):
            self.assertEqual(client_address(request), "192.0.2.8")
        self.assertTrue(bucket("test", "client", 60, 1))
        self.assertFalse(bucket("test", "client", 60, 1))

    def test_export_reclaims_abandoned_work_and_fences_old_claim(self):
        job = ReportExport.objects.create(requested_by=self.staff, kind="exam", file_format="csv")
        first = claim_export()
        self.assertEqual(first.pk, job.pk)
        self.assertIsNone(claim_export())
        old = timezone.now() - timedelta(minutes=11)
        ReportExport.objects.filter(pk=job.pk).update(updated_at=old)
        self.assertEqual(recover_exports(timezone.now()), (1, 0))
        second = claim_export()
        self.assertEqual(second.attempts, 2)
        self.assertEqual(update_claim(first, status="ready", payload=b"stale"), 0)
        self.assertEqual(update_claim(second, status="ready", payload=b"current"), 1)
        self.assertEqual(bytes(ReportExport.objects.get(pk=job.pk).payload), b"current")
        ReportExport.objects.filter(pk=job.pk).update(status="running", attempts=3, updated_at=old)
        self.assertEqual(recover_exports(timezone.now()), (0, 1))
        self.assertEqual(ReportExport.objects.get(pk=job.pk).status, "failed")
