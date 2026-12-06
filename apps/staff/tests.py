from datetime import date
from decimal import Decimal

from django.test import TestCase

from apps.accounts.models import Branch

from .models import CalendarException, Employee, Timesheet, WeeklySchedule
from .services import calculate_payroll, fill_timesheet


class TimesheetTests(TestCase):
    def setUp(self):
        self.branch = Branch.objects.create(name="Filial 1")
        WeeklySchedule.objects.create(branch=None, saturday=False, sunday=False)
        self.emp = Employee.objects.create(full_name="Karimov Anvar", branch=self.branch, hired_on=date(2026, 12, 1), rate=Decimal("6000000"))

    def test_auto_timesheet_respects_rest_days_and_holidays(self):
        CalendarException.objects.create(date=date(2026, 12, 8), is_workday=False, comment="Konstitutsiya kuni")
        for day in range(1, 32):
            fill_timesheet(date(2026, 12, day))
        rows = Timesheet.objects.filter(employee=self.emp)
        self.assertEqual(rows.count(), 31)
        self.assertEqual(rows.get(date=date(2026, 12, 6)).status, Timesheet.Status.DAY_OFF)  # yakshanba
        self.assertEqual(rows.get(date=date(2026, 12, 8)).status, Timesheet.Status.DAY_OFF)  # bayram
        payroll = calculate_payroll(self.emp, 2026, 12)
        self.assertEqual(payroll.worked_days, payroll.work_days)
        self.assertEqual(payroll.accrued, Decimal("6000000.00"))
