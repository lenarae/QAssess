from django.contrib import admin
from django.urls import include, path
from assessments.staff_mfa import StaffLogin, challenge

urlpatterns = [
    path("django-admin/login/", StaffLogin.as_view(), name="staff_login"),
    path("django-admin/mfa/", challenge, name="staff_mfa"),
    path("django-admin/", admin.site.urls),
    path("api/", include("assessments.urls")),
]
