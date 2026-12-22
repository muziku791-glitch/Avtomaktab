"""Kunlik hisobot direktorga Telegram orqali. Cron: har kuni 20:00 (Toshkent vaqti).

python manage.py daily_report
"""

from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db.models import Max
from django.utils import timezone

from apps.finance import notify
from apps.finance.models import CashAccount, CashTransfer
from apps.finance.reports import dashboard, period_summary
from apps.finance.services import HELD_KINDS, available_balance


def build_report(today=None) -> str:
    today = today or timezone.localdate()
    d = dashboard()
    m = notify._money
    day = period_summary(today, today, debts=d["group_debts"])
    lines = [f"Kunlik hisobot, {today:%d.%m.%Y}", ""]
    lines.append(f"Bugungi tushum: {m(day['total']['income'])}")
    lines += [f"  {r['branch']}: {m(r['income'])}" for r in day["rows"] if r["income"]]
    # Faqat bugun tasdiqlangan, ya'ni kassadan haqiqatan chiqqan xarajat.
    lines += [f"Bugungi xarajat: {m(day['total']['expense'])}", ""]
    for a in d["accounts"]:
        lines.append(f"{a['name']}: {m(a['balance'])}")
    lines += [
        f"Yo'lda: {m(d['in_transit'])}",
        f"O'quvchilar qarzi: {m(d['students_debt'])}",
        f"Xizmatchilarga qarz: {m(d['suppliers_debt'])}",
        f"Tasdiq kutmoqda: {d['pending']['expense_requests']} ta xarajat, {d['pending']['refunds']} ta qaytarish",
    ]
    alerts = undelivered_cash_alerts(today)
    if alerts:
        lines += ["", "DIQQAT, markazga topshirilmagan pul:"] + alerts
    return "\n".join(lines)


def undelivered_cash_alerts(today):
    """Belgilangan kundan ortiq topshirilmagan naqd pul turgan filiallar."""
    limit = settings.UNDELIVERED_CASH_ALERT_DAYS
    out = []
    for acc in CashAccount.objects.filter(kind=CashAccount.Kind.BRANCH_INCOME).select_related("branch"):
        amount = available_balance(acc)  # yuborilgan, tasdiq kutayotgan pul topshirilgan hisoblanadi
        if amount <= 0:
            continue
        last = CashTransfer.objects.filter(from_account=acc, kind__in=HELD_KINDS).aggregate(t=Max("sent_at"))["t"]
        first_money = acc.entries.filter(amount__gt=0).order_by("created_at").values_list("created_at", flat=True).first()
        since = last or first_money
        if since and timezone.localdate(since) <= today - timedelta(days=limit):
            out.append(f"  {acc.branch}: {notify._money(amount)}, oxirgi topshirish: {timezone.localdate(last):%d.%m.%Y}" if last
                       else f"  {acc.branch}: {notify._money(amount)}, hali topshirilmagan")
    return out


class Command(BaseCommand):
    help = "Direktorga kunlik hisobotni Telegram orqali yuboradi"

    def handle(self, *args, **opts):
        text = build_report()
        chats = notify._recipients("reports")
        for chat in chats:
            notify.send(chat, text)
        self.stdout.write(text)
        self.stdout.write(self.style.SUCCESS(f"\n{len(chats)} ta direktorga yuborildi"))
