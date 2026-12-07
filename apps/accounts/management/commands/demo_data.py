"""Sinab ko'rish uchun test (namunaviy) ma'lumotlar.

python manage.py demo_data            # bo'sh bazaga yuklaydi (test loginlar paroli: demo12345)
python manage.py demo_data --clear    # test ma'lumotlarini to'liq o'chiradi (haqiqiy direktor hisobi qoladi)

Xuddi shu ikki amal web'da ham bor: Sozlamalar → Test ma'lumotlari.
"""

from django.core.management.base import BaseCommand, CommandError

from apps.accounts import demo


class Command(BaseCommand):
    help = "Test ma'lumotlarini yuklaydi (--clear bilan: o'chiradi)"

    def add_arguments(self, parser):
        parser.add_argument("--clear", action="store_true", help="Test ma'lumotlarini o'chirish")

    def handle(self, *args, **opts):
        try:
            if opts["clear"]:
                counts = demo.clear()
                self.stdout.write(self.style.SUCCESS("Test ma'lumotlari o'chirildi: " + ", ".join(f"{k}: {v}" for k, v in counts.items())))
                return
            info = demo.load()
        except demo.DemoError as e:
            raise CommandError(str(e))
        logins = ", ".join(info.pop("loginlar"))
        self.stdout.write(self.style.SUCCESS("Tayyor: " + ", ".join(f"{k}: {v}" for k, v in info.items())))
        self.stdout.write(f"Test loginlari: {logins} · parol: {demo.PASSWORD}")
