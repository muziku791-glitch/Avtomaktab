from django.conf import settings
from django.db import models
from django.db.models import Sum

from apps.accounts.models import Branch
from apps.students.models import MONEY, Enrollment, ExternalSchool

User = settings.AUTH_USER_MODEL


class CashAccount(models.Model):
    """Kassa yoki hisob. Qoldiq faqat LedgerEntry yig'indisidan hisoblanadi."""

    class Kind(models.TextChoices):
        BRANCH_INCOME = "branch_income", "Filial savdo kassasi"
        BRANCH_EXPENSE = "branch_expense", "Filial xarajat kassasi"
        CENTRAL_CASH = "central_cash", "Markaziy kassa"
        CENTRAL_BANK = "central_bank", "Markaziy bank hisobi"

    branch = models.ForeignKey(Branch, verbose_name="Filial", on_delete=models.PROTECT, related_name="cash_accounts")
    kind = models.CharField("Turi", max_length=20, choices=Kind.choices)
    name = models.CharField("Nomi", max_length=120, blank=True)
    bank_name = models.CharField("Bank", max_length=120, blank=True)
    account_number = models.CharField("Hisob raqami", max_length=32, blank=True)

    class Meta:
        verbose_name = "Kassa / hisob"
        verbose_name_plural = "Kassalar va hisoblar"
        # Markazda bir nechta bank hisobi bo'lishi mumkin; qolgan turlar filialda bittadan.
        constraints = [models.UniqueConstraint(fields=["branch", "kind"], condition=~models.Q(kind="central_bank"),
                                               name="one_account_kind_per_branch")]

    def __str__(self):
        if self.kind == self.Kind.CENTRAL_BANK and (self.name or self.bank_name):
            return " · ".join(x for x in (self.name or self.bank_name, self.account_number) if x)
        return self.name or f"{self.branch} — {self.get_kind_display()}"

    @property
    def balance(self):
        return self.entries.aggregate(s=Sum("amount"))["s"] or 0


class LedgerEntry(models.Model):
    """Pul jurnali. Hech qachon o'zgartirilmaydi va o'chirilmaydi; xato teskari yozuv bilan tuzatiladi."""

    account = models.ForeignKey(CashAccount, on_delete=models.PROTECT, related_name="entries")
    amount = models.DecimalField(**MONEY)  # + kirim, - chiqim
    doc_type = models.CharField(max_length=32)
    doc_id = models.PositiveBigIntegerField()
    comment = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")

    class Meta:
        verbose_name = "Jurnal yozuvi"
        verbose_name_plural = "Pul jurnali"
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["doc_type", "doc_id"])]


class PaymentMethod(models.TextChoices):
    CASH = "cash", "Naqd"
    CARD = "card", "Bank kartasi"
    TERMINAL = "terminal", "Terminal"
    BANK_TRANSFER = "bank_transfer", "Bank o'tkazmasi (topshiriqnoma)"


class Payment(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Tasdiq kutilmoqda"
        CONFIRMED = "confirmed", "Tasdiqlandi"
        REJECTED = "rejected", "Rad etildi"
        CANCELLED = "cancelled", "Bekor qilindi"

    enrollment = models.ForeignKey(Enrollment, on_delete=models.PROTECT, related_name="payments")
    amount = models.DecimalField("Summa", **MONEY)
    method = models.CharField("To'lov turi", max_length=16, choices=PaymentMethod.choices)
    account = models.ForeignKey(CashAccount, on_delete=models.PROTECT, related_name="payments")
    branch = models.ForeignKey(Branch, verbose_name="Qabul qilgan filial", on_delete=models.PROTECT)
    status = models.CharField("Holat", max_length=16, choices=Status.choices)
    receipt_number = models.CharField("Chek raqami", max_length=40, blank=True)
    comment = models.CharField("Izoh", max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    confirmed_at = models.DateTimeField(null=True, blank=True)
    confirmed_by = models.ForeignKey(User, on_delete=models.PROTECT, null=True, blank=True, related_name="+")

    class Meta:
        verbose_name = "To'lov"
        verbose_name_plural = "To'lovlar"
        ordering = ["-created_at"]


class PaymentAttachment(models.Model):
    """Terminal cheki yoki to'lov topshiriqnomasi rasmi/PDF."""

    payment = models.ForeignKey(Payment, on_delete=models.CASCADE, related_name="attachments")
    file = models.FileField(upload_to="payments/%Y/%m/")
    uploaded_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    uploaded_at = models.DateTimeField(auto_now_add=True)


class CashTransfer(models.Model):
    """Kassalar arasi o'tkazma. Qabul qiluvchi tasdiqlamaguncha 'yo'lda'."""

    class Kind(models.TextChoices):
        HANDOVER = "handover", "Filialdan markazga topshirish"
        COLLECTION = "collection", "Inkassatsiya: bank hisobiga"
        EXPENSE_FUNDING = "expense_funding", "Markazdan filialga xarajat puli (so'rov bo'yicha)"
        DEPOSIT = "deposit", "Markazdan filialga oylik xarajat puli"
        RETURN = "return", "Xarajat qoldig'ini markazga qaytarish"
        BANK_DEPOSIT = "bank_deposit", "Markaziy kassadan bankka topshirish"
        BANK_WITHDRAW = "bank_withdraw", "Bankdan naqd olish"

    class Status(models.TextChoices):
        IN_TRANSIT = "in_transit", "Yo'lda"
        ACCEPTED = "accepted", "Qabul qilindi"
        REJECTED = "rejected", "Rad etildi"

    kind = models.CharField(max_length=20, choices=Kind.choices)
    from_account = models.ForeignKey(CashAccount, on_delete=models.PROTECT, related_name="transfers_out")
    to_account = models.ForeignKey(CashAccount, on_delete=models.PROTECT, related_name="transfers_in")
    amount = models.DecimalField("Yuborilgan summa", **MONEY)
    received_amount = models.DecimalField("Qabul qilingan summa", **MONEY, null=True, blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.IN_TRANSIT)
    courier = models.CharField("Kim olib boradi", max_length=120, blank=True)
    comment = models.CharField("Izoh", max_length=255, blank=True)
    expense_request = models.OneToOneField("ExpenseRequest", on_delete=models.PROTECT, null=True, blank=True, related_name="transfer")
    sent_at = models.DateTimeField(auto_now_add=True)
    sent_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    accepted_at = models.DateTimeField(null=True, blank=True)
    accepted_by = models.ForeignKey(User, on_delete=models.PROTECT, null=True, blank=True, related_name="+")

    class Meta:
        verbose_name = "Pul o'tkazmasi"
        verbose_name_plural = "Pul o'tkazmalari"
        ordering = ["-sent_at"]

    @property
    def to_bank(self) -> bool:
        return self.to_account.kind == CashAccount.Kind.CENTRAL_BANK

    @property
    def from_label(self) -> str:
        return self._label(self.from_account)

    @property
    def to_label(self) -> str:
        return self._label(self.to_account)

    def _label(self, account) -> str:
        if account.kind == CashAccount.Kind.CENTRAL_BANK:
            return str(account)
        if self.kind in (self.Kind.BANK_DEPOSIT, self.Kind.BANK_WITHDRAW):
            return "Markaziy kassa"
        return str(account.branch)

    @property
    def waiting_label(self) -> str:
        """Kimdan tasdiq kutilmoqda."""
        if self.to_bank:
            return "Buxgalter bankda tekshirmoqda"
        if self.kind in (self.Kind.DEPOSIT, self.Kind.EXPENSE_FUNDING):
            return "Filial qabul qilishi kerak"
        return "Markaziy kassir qabul qilishi kerak"


class ExpenseCategory(models.Model):
    name = models.CharField(max_length=80, unique=True)

    class Meta:
        verbose_name = "Xarajat turi"
        verbose_name_plural = "Xarajat turlari"

    def __str__(self):
        return self.name


class ExpenseRequest(models.Model):
    """Filialning qo'shimcha pul so'rovi. Har biri bosh buxgalter tasdig'idan o'tadi (summa chegarasi yo'q)."""

    class Status(models.TextChoices):
        PENDING = "pending", "Buxgalter tasdig'i kutilmoqda"
        APPROVED = "approved", "Tasdiqlandi"
        REJECTED = "rejected", "Rad etildi"
        FUNDED = "funded", "Pul berildi"

    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name="expense_requests")
    amount = models.DecimalField("Summa", **MONEY)
    category = models.ForeignKey(ExpenseCategory, on_delete=models.PROTECT, null=True, blank=True)
    purpose = models.CharField("Maqsad", max_length=255)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING)
    requested_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    requested_at = models.DateTimeField(auto_now_add=True)
    decided_by = models.ForeignKey(User, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_comment = models.CharField(max_length=255, blank=True)

    class Meta:
        verbose_name = "Xarajat so'rovi"
        verbose_name_plural = "Xarajat so'rovlari"
        ordering = ["-requested_at"]


class Supplier(models.Model):
    """Tashqi haq-qarz tomoni: kommunal, yoqilg'i, ta'mir, ijara, oylik, soliq va h.k."""

    class Kind(models.TextChoices):
        UTILITIES = "utilities", "Kommunal to'lovlar"
        FUEL = "fuel", "Yoqilg'i"
        REPAIR = "repair", "Ta'mirlash"
        RENT = "rent", "Ijara"
        SALARY = "salary", "Xodimlar oyligi"
        TAX = "tax", "Soliqlar"
        PARTS = "parts", "Ehtiyot qismlar"
        INTERNET = "internet", "Internet va aloqa"
        OTHER = "other", "Boshqa"

    name = models.CharField("Nomi", max_length=160)
    kind = models.CharField("Turi", max_length=16, choices=Kind.choices, default=Kind.OTHER)
    service = models.CharField("Izoh / xizmat", max_length=80, blank=True)
    phone = models.CharField(max_length=32, blank=True)
    tin = models.CharField("STIR", max_length=12, blank=True)

    class Meta:
        verbose_name = "Tashqi xizmatchi"
        verbose_name_plural = "Tashqi xizmatchilar"

    def __str__(self):
        return self.name

    @property
    def debt(self):
        billed = self.bills.aggregate(s=Sum("amount"))["s"] or 0
        paid = self.expenses.filter(status="approved").aggregate(s=Sum("amount"))["s"] or 0
        return billed - paid


class SupplierBill(models.Model):
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, related_name="bills")
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, null=True, blank=True)
    amount = models.DecimalField(**MONEY)
    date = models.DateField()
    due_date = models.DateField(null=True, blank=True)
    comment = models.CharField(max_length=255, blank=True)

    class Meta:
        verbose_name = "Hisob-faktura"
        verbose_name_plural = "Hisob-fakturalar"


class Expense(models.Model):
    """Haqiqiy sarf: filial xarajat hisobidan yoki markaziy kassa/bankdan.

    Yozilganda "tasdiq kutilmoqda" bo'ladi; pul hisobdan faqat bosh buxgalter tasdiqlagach yechiladi.
    """

    class Status(models.TextChoices):
        PENDING = "pending", "Buxgalter tasdig'i kutilmoqda"
        APPROVED = "approved", "Tasdiqlandi"
        REJECTED = "rejected", "Rad etildi"

    account = models.ForeignKey(CashAccount, on_delete=models.PROTECT, related_name="expenses")
    category = models.ForeignKey(ExpenseCategory, on_delete=models.PROTECT, null=True, blank=True)
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, null=True, blank=True, related_name="expenses")
    # Markaz to'lagan, lekin aniq filialga tegishli xarajat (masalan, filial ijarasi): filiallar solishtiruvi uchun.
    for_branch = models.ForeignKey(Branch, verbose_name="Qaysi filial uchun", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    amount = models.DecimalField(**MONEY)
    comment = models.CharField(max_length=255, blank=True)
    receipt = models.FileField(upload_to="expenses/%Y/%m/", blank=True)
    date = models.DateField()
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING, db_index=True)
    decided_by = models.ForeignKey(User, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_comment = models.CharField(max_length=255, blank=True)

    class Meta:
        verbose_name = "Xarajat"
        verbose_name_plural = "Xarajatlar"
        ordering = ["-date"]

    @property
    def source_label(self) -> str:
        """Pul qayerdan chiqadi: filial, markaziy kassa yoki bank hisobi."""
        K = CashAccount.Kind
        if self.account.kind == K.CENTRAL_BANK:
            text = f"Bank: {self.account}"
        else:
            text = "Markaziy kassa" if self.account.kind == K.CENTRAL_CASH else str(self.account.branch)
        return f"{text} ({self.for_branch} uchun)" if self.for_branch_id else text


class Refund(models.Model):
    """O'qishni tashlagan o'quvchiga pul qaytarish. Bosh buxgalter tasdig'i bilan."""

    class Status(models.TextChoices):
        PENDING = "pending", "Buxgalter tasdig'i kutilmoqda"
        APPROVED = "approved", "Tasdiqlandi"
        REJECTED = "rejected", "Rad etildi"
        PAID = "paid", "Qaytarildi"

    enrollment = models.ForeignKey(Enrollment, on_delete=models.PROTECT, related_name="refunds")
    requested_amount = models.DecimalField(**MONEY)
    approved_amount = models.DecimalField(**MONEY, null=True, blank=True)
    reason = models.CharField(max_length=255)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING)
    account = models.ForeignKey(CashAccount, on_delete=models.PROTECT, null=True, blank=True)
    requested_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    decided_by = models.ForeignKey(User, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    paid_by = models.ForeignKey(User, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Pul qaytarish"
        verbose_name_plural = "Pul qaytarishlar"


class ExternalSchoolPayment(models.Model):
    """Tashqi avtomaktabdan kelgan to'lov: naqd (markaziy kassa) yoki bank hisobiga."""

    school = models.ForeignKey(ExternalSchool, on_delete=models.PROTECT, related_name="payments")
    amount = models.DecimalField("Summa", **MONEY)
    account = models.ForeignKey(CashAccount, verbose_name="Qayerga tushdi", on_delete=models.PROTECT, related_name="+")
    date = models.DateField("Sana")
    comment = models.CharField("Izoh", max_length=255, blank=True)
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Tashqi avtomaktab to'lovi"
        verbose_name_plural = "Tashqi avtomaktab to'lovlari"
        ordering = ["-date", "-id"]
