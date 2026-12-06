from django.conf import settings
from django.db import models

from apps.accounts.models import Branch
from apps.students.models import MONEY


class Employee(models.Model):
    class PayType(models.TextChoices):
        MONTHLY = "monthly", "Oylik"
        DAILY = "daily", "Kunlik"
        HOURLY = "hourly", "Soatlik"

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="employee")
    full_name = models.CharField("F.I.Sh.", max_length=160)
    position = models.CharField("Lavozim", max_length=80, default="Ustoz")
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name="employees")
    hired_on = models.DateField("Ishga kirgan sana")
    fired_on = models.DateField("Ishdan ketgan sana", null=True, blank=True)
    pay_type = models.CharField(max_length=10, choices=PayType.choices, default=PayType.MONTHLY)
    rate = models.DecimalField("Stavka", **MONEY)

    class Meta:
        verbose_name = "Xodim (ustoz)"
        verbose_name_plural = "Xodimlar (ustozlar)"

    def __str__(self):
        return self.full_name


class WeeklySchedule(models.Model):
    """Admin sozlamasi: haftaning qaysi kunlari ish kuni (filial bo'yicha yoki umumiy)."""

    branch = models.OneToOneField(Branch, on_delete=models.CASCADE, null=True, blank=True)
    monday = models.BooleanField("Dushanba", default=True)
    tuesday = models.BooleanField("Seshanba", default=True)
    wednesday = models.BooleanField("Chorshanba", default=True)
    thursday = models.BooleanField("Payshanba", default=True)
    friday = models.BooleanField("Juma", default=True)
    saturday = models.BooleanField("Shanba", default=True)
    sunday = models.BooleanField("Yakshanba", default=False)

    class Meta:
        verbose_name = "Haftalik ish jadvali"
        verbose_name_plural = "Haftalik ish jadvallari"

    def is_workday(self, d) -> bool:
        return [self.monday, self.tuesday, self.wednesday, self.thursday, self.friday, self.saturday, self.sunday][d.weekday()]


class CalendarException(models.Model):
    """Bayram yoki qo'shimcha ish kuni (haftalik jadvaldan ustun)."""

    date = models.DateField()
    branch = models.ForeignKey(Branch, on_delete=models.CASCADE, null=True, blank=True)
    is_workday = models.BooleanField(default=False)
    comment = models.CharField(max_length=120, blank=True)

    class Meta:
        verbose_name = "Bayram / maxsus kun"
        verbose_name_plural = "Bayramlar va maxsus kunlar"
        constraints = [models.UniqueConstraint(fields=["date", "branch"], name="unique_calendar_exception")]


class Timesheet(models.Model):
    class Status(models.TextChoices):
        WORKED = "worked", "Ishladi"
        DAY_OFF = "day_off", "Dam"
        SICK = "sick", "Kasal"
        ABSENT = "absent", "Kelmadi"
        VACATION = "vacation", "Ta'til"

    employee = models.ForeignKey(Employee, on_delete=models.CASCADE, related_name="timesheet")
    date = models.DateField()
    status = models.CharField(max_length=10, choices=Status.choices)
    hours = models.DecimalField(max_digits=4, decimal_places=1, default=8)
    auto = models.BooleanField("Avtomatik yozilgan", default=True)

    class Meta:
        verbose_name = "Tabel yozuvi"
        verbose_name_plural = "Tabel"
        constraints = [models.UniqueConstraint(fields=["employee", "date"], name="one_timesheet_row_per_day")]


class Payroll(models.Model):
    employee = models.ForeignKey(Employee, on_delete=models.PROTECT, related_name="payrolls")
    month = models.DateField("Oy (1-sana)")
    work_days = models.PositiveSmallIntegerField(default=0)
    worked_days = models.PositiveSmallIntegerField(default=0)
    accrued = models.DecimalField("Hisoblangan", **MONEY, default=0)
    advance = models.DecimalField("Avans", **MONEY, default=0)
    paid = models.DecimalField("To'langan", **MONEY, default=0)

    class Meta:
        verbose_name = "Maosh hisobi"
        verbose_name_plural = "Maosh hisoblari"
        constraints = [models.UniqueConstraint(fields=["employee", "month"], name="one_payroll_per_month")]

    @property
    def balance(self):
        return self.accrued - self.advance - self.paid
