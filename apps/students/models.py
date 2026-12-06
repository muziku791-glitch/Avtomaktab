from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import Sum

from apps.accounts.models import Branch

MONEY = dict(max_digits=14, decimal_places=2)


class Category(models.Model):
    code = models.CharField("Kod", max_length=8, unique=True)  # A, B, BC, C, D ...
    default_price = models.DecimalField("Standart narx", **MONEY, default=0)
    duration_months = models.PositiveSmallIntegerField("O'qish muddati (oy)", default=3)

    class Meta:
        verbose_name = "Toifa"
        verbose_name_plural = "Toifalar"
        ordering = ["code"]

    def __str__(self):
        return self.code


class Group(models.Model):
    class Status(models.TextChoices):
        OPEN = "open", "Qabul ochiq"
        STUDYING = "studying", "O'qimoqda"
        FINISHED = "finished", "Tugagan"

    number = models.CharField("Guruh raqami", max_length=20)
    branch = models.ForeignKey(Branch, verbose_name="Filial", on_delete=models.PROTECT, related_name="groups")
    category = models.ForeignKey(Category, verbose_name="Toifa", on_delete=models.PROTECT)
    start_date = models.DateField("Boshlanish sanasi")
    end_date = models.DateField("Tugash sanasi", null=True, blank=True)
    price = models.DecimalField("Narx", **MONEY)
    teacher = models.ForeignKey("staff.Employee", verbose_name="Ustoz", on_delete=models.SET_NULL, null=True, blank=True)
    status = models.CharField("Holat", max_length=16, choices=Status.choices, default=Status.OPEN)

    class Meta:
        verbose_name = "Guruh"
        verbose_name_plural = "Guruhlar"
        ordering = ["-start_date", "number"]
        constraints = [models.UniqueConstraint(fields=["number", "branch"], name="unique_group_number_per_branch")]

    def __str__(self):
        return f"{self.number} ({self.category}, {self.branch})"


class Student(models.Model):
    last_name = models.CharField("Familiya", max_length=80)
    first_name = models.CharField("Ism", max_length=80)
    middle_name = models.CharField("Otasining ismi", max_length=80, blank=True)
    pinfl = models.CharField("JSHSHIR", max_length=14, blank=True, db_index=True)
    passport = models.CharField("Pasport", max_length=20, blank=True)
    birth_date = models.DateField("Tug'ilgan sana", null=True, blank=True)
    phone = models.CharField("Telefon", max_length=32, blank=True)
    address = models.CharField("Manzil", max_length=255, blank=True)
    telegram_id = models.BigIntegerField("Telegram ID", null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "O'quvchi"
        verbose_name_plural = "O'quvchilar"
        ordering = ["last_name", "first_name"]

    def __str__(self):
        return f"{self.last_name} {self.first_name}"


class Enrollment(models.Model):
    """Shartnoma: o'quvchi + guruh + narx. Qarz to'lovlardan hisoblanadi."""

    class Status(models.TextChoices):
        ACTIVE = "active", "Faol"
        TRANSFERRED = "transferred", "Boshqa guruhga o'tkazildi"
        CANCELLED = "cancelled", "Bekor qilindi"
        FINISHED = "finished", "Tugatdi"

    student = models.ForeignKey(Student, verbose_name="O'quvchi", on_delete=models.PROTECT, related_name="enrollments")
    group = models.ForeignKey(Group, verbose_name="Guruh", on_delete=models.PROTECT, related_name="enrollments")
    contract_number = models.CharField("Shartnoma raqami", max_length=40, blank=True)
    price = models.DecimalField("Shartnoma narxi", **MONEY)
    discount = models.DecimalField("Chegirma", **MONEY, default=0)
    date = models.DateField("Sana")
    status = models.CharField("Holat", max_length=16, choices=Status.choices, default=Status.ACTIVE)
    # Guruhga o'tkazishda eski shartnomadan ko'chirilgan summa.
    carried_over = models.DecimalField("Oldingi shartnomadan o'tgan summa", **MONEY, default=0)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        verbose_name = "Shartnoma"
        verbose_name_plural = "Shartnomalar"
        ordering = ["-date"]

    def __str__(self):
        return f"{self.student} → {self.group.number}"

    @property
    def total_due(self) -> Decimal:
        return self.price - self.discount

    @property
    def paid(self) -> Decimal:
        from apps.finance.models import Payment

        confirmed = self.payments.filter(status=Payment.Status.CONFIRMED).aggregate(s=Sum("amount"))["s"] or Decimal(0)
        refunded = self.refunds.filter(status="paid").aggregate(s=Sum("approved_amount"))["s"] or Decimal(0)
        transferred_out = self.transfers_out.aggregate(s=Sum("amount"))["s"] or Decimal(0)
        return self.carried_over + confirmed - refunded - transferred_out

    @property
    def debt(self) -> Decimal:
        if self.status in (self.Status.TRANSFERRED, self.Status.CANCELLED):
            return Decimal(0)
        return self.total_due - self.paid


class GroupTransfer(models.Model):
    """O'quvchini boshqa guruhga o'tkazish. Pul kassalar orasida harakatlanmaydi."""

    from_enrollment = models.ForeignKey(Enrollment, on_delete=models.PROTECT, related_name="transfers_out")
    to_enrollment = models.OneToOneField(Enrollment, on_delete=models.PROTECT, related_name="transfer_in")
    amount = models.DecimalField("O'tkazilgan summa", **MONEY)
    date = models.DateField("Sana")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        verbose_name = "Guruhga o'tkazish"
        verbose_name_plural = "Guruhga o'tkazishlar"
