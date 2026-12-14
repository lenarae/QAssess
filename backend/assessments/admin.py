from django.contrib import admin

from .models import Candidate, Category

admin.site.login_template = "assessments/staff_login.html"


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ("code", "label")
    readonly_fields = ("code", "label")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Candidate)
class CandidateAdmin(admin.ModelAdmin):
    list_display = ("name", "employee_id", "email", "category", "created_at")
    list_filter = ("category",)
    search_fields = ("name", "employee_id", "email")
    list_select_related = ("category",)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
