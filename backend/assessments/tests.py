from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from rest_framework.test import APITestCase

from .models import Candidate, Category
from .views import CandidateRegistrationThrottle


@override_settings(SECURE_SSL_REDIRECT=False)
class CandidateRegistrationTests(APITestCase):
    payload = {
        "name": " Example Candidate ",
        "employee_id": " emp-101 ",
        "email": " Person@example.com ",
        "category": "EDI",
    }

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.url = reverse("register_candidate")

    def test_categories_are_seeded_and_public(self):
        response = self.client.get(reverse("categories"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [category["code"] for category in response.json()],
            ["EDI", "ACE", "API", "Fullstack", "DHL"],
        )

    def test_registration_persists_normalized_fields(self):
        response = self.client.post(self.url, self.payload, format="json")
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.json(), {"detail": "Registration received."})
        candidate = Candidate.objects.get()
        self.assertEqual(candidate.name, "Example Candidate")
        self.assertEqual(candidate.employee_id, "EMP-101")
        self.assertEqual(candidate.email, "person@example.com")
        self.assertEqual(candidate.category.code, "EDI")

    def test_invalid_fields_are_rejected(self):
        response = self.client.post(
            self.url,
            {"name": " ", "employee_id": " ", "email": "invalid", "category": "UNKNOWN"},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(set(response.json()), {"name", "employee_id", "email", "category"})
        self.assertFalse(Candidate.objects.exists())

    def test_duplicate_employee_id_or_email_does_not_overwrite_existing_data(self):
        original = Candidate.objects.create(
            name="Original Candidate",
            employee_id="Emp-101",
            email="Person@Example.com",
            category=Category.objects.get(code="DHL"),
        )
        for changes in ({"email": "other@example.com"}, {"employee_id": "EMP-102"}, {}):
            with self.subTest(changes=changes):
                response = self.client.post(self.url, self.payload | changes, format="json")
                self.assertEqual(response.status_code, 202)
                self.assertEqual(response.json(), {"detail": "Registration received."})
        self.assertEqual(Candidate.objects.count(), 1)
        original.refresh_from_db()
        self.assertEqual(original.name, "Original Candidate")
        self.assertEqual(original.category.code, "DHL")

    def test_registration_throttle(self):
        with patch.dict(CandidateRegistrationThrottle.THROTTLE_RATES, candidate_registration="1/hour"):
            self.assertEqual(self.client.post(self.url, self.payload, format="json").status_code, 202)
            self.assertEqual(self.client.post(self.url, self.payload, format="json").status_code, 429)


@override_settings(SECURE_SSL_REDIRECT=False, SESSION_COOKIE_SECURE=False, CSRF_COOKIE_SECURE=False)
class StaffAdminTests(TestCase):
    credentials = {"username": "reviewer", "password": "test-staff-password"}

    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.staff = users.create_user(**cls.credentials, is_staff=True)
        cls.non_staff = users.create_user(username="regular")
        cls.candidate = Candidate.objects.create(
            name="Example Candidate",
            employee_id="EMP-101",
            email="person@example.com",
            category=Category.objects.get(code="EDI"),
        )

    def test_anonymous_and_non_staff_are_redirected(self):
        url = reverse("admin:assessments_candidate_changelist")
        self.assertEqual(self.client.get(url).status_code, 302)
        self.client.force_login(self.non_staff)
        self.assertEqual(self.client.get(url).status_code, 302)

    def test_staff_requires_view_permission(self):
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(reverse("admin:assessments_candidate_changelist")).status_code, 403)

    def test_dashboard_rejects_anonymous_and_non_staff_users(self):
        url = reverse("staff_dashboard")
        self.assertEqual(self.client.get(url).status_code, 403)
        self.client.force_login(self.non_staff)
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_dashboard_filters_totals_by_staff_permissions(self):
        url = reverse("staff_dashboard")
        self.client.force_login(self.staff)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.json()["candidate_count"])
        self.assertIsNone(response.json()["category_count"])

        self.staff.user_permissions.add(Permission.objects.get(codename="view_candidate"))
        response = self.client.get(url)
        self.assertEqual(response.json()["candidate_count"], 1)
        self.assertIsNone(response.json()["category_count"])
        self.assertIn("no-store", response["Cache-Control"])

    def test_staff_record_lists_require_their_own_permissions(self):
        candidates = reverse("staff_candidates")
        categories = reverse("staff_categories")
        for user in (None, self.non_staff, self.staff):
            if user:
                self.client.force_login(user)
            for url in (candidates, categories):
                self.assertEqual(self.client.get(url).status_code, 403)

        self.staff.user_permissions.add(Permission.objects.get(codename="view_candidate"))
        response = self.client.get(candidates, {"search": "EMP-101"})
        self.assertEqual(response.json()["results"][0]["employee_id"], "EMP-101")
        self.assertIn("no-store", response["Cache-Control"])
        self.assertEqual(self.client.get(candidates, {"search": "missing"}).json()["count"], 0)
        self.assertEqual(self.client.get(categories).status_code, 403)
        self.staff.user_permissions.add(Permission.objects.get(codename="view_category"))
        self.assertIn("EDI", {row["code"] for row in self.client.get(categories).json()})

    def test_staff_logout_requires_csrf_and_ends_the_session(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.staff)
        dashboard_url = reverse("staff_dashboard")
        logout_url = reverse("staff_logout")
        token = client.get(dashboard_url).json()["csrf_token"]
        self.assertEqual(client.post(logout_url).status_code, 403)
        self.assertEqual(client.post(logout_url, HTTP_X_CSRFTOKEN=token).status_code, 204)
        self.assertEqual(client.get(dashboard_url).status_code, 403)

    def test_staff_updates_own_preferences_and_category_permissions(self):
        url = "/api/staff/settings/"
        self.assertEqual(self.client.get(url).status_code, 403)
        self.client.force_login(self.staff)
        data = {
            "first_name": "Reviewer", "last_name": "", "email": "reviewer@example.org",
            "departments": ["EDI"], "evaluation_alerts": False, "invitation_alerts": True,
        }
        self.assertEqual(self.client.patch(url, data, content_type="application/json").status_code, 200)
        self.assertEqual(self.client.get(url).json()["departments"], ["EDI"])
        self.assertEqual(self.client.get("/api/staff/alerts/").json(), [])
        category_url = "/api/staff/categories/create/"
        self.assertEqual(self.client.post(category_url, {"code": "QA", "label": "Quality"}).status_code, 403)
        self.staff.user_permissions.add(Permission.objects.get(codename="add_category"))
        self.assertEqual(self.client.post(category_url, {"code": "QA", "label": "Quality"}).status_code, 201)

    def test_staff_password_change_updates_the_database_and_keeps_session(self):
        self.client.force_login(self.staff)
        url = "/api/staff/settings/credentials/"
        new_password = "R8!gS2@Lq9#vK4pW3"

        rejected = self.client.post(url, {
            "current_password": "wrong-current-password", "new_password": new_password,
        }, content_type="application/json")
        self.assertEqual(rejected.status_code, 400)
        self.staff.refresh_from_db()
        self.assertTrue(self.staff.check_password(self.credentials["password"]))

        response = self.client.post(url, {
            "current_password": self.credentials["password"], "new_password": new_password,
        }, content_type="application/json")
        self.assertEqual(response.status_code, 200)
        self.staff.refresh_from_db()
        self.assertTrue(self.staff.check_password(new_password))
        self.assertEqual(self.client.get("/api/staff/dashboard/").status_code, 200)

    def test_staff_login_checks_csrf_and_grants_read_only_access(self):
        self.staff.user_permissions.add(Permission.objects.get(codename="view_candidate"))
        client = Client(enforce_csrf_checks=True)
        login_url = reverse("admin:login")
        list_url = reverse("admin:assessments_candidate_changelist")
        login_page = client.get(login_url, {"next": "/admin/"})
        self.assertContains(login_page, "Staff sign in | QAssess")
        self.assertContains(login_page, 'name="next" value="/admin/"')
        self.assertEqual(client.post(login_url, self.credentials).status_code, 403)
        csrf = client.cookies["csrftoken"].value
        result = client.post(
            login_url, self.credentials | {"csrfmiddlewaretoken": csrf, "next": "/admin/"}
        )
        self.assertRedirects(result, "/admin/", fetch_redirect_response=False)
        self.assertContains(client.get(list_url), self.candidate.email)
        self.assertEqual(client.get(reverse("admin:assessments_candidate_add")).status_code, 403)
        self.assertEqual(
            client.get(reverse("admin:assessments_candidate_delete", args=[self.candidate.pk])).status_code,
            403,
        )
        change_url = reverse("admin:assessments_candidate_change", args=[self.candidate.pk])
        csrf = client.cookies["csrftoken"].value
        self.assertEqual(client.post(change_url, {"csrfmiddlewaretoken": csrf}).status_code, 403)
