from django.conf import settings
from django.db import models


class ImportJob(models.Model):
    class Kind(models.TextChoices):
        STUDENTS = "students", "O'quvchilar va shartnomalar (boshlang'ich qarz bilan)"
        GROUPS = "groups", "Guruhlar"
        CASH_BALANCES = "cash_balances", "Kassa boshlang'ich qoldiqlari"
        SUPPLIER_DEBTS = "supplier_debts", "Tashqi xizmatchilarga boshlang'ich qarz"

    class Status(models.TextChoices):
        UPLOADED = "uploaded", "Yuklandi"
        DONE = "done", "Bajarildi"
        FAILED = "failed", "Xato"

    kind = models.CharField(max_length=20, choices=Kind.choices)
    file = models.FileField(upload_to="imports/%Y/%m/")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.UPLOADED)
    errors = models.JSONField(default=list, blank=True)
    rows_imported = models.PositiveIntegerField(default=0)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Excel import"
        verbose_name_plural = "Excel importlar"
        ordering = ["-created_at"]
