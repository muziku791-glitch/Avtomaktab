from datetime import date

from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.staff.services import fill_timesheet


class Command(BaseCommand):
    help = "Bugungi (yoki --date) kun uchun barcha xodimlarga tabel yozadi. Har kuni cron orqali ishga tushiring."

    def add_arguments(self, parser):
        parser.add_argument("--date", help="YYYY-MM-DD")

    def handle(self, *args, **opts):
        d = date.fromisoformat(opts["date"]) if opts.get("date") else timezone.localdate()
        n = fill_timesheet(d)
        self.stdout.write(self.style.SUCCESS(f"{d}: {n} ta tabel yozuvi qo'shildi"))
