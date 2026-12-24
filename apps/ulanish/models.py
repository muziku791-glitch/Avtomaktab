"""Claude ulanishi: ruxsat kodlari, tokenlar va jurnal. Token bazada faqat hash ko'rinishida turadi."""

from django.conf import settings
from django.db import models


class AuthCode(models.Model):
    """Bir martalik kod: xodim "Ruxsat berish"ni bosgach Claude uni tokenga almashtiradi."""

    code_hash = models.CharField(max_length=64, unique=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    redirect_uri = models.CharField(max_length=255)
    challenge = models.CharField(max_length=128)
    expires_at = models.DateTimeField()


class Connection(models.Model):
    """Bitta xodim bergan ruxsat. O'chirilsa, tokenlar darhol ishlamay qoladi."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="claude_connections")
    access_hash = models.CharField(max_length=64, unique=True)
    refresh_hash = models.CharField(max_length=64, unique=True)
    access_expires = models.DateTimeField()
    refresh_expires = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)
    last_used = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]


class CallLog(models.Model):
    """Claude nima qilgani: yozuv amallari va xatolar."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    tool = models.CharField(max_length=60)
    ok = models.BooleanField(default=True)
    summary = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-id"]
