from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.core.management import call_command
from django.db import close_old_connections
from django.test import TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient, APITestCase

from .delivery_attempts import start_attempt
from .delivery_security import token_hash
from .exam_services import exam_configuration, publish_exam, replace_questions
from .models import Candidate, CandidateChallenge, Category, Exam, ExamAttempt, ExamInvitation, Question


def published(author, mode, category="EDI", attempts=2):
    category = Category.objects.get(code=category)
    question = Question.objects.create(
        category=category, question_type="true_false", text="Safe question", correct_boolean=True,
        explanation="private explanation", difficulty="easy", marks="2.00",
    )
    now = timezone.now()
    exam = Exam.objects.create(
        title="Delivery exam", category=category, duration_minutes=10, passing_percentage="70",
        max_attempts=attempts, starts_at=now - timedelta(hours=1), ends_at=now + timedelta(hours=1),
        access_mode=mode, distribution={
            key: int(key == Question.Type.BOOLEAN) for key in Question.Type.values
        },
    )
    replace_questions(exam, [question.pk])
    return publish_exam(exam, author)


@override_settings(
    SECURE_SSL_REDIRECT=False, SESSION_COOKIE_SECURE=False, CSRF_COOKIE_SECURE=False,
    QASSESS_EMAIL_ENABLED=False, EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
)
class DeliveryTests(APITestCase):
    identity = {"name": "Verified Candidate", "employee_id": "EMP-DELIVERY", "email": "candidate@example.org", "category": "EDI"}

    @classmethod
    def setUpTestData(cls):
        cls.author = get_user_model().objects.create_superuser("delivery-admin", password="temporary-password")
        cls.open_exam = published(cls.author, Exam.Access.OPEN)
        cls.invited_exam = published(cls.author, Exam.Access.INVITATION)
        cls.other_exam = published(cls.author, Exam.Access.OPEN, category="ACE")

    def setUp(self):
        cache.clear()
        self.staff = APIClient()
        self.staff.force_login(self.author)
        self.candidate = APIClient(enforce_csrf_checks=True)
        self.csrf = self.candidate.get("/api/delivery/session/").data["csrf_token"]

    def post(self, path, body):
        return self.candidate.post("/api/delivery/" + path, body, format="json", HTTP_X_CSRFTOKEN=self.csrf)

    def invitation(self, exam=None, **overrides):
        response = self.staff.post("/api/staff/invitations/", {
            "exam": (exam or self.invited_exam).pk, "email": self.identity["email"],
            "expires_at": (timezone.now() + timedelta(hours=1)).isoformat(), "max_attempts": 1,
        } | overrides, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        return response.data

    def verify(self, identity=None, try_bad=False):
        requested = self.post("verification/request/", identity or self.identity)
        self.assertEqual(requested.status_code, 202, requested.data)
        reference = requested.data["challenge"]
        self.assertNotIn("code", requested.data)
        if try_bad:
            self.assertEqual(self.post("verification/confirm/", {"challenge": reference, "code": "12345678"}).status_code, 400)
        issue = self.staff.post(f"/api/staff/invitations/challenges/{reference}/issue/", {"identity_checked": True}, format="json")
        self.assertEqual(issue.status_code, 200, issue.data)
        challenge = CandidateChallenge.objects.get(pk=reference)
        self.assertNotEqual(challenge.code_hash, issue.data["code"])
        data = {"challenge": reference, "code": issue.data["code"]}
        confirmation = self.post("verification/confirm/", data)
        self.assertEqual(confirmation.status_code, 200, confirmation.data)
        self.assertEqual(self.post("verification/confirm/", data).status_code, 403)

    def begin(self, exam, version=None, key=None):
        return self.post(f"exams/{exam.pk}/start/", {
            "version_id": (version or exam.versions.first()).pk, "start_key": str(key or uuid4()),
        })

    def test_open_details_start_immediately_without_granting_another_browser_access(self):
        path = "/api/delivery/"
        self.assertEqual(self.post("session/open/", self.identity).status_code, 200)
        self.assertFalse(CandidateChallenge.objects.exists())
        self.assertEqual(self.candidate.get(path + "catalogue/").data["exams"][0]["exam_id"], self.open_exam.pk)
        first = self.begin(self.open_exam)
        self.assertEqual(first.status_code, 200)
        first_id = first.data["id"]
        self.assertEqual(self.candidate.get(f"{path}attempts/{first_id}/").status_code, 200)

        other = APIClient(enforce_csrf_checks=True)
        headers = {"HTTP_X_CSRFTOKEN": other.get(path + "session/").data["csrf_token"]}
        self.assertEqual(other.post(path + "session/open/", self.identity, format="json", **headers).status_code, 200)
        self.assertIsNone(other.get(path + "catalogue/").data["active_attempt"])
        self.assertEqual(other.get(f"{path}attempts/{first_id}/").status_code, 404)
        response = other.post(path + f"exams/{self.open_exam.pk}/start/", {
            "start_key": str(uuid4()), "version_id": self.open_exam.versions.first().pk,
        }, format="json", **headers)
        self.assertEqual(response.status_code, 409)

    def test_open_catalogue_identity_ownership_and_safe_payload(self):
        self.assertEqual(self.candidate.get("/api/delivery/catalogue/").status_code, 403)
        self.assertEqual(self.candidate.post("/api/delivery/verification/request/", self.identity, format="json").status_code, 403)
        other = self.other_exam.versions.first()
        other.configuration.pop("access_mode")
        other.save(update_fields=["configuration"])
        self.verify(try_bad=True)
        catalogue = self.candidate.get("/api/delivery/catalogue/").data
        self.assertEqual([row["exam_id"] for row in catalogue["exams"]], [self.open_exam.pk])
        self.assertEqual(self.begin(self.other_exam).status_code, 404)
        self.assertEqual(self.begin(self.invited_exam).status_code, 409)
        started = self.begin(self.open_exam)
        self.assertEqual(started.status_code, 200, started.data)
        payload = started.data
        self.assertEqual(payload["questions"][0]["text"], "Safe question")
        self.assertNotIn("correct_boolean", payload["questions"][0])
        self.assertNotIn("explanation", payload["questions"][0])
        self.assertNotIn("test_cases", payload["questions"][0])
        other_client = APIClient()
        other_candidate = Candidate.objects.create(
            name="Other", employee_id="EMP-OTHER", email="other@example.org", category=self.open_exam.category,
        )
        session = other_client.session
        session["candidate_delivery"] = {"candidate": other_candidate.pk, "category": "EDI", "invitation": None, "expires": timezone.now().timestamp()+600}
        session.save()
        self.assertEqual(other_client.get(f"/api/delivery/attempts/{payload['id']}/").status_code, 404)
        self.assertEqual(self.candidate.get("/api/staff/invitations/").status_code, 403)

    def test_tab_events_are_deduplicated_and_only_visible_to_staff(self):
        self.assertEqual(self.post("session/open/", self.identity).status_code, 200)
        started = self.begin(self.open_exam)
        attempt_id = started.data["id"]
        url = f"/api/delivery/attempts/{attempt_id}/"
        event_id = str(uuid4())
        for _ in range(2):
            response = self.candidate.patch(url, {"tab_events": [event_id], "tab_returns": [event_id]}, format="json", HTTP_X_CSRFTOKEN=self.csrf)
            self.assertEqual(response.status_code, 200)
            self.assertNotIn("tab_events", response.data)
        self.assertEqual(self.post(f"attempts/{attempt_id}/", {}).status_code, 200)
        detail = self.staff.get(f"/api/staff/evaluations/{attempt_id}/")
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(len(detail.data["tab_switches"]), 1)
        self.assertIsNotNone(detail.data["tab_switches"][0]["returned_at"])

    def test_integrity_threshold_submits_once_from_the_published_policy(self):
        version = self.open_exam.versions.first()
        version.configuration["integrity_policy"] = {"detect_tab_switches": True, "submission_threshold": 2}
        version.save(update_fields=["configuration"])
        self.open_exam.integrity_policy = {"detect_tab_switches": False}
        self.open_exam.save(update_fields=["integrity_policy"])
        self.assertEqual(self.post("session/open/", self.identity).status_code, 200)
        attempt_id = self.begin(self.open_exam).data["id"]
        url = f"/api/delivery/attempts/{attempt_id}/"
        event_id = str(uuid4())
        response = self.candidate.patch(url, {"tab_events": [event_id]}, format="json", HTTP_X_CSRFTOKEN=self.csrf)
        self.assertFalse(response.data["submitted"])
        for _ in range(2):
            response = self.candidate.patch(url, {"tab_returns": [event_id]}, format="json", HTTP_X_CSRFTOKEN=self.csrf)
            self.assertFalse(response.data["submitted"])
            self.assertEqual(response.data["counted_tab_switches"], 1)
        second_id = str(uuid4())
        for _ in range(2):
            response = self.candidate.patch(
                url, {"tab_events": [second_id], "tab_returns": [second_id]}, format="json", HTTP_X_CSRFTOKEN=self.csrf,
            )
            self.assertTrue(response.data["submitted"])
            self.assertTrue(response.data["integrity_submitted"])
        attempt = ExamAttempt.objects.get(pk=attempt_id)
        self.assertEqual(attempt.submission_reason, "integrity")
        self.assertTrue(attempt.tab_events[event_id]["counted"])
        self.assertEqual(attempt.evaluation.audit_logs.filter(action="integrity_submission").count(), 1)

    def test_live_integrity_monitor_requires_staff_and_published_opt_in(self):
        url = "/api/staff/evaluations/live/"
        version = self.open_exam.versions.first()
        version.configuration["integrity_policy"] = {"live_monitoring": True}
        version.save(update_fields=["configuration"])
        self.assertEqual(self.post("session/open/", self.identity).status_code, 200)
        attempt_id = self.begin(self.open_exam).data["id"]
        self.assertEqual(self.candidate.get(url).status_code, 403)
        rows = self.staff.get(url).data["results"]
        self.assertEqual([row["id"] for row in rows], [attempt_id])
        self.assertNotIn("answers", rows[0])
        self.post(f"attempts/{attempt_id}/", {})
        self.assertEqual(self.staff.get(url).data["results"], [])

    def test_snapshot_is_limited_to_staff_and_published_retention(self):
        from base64 import b64encode
        from io import BytesIO

        from PIL import Image

        version = self.open_exam.versions.first()
        version.configuration["integrity_policy"] = {
            "require_camera": True, "snapshot_interval": 30, "snapshot_retention_days": 1,
        }
        version.save(update_fields=["configuration"])
        self.assertEqual(self.post("session/open/", self.identity).status_code, 200)
        attempt_id = self.begin(self.open_exam).data["id"]
        upload = f"/api/delivery/attempts/{attempt_id}/"
        headers = {"HTTP_X_CSRFTOKEN": self.csrf}
        bad = self.candidate.patch(upload, {"snapshot": "bm90LWEtanBlZw=="}, format="json", **headers)
        self.assertEqual(bad.status_code, 400)
        buffer = BytesIO()
        Image.new("RGB", (20, 20)).save(buffer, format="JPEG")
        payload = {"snapshot": b64encode(buffer.getvalue()).decode()}
        for _ in range(2):
            self.assertEqual(self.candidate.patch(upload, payload, format="json", **headers).status_code, 200)
        snapshot = ExamAttempt.objects.get(pk=attempt_id).integrity_snapshots.get()
        self.assertEqual(snapshot.expires_at - snapshot.captured_at, timedelta(days=1))
        self.post(f"attempts/{attempt_id}/", {})
        download = f"/api/staff/evaluations/{attempt_id}/snapshots/{snapshot.pk}/"
        self.assertEqual(self.candidate.get(download).status_code, 403)
        self.assertEqual(self.staff.get(download)["Content-Type"], "image/jpeg")
        snapshot.expires_at = timezone.now()
        snapshot.save(update_fields=["expires_at"])
        self.assertEqual(self.staff.get(download).status_code, 404)

    def test_manual_bundle_rotates_and_consumes_the_code_once(self):
        invitation = self.invitation()
        url = f"/api/staff/invitations/{invitation['id']}/bundle/"
        self.assertEqual(self.staff.post(url, {}, format="json").status_code, 400)
        response = self.staff.post(url, {"identity_checked": True}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.post("invitation/exchange/", {"token": invitation["link"].split("#")[1]}).status_code, 404)
        self.assertEqual(self.post("invitation/exchange/", {"token": response.data["link"].split("#")[1]}).status_code, 200)
        requested = self.post("verification/request/", self.identity)
        self.assertEqual(requested.status_code, 202)
        code = {"challenge": requested.data["challenge"], "code": response.data["code"]}
        self.assertEqual(self.post("verification/confirm/", code).status_code, 200)
        self.assertEqual(self.post("verification/confirm/", code).status_code, 403)
        self.assertEqual(ExamInvitation.objects.get(pk=invitation["id"]).bundle_code_hash, "")

    def test_invitation_token_restriction_rotation_and_pinned_version(self):
        created = self.invitation()
        another = self.invitation()
        self.assertNotEqual(created["link"], another["link"])
        old_token = created["link"].split("#")[1]
        invitation = ExamInvitation.objects.get(pk=created["id"])
        self.assertEqual(invitation.token_hash, token_hash(old_token))
        self.assertNotIn("token_hash", created)
        self.assertNotIn("link", self.staff.get("/api/staff/invitations/").data["results"][0])
        old_version = invitation.version
        self.invited_exam.state = Exam.State.DRAFT
        self.invited_exam.save(update_fields=["state"])
        publish_exam(self.invited_exam, self.author)
        rotated = self.staff.post(f"/api/staff/invitations/{invitation.pk}/reissue/", {}, format="json").data
        self.assertEqual(self.post("invitation/exchange/", {"token": old_token}).status_code, 404)
        new = rotated["link"].split("#")[1]
        self.assertEqual(self.post("invitation/exchange/", {"token": new}).status_code, 200)
        invitation.refresh_from_db()
        self.assertEqual(invitation.status, "pending")
        self.assertTrue(self.candidate.get("/api/delivery/session/").data["invited"])
        wrong = self.post("verification/request/", self.identity | {"email": "wrong@example.org"})
        self.assertEqual(wrong.status_code, 400)
        self.verify()
        invitation.refresh_from_db()
        self.assertEqual(invitation.status, "opened")
        self.assertEqual(invitation.candidate.email, self.identity["email"])
        self.assertEqual(self.candidate.get("/api/delivery/catalogue/").data["exams"][0]["version_id"], old_version.pk)
        record = self.begin(self.invited_exam, old_version).data
        self.assertEqual(ExamAttempt.objects.get(pk=record["id"]).version_id, old_version.pk)
        self.assertEqual(self.post(f"attempts/{record['id']}/", {}).status_code, 200)
        self.assertEqual(self.begin(self.invited_exam, old_version).status_code, 409)
        invitation.refresh_from_db()
        self.assertEqual((invitation.status, invitation.attempts_used), ("completed", 1))

    def test_revoked_or_expired_invitation_rejects_exchange(self):
        first = self.invitation()
        second = self.invitation()
        ExamInvitation.objects.filter(pk=first["id"]).update(expires_at=timezone.now() - timedelta(seconds=1))
        self.staff.post(f"/api/staff/invitations/{second['id']}/revoke/", {}, format="json")
        for item in (first, second):
            self.assertEqual(self.post("invitation/exchange/", {"token": item["link"].split("#")[1]}).status_code, 404)

    def test_revoke_after_proof_still_blocks_start(self):
        created = self.invitation()
        self.post("invitation/exchange/", {"token": created["link"].split("#")[1]})
        self.verify()
        self.staff.post(f"/api/staff/invitations/{created['id']}/revoke/", {}, format="json")
        self.assertEqual(self.begin(self.invited_exam).status_code, 409)

    def test_autosave_recovery_deadline_and_idempotency(self):
        self.verify()
        key = uuid4()
        record = self.begin(self.open_exam, key=key).data
        self.assertEqual(self.begin(self.open_exam, key=key).data["id"], record["id"])
        path = f"/api/delivery/attempts/{record['id']}/"
        question_id = str(record["questions"][0]["id"])
        answer = {question_id: {"value": False, "review": True, "revision": 1}}
        response = self.candidate.patch(path, {"answers": answer}, format="json", HTTP_X_CSRFTOKEN=self.csrf)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(self.candidate.get(path).data["answers"], answer)
        ExamAttempt.objects.filter(pk=record["id"]).update(deadline=timezone.now() - timedelta(seconds=1))
        call_command("expire_exam_attempts")
        self.assertTrue(self.candidate.get(path).data["submitted"])
        late = self.post(f"attempts/{record['id']}/", {"answers": {question_id: {"value": True, "review": False, "revision": 2}}})
        self.assertTrue(late.data["submitted"])
        original = ExamAttempt.objects.get(pk=record["id"])
        self.assertEqual(original.answers, answer)
        self.assertEqual(original.submission_reason, "deadline")
        self.assertEqual(self.begin(self.open_exam, key=key).data["id"], record["id"])
        second = self.begin(self.open_exam).data
        self.post(f"attempts/{second['id']}/", {})
        self.assertEqual(self.begin(self.open_exam).status_code, 409)

    @override_settings(QASSESS_EMAIL_ENABLED=True)
    def test_email_proof_and_delivery_acceptance_failure(self):
        requested = self.post("verification/request/", self.identity)
        self.assertEqual(requested.data["delivery"], "email")
        code = mail.outbox[-1].body.split()[4].rstrip(".")
        self.assertEqual(self.post("verification/confirm/", {"challenge": requested.data["challenge"], "code": code}).status_code, 200)
        invitation = self.invitation()
        url = f"/api/staff/invitations/{invitation['id']}/resend/"
        self.assertEqual(self.staff.post(url, {}, format="json").data["delivery_state"], "pending_delivery")
        with patch("assessments.invitation_views.send_message", return_value=False):
            self.assertEqual(self.staff.post(url, {}, format="json").data["delivery_state"], "failed")


class ConcurrentDeliveryTests(TransactionTestCase):
    def setUp(self):
        for code in ("EDI", "ACE", "API", "Fullstack", "DHL"):
            Category.objects.get_or_create(code=code, defaults={"label": code})

    def test_concurrent_invitation_starts_share_one_attempt(self):
        actor = get_user_model().objects.create_user("concurrent-author")
        exam = published(actor, Exam.Access.INVITATION)
        candidate = Candidate.objects.create(name="Concurrent", employee_id="CONCURRENT", email="concurrent@example.org", category=exam.category)
        version = exam.versions.first()
        invitation = ExamInvitation.objects.create(
            version=version, candidate=candidate, email=candidate.email, token_hash=token_hash("concurrent-test"),
            expires_at=timezone.now()+timedelta(minutes=30), max_attempts=1,
        )
        identity = {"candidate": candidate.pk, "category": "EDI", "invitation": invitation.pk, "invitation_hash": invitation.token_hash}
        gate = Barrier(2)
        def start():
            close_old_connections()
            try:
                gate.wait(timeout=5)
                return start_attempt(identity, exam.pk, uuid4(), version.pk).pk
            finally:
                close_old_connections()
        with ThreadPoolExecutor(max_workers=2) as pool:
            first, second = list(pool.map(lambda _: start(), range(2)))
        self.assertEqual(first, second)
        invitation.refresh_from_db()
        self.assertEqual(invitation.attempts_used, 1)
