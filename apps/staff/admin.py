from django.contrib import admin

from .models import CalendarException, Employee, Payroll, Timesheet, WeeklySchedule


@admin.register(Employee)
class EmployeeAdmin(admin.ModelAdmin):
    list_display = ("full_name", "position", "branch", "hired_on", "pay_type", "rate")
    list_filter = ("branch", "position")


@admin.register(Timesheet)
class TimesheetAdmin(admin.ModelAdmin):
    list_display = ("date", "employee", "status", "hours", "auto")
    list_filter = ("status", "employee__branch")
    date_hierarchy = "date"


admin.site.register(WeeklySchedule)
admin.site.register(CalendarException)
admin.site.register(Payroll)
