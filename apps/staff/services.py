"""Tabel va maosh: ishga qabul qilingan ustozga har kuni avtomatik tabel yoziladi."""

import calendar
from datetime import date
from decimal import Decimal

from django.db import transaction

from .models import CalendarException, Employee, Payroll, Timesheet, WeeklySchedule


def is_workday(d: date, branch) -> bool:
    exc = CalendarException.objects.filter(date=d, branch=branch).first() or CalendarException.objects.filter(date=d, branch=None).first()
    if exc:
        return exc.is_workday
    schedule = WeeklySchedule.objects.filter(branch=branch).first() or WeeklySchedule.objects.filter(branch=None).first() or WeeklySchedule()
    return schedule.is_workday(d)


@transaction.atomic
def fill_timesheet(d: date) -> int:
    """Kunlik vazifa: barcha faol xodimlarga shu kun uchun tabel yozadi (agar hali yozilmagan bo'lsa)."""
    created = 0
    for emp in Employee.objects.filter(hired_on__lte=d).exclude(fired_on__lt=d):
        workday = is_workday(d, emp.branch)
        _, was_created = Timesheet.objects.get_or_create(
            employee=emp, date=d,
            defaults={"status": Timesheet.Status.WORKED if workday else Timesheet.Status.DAY_OFF, "hours": 8 if workday else 0},
        )
        created += was_created
    return created


@transaction.atomic
def calculate_payroll(employee: Employee, year: int, month: int) -> Payroll:
    first = date(year, month, 1)
    days = [date(year, month, n) for n in range(1, calendar.monthrange(year, month)[1] + 1)]
    work_days = sum(1 for d in days if is_workday(d, employee.branch))
    rows = Timesheet.objects.filter(employee=employee, date__year=year, date__month=month, status=Timesheet.Status.WORKED)
    worked_days = rows.count()
    hours = sum((r.hours for r in rows), Decimal(0))
    if employee.pay_type == Employee.PayType.MONTHLY:
        accrued = (employee.rate * worked_days / work_days) if work_days else Decimal(0)
    elif employee.pay_type == Employee.PayType.DAILY:
        accrued = employee.rate * worked_days
    else:
        accrued = employee.rate * hours
    payroll, _ = Payroll.objects.update_or_create(
        employee=employee, month=first,
        defaults={"work_days": work_days, "worked_days": worked_days, "accrued": accrued.quantize(Decimal("0.01"))},
    )
    return payroll
