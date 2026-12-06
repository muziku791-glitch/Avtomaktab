"""Railway o'zgaruvchilaridan birinchi direktor (admin) loginini yaratadi.

DJANGO_SUPERUSER_USERNAME va DJANGO_SUPERUSER_PASSWORD berilgan bo'lsa va bunday
foydalanuvchi hali yo'q bo'lsa, u bosh direktor roli bilan yaratiladi.
Foydalanuvchi allaqachon bor bo'lsa, paroli o'zgaruvchidagi qiymatga yangilanadi.
Kirib olgach DJANGO_SUPERUSER_PASSWORD ni o'chiring, aks holda har ishga tushishda parol qayta yoziladi.
"""
import os

from django.core.management.base import BaseCommand

from apps.accounts.models import Branch, Role, User


class Command(BaseCommand):
    help = "DJANGO_SUPERUSER_USERNAME/PASSWORD bo'yicha direktor loginini yaratadi"

    def handle(self, *args, **options):
        username = os.environ.get("DJANGO_SUPERUSER_USERNAME", "").strip()
        password = os.environ.get("DJANGO_SUPERUSER_PASSWORD", "")
        if not username or not password:
            return
        user = User.objects.filter(username=username).first()
        if user:
            user.set_password(password)
            user.is_superuser = user.is_staff = user.is_active = True
            user.role = Role.default("director")
            user.branch = user.branch or Branch.objects.filter(is_central=True).first()
            user.save()
            self.stdout.write(f"Admin '{username}' paroli o'zgaruvchidagi qiymatga yangilandi.")
            return
        user = User.objects.create_superuser(username=username, password=password, email="")
        user.role = Role.default("director")
        user.branch = Branch.objects.filter(is_central=True).first()
        user.save(update_fields=["role", "branch"])
        self.stdout.write(f"Admin '{username}' yaratildi (bosh direktor).")
