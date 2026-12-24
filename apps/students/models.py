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

    class Review(models.TextChoices):
        PENDING = "pending", "Buxgalter tekshiruvida"
        HELD = "held", "Kutishga qo'yildi"
        APPROVED = "approved", "Tasdiqlangan"
        REJECTED = "rejected", "Rad etildi"

    student = models.ForeignKey(Student, verbose_name="O'quvchi", on_delete=models.PROTECT, related_name="enrollments")
    group = models.ForeignKey(Group, verbose_name="Guruh", on_delete=models.PROTECT, related_name="enrollments")
    contract_number = models.CharField("Shartnoma raqami", max_length=40, blank=True)
    price = models.DecimalField("Shartnoma narxi", **MONEY)
    discount = models.DecimalField("Chegirma", **MONEY, default=0)
    date = models.DateField("Sana")
    status = models.CharField("Holat", max_length=16, choices=Status.choices, default=Status.ACTIVE)
    # Guruhga o'tkazishda eski shartnomadan ko'chirilgan summa.
    carried_over = models.DecimalField("Oldingi shartnomadan o'tgan summa", **MONEY, default=0)
    # Dastur ishga tushishidan oldin o'qiyotgan o'quvchi: oldingi to'lovi carried_over'da, kassaga tushmaydi.
    is_opening = models.BooleanField("Eski o'quvchi (dasturgacha)", default=False)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    contract_file = models.FileField("Shartnoma fayli", upload_to="contracts/%Y/%m/", blank=True)

    # Bosh buxgalter tekshiruvi: yangi o'quvchi hujjatlari to'g'riligi.
    review_status = models.CharField("Buxgalter tekshiruvi", max_length=12, choices=Review.choices, default=Review.PENDING, db_index=True)
    review_comment = models.CharField("Buxgalter izohi", max_length=255, blank=True)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    reviewed_at = models.DateTimeField(null=True, blank=True)

    # MyGov (davlat bazasi) ma'lumotlari: PDF yuklanganda JSHSHIR bo'yicha to'ldiriladi.
    mygov_at = models.DateTimeField("MyGov'ga yuklangan", null=True, blank=True)
    mygov_class_number = models.CharField("MyGov sinf raqami", max_length=40, blank=True)
    mygov_category = models.CharField("MyGov toifasi", max_length=8, blank=True)
    mygov_instructor = models.CharField("MyGov instruktori", max_length=160, blank=True)
    mygov_end_date = models.DateField("O'qish tugash sanasi (MyGov)", null=True, blank=True)

    class Meta:
        verbose_name = "Shartnoma"
        verbose_name_plural = "Shartnomalar"
        ordering = ["-date"]

    def __str__(self):
        return f"{self.student} → {self.group.number}"

    @property
    def instructor_name(self) -> str:
        """MyGov PDF'ida instruktor bo'lmaydi: guruh ustozi olinadi."""
        return self.mygov_instructor or (self.group.teacher.full_name if self.group.teacher_id else "")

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

    @property
    def checks(self):
        """Buxgalter ko'radigan hujjatlar ro'yxati: (nomi, bormi)."""
        st = self.student
        return [
            ("Pasport", bool(st.passport.strip())),
            ("JSHSHIR (14 raqam)", valid_pinfl(st.pinfl)),
            ("Tug'ilgan sana", st.birth_date is not None),
            ("Shartnoma", bool(self.contract_number.strip() or self.contract_file)),
            ("To'lov qilingan", self.paid > 0),
        ]

    @property
    def checks_ok(self) -> bool:
        return all(ok for _, ok in self.checks)


def valid_pinfl(value) -> bool:
    value = (value or "").strip()
    return len(value) == 14 and value.isdigit()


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


class ExternalSchool(models.Model):
    """Franshizasiz (hamkor) avtomaktab: o'quvchilarini biz orqali MyGov'ga kiritadi va bizga qarzdor bo'ladi."""

    name = models.CharField("Nomi", max_length=160, unique=True)
    phone = models.CharField("Telefon", max_length=32, blank=True)
    tin = models.CharField("STIR", max_length=12, blank=True)
    contact = models.CharField("Mas'ul shaxs", max_length=120, blank=True)
    price_per_student = models.DecimalField("Bir o'quvchi narxi", **MONEY, default=1_500_000)
    is_active = models.BooleanField("Faol", default=True)

    class Meta:
        verbose_name = "Tashqi avtomaktab"
        verbose_name_plural = "Tashqi avtomaktablar"
        ordering = ["name"]

    def __str__(self):
        return self.name

    @property
    def billed(self) -> Decimal:
        return self.students.aggregate(s=Sum("price"))["s"] or Decimal(0)

    @property
    def paid(self) -> Decimal:
        return self.payments.aggregate(s=Sum("amount"))["s"] or Decimal(0)

    @property
    def debt(self) -> Decimal:
        return self.billed - self.paid


class ExternalStudent(models.Model):
    school = models.ForeignKey(ExternalSchool, verbose_name="Avtomaktab", on_delete=models.PROTECT, related_name="students")
    last_name = models.CharField("Familiya", max_length=80)
    first_name = models.CharField("Ism", max_length=80)
    middle_name = models.CharField("Otasining ismi", max_length=80, blank=True)
    pinfl = models.CharField("JSHSHIR", max_length=14, db_index=True)
    passport = models.CharField("Pasport", max_length=20, blank=True)
    birth_date = models.DateField("Tug'ilgan sana", null=True, blank=True)
    category = models.CharField("Toifa", max_length=8, blank=True)
    price = models.DecimalField("Narx", **MONEY)
    date = models.DateField("Sana")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    mygov_at = models.DateTimeField("MyGov'ga yuklangan", null=True, blank=True)
    mygov_class_number = models.CharField("MyGov sinf raqami", max_length=40, blank=True)
    mygov_instructor = models.CharField("MyGov instruktori", max_length=160, blank=True)
    mygov_end_date = models.DateField("O'qish tugash sanasi (MyGov)", null=True, blank=True)

    class Meta:
        verbose_name = "Tashqi avtomaktab o'quvchisi"
        verbose_name_plural = "Tashqi avtomaktab o'quvchilari"
        ordering = ["-date", "last_name"]

    def __str__(self):
        return f"{self.last_name} {self.first_name}"


class MyGovUpload(models.Model):
    file = models.FileField("PDF fayl", upload_to="mygov/%Y/%m/")
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    uploaded_at = models.DateTimeField(auto_now_add=True)
    applied = models.BooleanField("Qo'llandi", default=False)

    class Meta:
        verbose_name = "MyGov yuklamasi"
        verbose_name_plural = "MyGov yuklamalari"
        ordering = ["-uploaded_at"]


class MyGovRecord(models.Model):
    """MyGov PDF'idagi bitta qator. Bizdagi o'quvchiga JSHSHIR bo'yicha bog'lanadi."""

    class Status(models.TextChoices):
        MATCHED = "matched", "Mos keldi"
        UNMATCHED = "unmatched", "Bizda topilmadi"
        DISMISSED = "dismissed", "Ro'yxatdan olib tashlangan"

    upload = models.ForeignKey(MyGovUpload, on_delete=models.CASCADE, related_name="records")
    pinfl = models.CharField("JSHSHIR", max_length=14, db_index=True)
    full_name = models.CharField("F.I.Sh (MyGov)", max_length=255)
    category = models.CharField("Toifa", max_length=8, blank=True)
    class_number = models.CharField("Sinf raqami", max_length=40, blank=True)
    instructor = models.CharField("Instruktor", max_length=160, blank=True)
    end_date = models.DateField("Tugash sanasi", null=True, blank=True)
    passport = models.CharField("Pasport (MyGov)", max_length=20, blank=True)
    birth_date = models.DateField("Tug'ilgan sana (MyGov)", null=True, blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.UNMATCHED)
    enrollment = models.ForeignKey(Enrollment, on_delete=models.SET_NULL, null=True, blank=True, related_name="mygov_records")
    external_student = models.ForeignKey(ExternalStudent, on_delete=models.SET_NULL, null=True, blank=True, related_name="mygov_records")
    old_name = models.CharField("Bizdagi eski ism", max_length=255, blank=True)
    dismissed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    dismiss_reason = models.CharField("Olib tashlash sababi", max_length=255, blank=True)

    class Meta:
        verbose_name = "MyGov qatori"
        verbose_name_plural = "MyGov qatorlari"
        ordering = ["status", "full_name"]

    @property
    def mismatches(self):
        """MyGov va bizdagi ma'lumot farqi: pasport yoki tug'ilgan sana."""
        person = self.enrollment.student if self.enrollment_id else self.external_student
        if person is None:
            return []
        out = []
        if self.passport and person.passport and self.passport.upper() != person.passport.replace(" ", "").upper():
            out.append(f"Pasport: bizda {person.passport}, MyGov'da {self.passport}")
        if self.birth_date and person.birth_date and self.birth_date != person.birth_date:
            out.append(f"Tug'ilgan sana: bizda {person.birth_date:%d.%m.%Y}, MyGov'da {self.birth_date:%d.%m.%Y}")
        return out
