"""Railway o'zgaruvchilaridan birinchi direktor (admin) loginini yaratadi.

DJANGO_SUPERUSER_USERNAME va DJANGO_SUPERUSER_PASSWORD berilgan bo'lsa va bunday
foydalanuvchi hali yo'q bo'lsa, u bosh direktor roli bilan yaratiladi.
Foydalanuvchi allaqachon bor bo'lsa, hech narsa o'zgarmaydi (parol saytda almashtirilsa ham
qayta yozilmaydi).
"""
import os

from django.core.management.base import BaseCommand

from apps.accounts.models import Role, User


class Command(BaseCommand):
    help = "DJANGO_SUPERUSER_USERNAME/PASSWORD bo'yicha direktor loginini yaratadi"

    def handle(self, *args, **options):
        username = os.environ.get("DJANGO_SUPERUSER_USERNAME", "").strip()
        password = os.environ.get("DJANGO_SUPERUSER_PASSWORD", "")
        if not username or not password:
            return
        if User.objects.filter(username=username).exists():
            self.stdout.write(f"Admin '{username}' allaqachon bor, o'zgartirilmadi.")
            return
        user = User.objects.create_superuser(username=username, password=password, email="")
        user.role = Role.DIRECTOR
        user.save(update_fields=["role"])
        self.stdout.write(f"Admin '{username}' yaratildi (bosh direktor).")
