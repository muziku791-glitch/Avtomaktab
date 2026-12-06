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


class Role(models.TextChoices):
    DIRECTOR = "director", "Bosh direktor"
    CENTRAL_CASHIER = "central_cashier", "Markaziy kassir"
    ACCOUNTANT = "accountant", "Buxgalter / administrator"
    BRANCH_MANAGER = "branch_manager", "Filial menejeri"
    BRANCH_CASHIER = "branch_cashier", "Filial kassiri"
    TEACHER = "teacher", "Ustoz / instruktor"


CENTRAL_ROLES = {Role.DIRECTOR, Role.CENTRAL_CASHIER, Role.ACCOUNTANT}


class User(AbstractUser):
    role = models.CharField("Rol", max_length=32, choices=Role.choices, default=Role.BRANCH_CASHIER)
    branch = models.ForeignKey(Branch, verbose_name="Filial", on_delete=models.PROTECT, null=True, blank=True, related_name="users")
    phone = models.CharField("Telefon", max_length=32, blank=True)
    telegram_id = models.BigIntegerField("Telegram ID", null=True, blank=True, unique=True)

    class Meta:
        verbose_name = "Xodim"
        verbose_name_plural = "Xodimlar"

    @property
    def sees_all_branches(self) -> bool:
        return self.is_superuser or self.role in CENTRAL_ROLES

    def __str__(self):
        return self.get_full_name() or self.username
