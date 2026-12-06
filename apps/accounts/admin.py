from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from .models import Branch, Role, User


@admin.register(Branch)
class BranchAdmin(admin.ModelAdmin):
    list_display = ("name", "is_central", "phone", "is_active")


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    list_display = ("username", "get_full_name", "role", "branch", "telegram_id", "is_active")
    list_filter = ("role", "branch", "is_active")
    fieldsets = BaseUserAdmin.fieldsets + (("Avtomaktab", {"fields": ("role", "branch", "phone", "telegram_id")}),)


@admin.register(Role)
class RoleAdmin(admin.ModelAdmin):
    list_display = ("name", "code")
