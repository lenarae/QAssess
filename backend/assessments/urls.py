from django.urls import include, path
from rest_framework.routers import SimpleRouter

from . import delivery_views, staff_preferences, views
from .exam_views import ExamViewSet
from .evaluation_views import EvaluationViewSet
from .invitation_views import InvitationViewSet
from .question_views import QuestionViewSet
from .reporting_views import ReportingViewSet

router = SimpleRouter()
router.register("staff/questions", QuestionViewSet, basename="staff-question")
router.register("staff/exams", ExamViewSet, basename="staff-exam")
router.register("staff/invitations", InvitationViewSet, basename="staff-invitation")
router.register("staff/evaluations", EvaluationViewSet, basename="staff-evaluation")
router.register("staff/reporting", ReportingViewSet, basename="staff-reporting")

urlpatterns = [
    path("staff/settings/", staff_preferences.profile),
    path("staff/settings/credentials/", staff_preferences.credentials),
    path("staff/alerts/", staff_preferences.alerts),
    path("staff/categories/create/", staff_preferences.change_category),
    path("staff/categories/<int:pk>/", staff_preferences.change_category),
    path("health/", views.health, name="health"),
    path("ready/", views.readiness, name="readiness"),
    path("categories/", views.categories, name="categories"),
    path("candidates/register/", views.register_candidate, name="register_candidate"),
    path("staff/dashboard/", views.staff_dashboard, name="staff_dashboard"),
    path("staff/candidates/", views.staff_candidates, name="staff_candidates"),
    path("staff/candidates/bulk/", views.staff_candidates_bulk, name="staff_candidates_bulk"),
    path("staff/candidates/import/", views.staff_candidates_import, name="staff_candidates_import"),
    path("staff/candidates/export/", views.staff_candidates_export, name="staff_candidates_export"),
    path("staff/candidates/<int:pk>/", views.staff_candidate_detail, name="staff_candidate_detail"),
    path("staff/categories/", views.staff_categories, name="staff_categories"),
    path("staff/logout/", views.staff_logout, name="staff_logout"),
    path("delivery/session/", delivery_views.delivery_session),
    path("delivery/session/open/", delivery_views.start_open_session),
    path("delivery/session/end/", delivery_views.end_delivery_session),
    path("delivery/invitation/exchange/", delivery_views.exchange_invitation),
    path("delivery/verification/request/", delivery_views.request_verification),
    path("delivery/verification/confirm/", delivery_views.verify_identity),
    path("delivery/catalogue/", delivery_views.catalogue),
    path("delivery/exams/<int:exam_id>/start/", delivery_views.begin_attempt),
    path("delivery/attempts/<uuid:attempt_id>/", delivery_views.attempt),
    path("", include(router.urls)),
]
