from django.contrib import admin

from .models import Category, Enrollment, Group, GroupTransfer, Student


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ("code", "default_price", "duration_months")


@admin.register(Group)
class GroupAdmin(admin.ModelAdmin):
    list_display = ("number", "branch", "category", "start_date", "price", "status")
    list_filter = ("branch", "category", "status")
    search_fields = ("number",)


@admin.register(Student)
class StudentAdmin(admin.ModelAdmin):
    list_display = ("last_name", "first_name", "phone", "pinfl")
    search_fields = ("last_name", "first_name", "phone", "pinfl", "passport")


@admin.register(Enrollment)
class EnrollmentAdmin(admin.ModelAdmin):
    list_display = ("student", "group", "price", "discount", "status", "debt_display")
    list_filter = ("status", "group__branch")
    readonly_fields = ("carried_over",)

    @admin.display(description="Qarz")
    def debt_display(self, obj):
        return obj.debt


admin.site.register(GroupTransfer)
