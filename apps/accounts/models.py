from django.contrib.auth.models import AbstractUser
from django.db import models


class Branch(models.Model):
    """Filial. Markaziy ofis ham bitta filial sifatida, is_central=True bilan."""

    name = models.CharField("Nomi", max_length=120, unique=True)
    address = models.CharField("Manzil", max_length=255, blank=True)
    phone = models.CharField("Telefon", max_length=32, blank=True)
    is_central = models.BooleanField("Markaziy ofis", default=False)
    is_active = models.BooleanField("Faol", default=True)

    class Meta:
        verbose_name = "Filial"
        verbose_name_plural = "Filiallar"
        ordering = ["-is_central", "name"]
        constraints = [
            models.UniqueConstraint(
                fields=["is_central"],
                condition=models.Q(is_central=True),
                name="only_one_central_branch",
            )
        ]

    def __str__(self):
        return self.name


# Rol huquqlari: (maydon, sozlamalarda ko'rinadigan izoh)
CAPABILITIES = [
    ("all_branches", "Barcha filiallarni ko'radi"),
    ("reports", "Rahbar paneli va hisobotlarni ko'radi"),
    ("approve", "Xarajatlar, pul so'rovlari va pul qaytarishni tasdiqlaydi"),
    ("accounting", "Bosh buxgalter oynasi: yangi o'quvchilarni tasdiqlash, MyGov, kelgan pulni tasdiqlash, tashqi haq-qarz"),
    ("central_cash", "Markaziy kassa: pul qabul qilish, bank to'lovlarini tasdiqlash, xarajat puli berish"),
    ("payments", "O'quvchi qabul qilish va to'lov olish"),
    ("branch_cash", "Filial kassasi: markazga topshirish, xarajat so'rash va sarfni yozish"),
    ("staff", "Ustozlar va tabel"),
    ("import_data", "Excel'dan ma'lumot yuklash"),
    ("settings", "Sozlamalar: foydalanuvchilar, rollar, filiallar, guruhlar"),
]

# Tizim o'rnatilganda yaratiladigan rollar. Keyin sozlamalarda o'zgartirish va yangisini qo'shish mumkin.
DEFAULT_ROLES = {
    "director": ("Bosh direktor", ["all_branches", "reports", "staff", "import_data", "settings"]),
    "central_cashier": ("Markaziy kassir", ["all_branches", "central_cash", "payments"]),
    "accountant": ("Bosh buxgalter", ["all_branches", "reports", "approve", "accounting", "staff", "import_data"]),
    "branch_manager": ("Filial menejeri", ["payments", "branch_cash"]),
    "branch_cashier": ("Filial kassiri", ["payments", "branch_cash"]),
    "teacher": ("Ustoz / instruktor", []),
}


class Role(models.Model):
    name = models.CharField("Nomi", max_length=80, unique=True)
    code = models.SlugField("Tizim kodi", max_length=40, unique=True, null=True, blank=True, editable=False)
    can_all_branches = models.BooleanField(CAPABILITIES[0][1], default=False)
    can_reports = models.BooleanField(CAPABILITIES[1][1], default=False)
    can_approve = models.BooleanField(CAPABILITIES[2][1], default=False)
    can_accounting = models.BooleanField(CAPABILITIES[3][1], default=False)
    can_central_cash = models.BooleanField(CAPABILITIES[4][1], default=False)
    can_payments = models.BooleanField(CAPABILITIES[5][1], default=False)
    can_branch_cash = models.BooleanField(CAPABILITIES[6][1], default=False)
    can_staff = models.BooleanField(CAPABILITIES[7][1], default=False)
    can_import_data = models.BooleanField(CAPABILITIES[8][1], default=False)
    can_settings = models.BooleanField(CAPABILITIES[9][1], default=False)

    class Meta:
        verbose_name = "Rol"
        verbose_name_plural = "Rollar"
        ordering = ["id"]

    def __str__(self):
        return self.name

    @property
    def capability_labels(self):
        return [label for cap, label in CAPABILITIES if getattr(self, f"can_{cap}")]

    @classmethod
    def default(cls, code: str) -> "Role":
        name, caps = DEFAULT_ROLES[code]
        role, _ = cls.objects.get_or_create(code=code, defaults={"name": name, **{f"can_{c}": True for c in caps}})
        return role


class User(AbstractUser):
    role = models.ForeignKey(Role, verbose_name="Rol", on_delete=models.PROTECT, null=True, blank=True, related_name="users")
    branch = models.ForeignKey(Branch, verbose_name="Filial", on_delete=models.PROTECT, null=True, blank=True, related_name="users")
    phone = models.CharField("Telefon", max_length=32, blank=True)
    telegram_id = models.BigIntegerField("Telegram ID", null=True, blank=True, unique=True)

    class Meta:
        verbose_name = "Xodim"
        verbose_name_plural = "Xodimlar"

    def can(self, capability: str) -> bool:
        if not self.is_active:
            return False
        # Roli bor foydalanuvchi faqat o'z roli huquqida ishlaydi (direktor faqat ko'radi, tasdiqlamaydi).
        # Bosh hisob Sozlamalardan chiqib qolmasligi uchun "settings" unda doim bor.
        if self.is_superuser and (not self.role_id or capability == "settings"):
            return True
        return bool(self.role_id and getattr(self.role, f"can_{capability}", False))

    @property
    def sees_all_branches(self) -> bool:
        return self.can("all_branches")

    @property
    def role_name(self) -> str:
        return self.role.name if self.role_id else ("Administrator" if self.is_superuser else "Rol berilmagan")

    def __str__(self):
        return self.get_full_name() or self.username


class DemoDataset(models.Model):
    """Test (namunaviy) ma'lumot yuklanganini belgilaydi.

    Shu yozuv bor ekan, "test ma'lumotlarini o'chirish" ishlaydi. O'chirilgach yozuv ham yo'qoladi,
    shuning uchun haqiqiy ma'lumot kiritila boshlagan bazani tasodifan tozalab bo'lmaydi.
    """

    loaded_at = models.DateTimeField(auto_now_add=True)
    usernames = models.JSONField("Test loginlari", default=list)

    class Meta:
        verbose_name = "Test ma'lumotlari"
        verbose_name_plural = "Test ma'lumotlari"
