"""Telegram xabarnomalari. Pul amali bazaga yozilgandan keyin (on_commit) yuboriladi.

Token bo'lmasa (lokal yoki test) xabarlar faqat OUTBOX ro'yxatiga yoziladi.
"""

import json
from contextlib import contextmanager
import logging
import urllib.request

from django.conf import settings
from django.db import models, transaction

from apps.accounts.models import User

log = logging.getLogger(__name__)
OUTBOX: list[dict] = []


def _money(v) -> str:
    return f"{int(v):,}".replace(",", " ") + " so'm"


def send(chat_id: int, text: str, buttons=None):
    payload = {"chat_id": chat_id, "text": text}
    if buttons:
        payload["reply_markup"] = {"inline_keyboard": [[{"text": t, "callback_data": d} for t, d in buttons]]}
    token = settings.TELEGRAM_BOT_TOKEN
    if not token:
        OUTBOX.append(payload)
        return
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"},
    )
    try:
        urllib.request.urlopen(req, timeout=10).read()
    except Exception:  # xabar ketmasa ham pul amali bekor bo'lmaydi
        log.exception("Telegram xabari yuborilmadi: chat %s", chat_id)


def _recipients(*capabilities: str, branch=None):
    """Shu huquqlardan biriga ega, Telegram'ga ulangan faol xodimlar."""
    cond = models.Q(is_superuser=True, role__isnull=True)
    for c in capabilities:
        cond |= models.Q(**{f"role__can_{c}": True})
    qs = User.objects.filter(is_active=True, telegram_id__isnull=False).filter(cond)
    if branch is not None:
        qs = qs.filter(branch=branch)
    return list(qs.values_list("telegram_id", flat=True))


_muted = False


@contextmanager
def muted():
    """Ichidagi amallar Telegram xabari yubormaydi (masalan, test ma'lumotlarini yuklashda)."""
    global _muted
    old, _muted = _muted, True
    try:
        yield
    finally:
        _muted = old


def _later(fn):
    """Tranzaksiya muvaffaqiyatli tugagandan keyin yuborish."""
    def wrapper(*args, **kwargs):
        if _muted:
            return
        transaction.on_commit(lambda: fn(*args, **kwargs))
    return wrapper


@_later
def handover_sent(transfer):
    text = (f"{transfer.get_kind_display()}: {transfer.from_label}\n"
            f"Summa: {_money(transfer.amount)}\nOlib boruvchi: {transfer.courier or '—'}\n"
            "Pulni sanab, qabul qiling.")
    for chat in set(_recipients("central_cash", "accounting")):
        send(chat, text, [("Qabul qildim", f"trf:{transfer.pk}:ok")])


@_later
def expense_funded(transfer):
    purpose = transfer.expense_request.purpose if transfer.expense_request_id else (transfer.comment or "oylik xarajat puli")
    text = (f"Markazdan xarajat puli yuborildi: {_money(transfer.amount)}\n"
            f"Maqsad: {purpose}\nPulni olganingizda tasdiqlang.")
    for chat in _recipients("branch_cash", branch=transfer.to_account.branch):
        send(chat, text, [("Qabul qildim", f"trf:{transfer.pk}:ok")])


@_later
def transfer_closed(transfer):
    status = "qabul qilindi" if transfer.status == "accepted" else "RAD ETILDI"
    text = f"{transfer.get_kind_display()} {status}: {_money(transfer.received_amount or transfer.amount)}"
    if transfer.received_amount is not None and transfer.received_amount != transfer.amount:
        text += f"\nDIQQAT: yuborilgan {_money(transfer.amount)}, kamomad {_money(transfer.amount - transfer.received_amount)}"
    chats = set(_recipients("approve"))
    if transfer.sent_by.telegram_id:
        chats.add(transfer.sent_by.telegram_id)
    for chat in chats:
        send(chat, text)


@_later
def expense_requested(req):
    text = f"Xarajat so'rovi: {req.branch}\nSumma: {_money(req.amount)}\nMaqsad: {req.purpose}\nSo'radi: {req.requested_by}"
    for chat in _recipients("approve"):
        send(chat, text, [("Tasdiqlash", f"exp:{req.pk}:ok"), ("Rad etish", f"exp:{req.pk}:no")])


@_later
def expense_decided(req):
    ok = req.status == "approved"
    text = f"Xarajat so'rovi {'TASDIQLANDI' if ok else 'rad etildi'}: {req.branch}, {_money(req.amount)}\n{req.purpose}"
    chats = set(_recipients("central_cash")) if ok else set()
    if req.requested_by.telegram_id:
        chats.add(req.requested_by.telegram_id)
    for chat in chats:
        send(chat, text)


@_later
def bank_payment_pending(payment):
    text = (f"Bank to'lovi tasdiq kutmoqda: {payment.enrollment.student}, {payment.enrollment.group.number}-guruh\n"
            f"{payment.get_method_display()}: {_money(payment.amount)} ({payment.branch})\nBank ko'chirmasi bilan solishtiring.")
    for chat in _recipients("central_cash"):
        send(chat, text, [("Tasdiqlash", f"pay:{payment.pk}:ok"), ("Rad etish", f"pay:{payment.pk}:no")])


@_later
def refund_requested(refund):
    e = refund.enrollment
    text = (f"Pul qaytarish so'rovi: {e.student}, {e.group.number}-guruh\n"
            f"Summa: {_money(refund.requested_amount)} (to'lagan: {_money(e.paid)})\nSabab: {refund.reason}")
    for chat in _recipients("approve"):
        send(chat, text, [("Tasdiqlash", f"ref:{refund.pk}:ok"), ("Rad etish", f"ref:{refund.pk}:no")])


@_later
def collection_sent(transfer):
    text = (f"Inkassatsiya: {transfer.from_account.branch} → {transfer.to_account}\n"
            f"Summa: {_money(transfer.amount)}\nBank ko'chirmasida ko'ringach qabul qiling.")
    for chat in _recipients("accounting"):
        send(chat, text, [("Bankka tushdi", f"trf:{transfer.pk}:ok")])


@_later
def bank_deposit_sent(transfer):
    text = (f"Markaziy kassadan bankka: {transfer.to_account}\nSumma: {_money(transfer.amount)}\n"
            "Bank ko'chirmasida ko'ringach tasdiqlang.")
    for chat in _recipients("accounting"):
        send(chat, text, [("Bankka tushdi", f"trf:{transfer.pk}:ok")])


@_later
def bank_withdraw_sent(transfer):
    text = (f"Bankdan naqd olish: {transfer.from_account}\nSumma: {_money(transfer.amount)}\n"
            "Naqd pul qo'lingizga tekkach tasdiqlang.")
    for chat in _recipients("central_cash"):
        send(chat, text, [("Qabul qildim", f"trf:{transfer.pk}:ok")])


@_later
def expense_pending(expense):
    where = expense.source_label
    text = (f"Xarajat tasdiq kutmoqda: {where}\nSumma: {_money(expense.amount)}\n"
            f"{expense.category or ''} {expense.comment}".strip() + f"\nYozdi: {expense.created_by}")
    for chat in _recipients("approve"):
        send(chat, text, [("Tasdiqlash", f"spd:{expense.pk}:ok"), ("Rad etish", f"spd:{expense.pk}:no")])


@_later
def expense_spend_decided(expense):
    if not expense.created_by.telegram_id:
        return
    ok = expense.status == "approved"
    send(expense.created_by.telegram_id,
         f"Xarajat {'TASDIQLANDI' if ok else 'rad etildi'}: {_money(expense.amount)} {expense.comment}"
         + (f"\nIzoh: {expense.decision_comment}" if expense.decision_comment else ""))


@_later
def enrollment_reviewed(enrollment):
    if enrollment.review_status == "approved" or not enrollment.created_by.telegram_id:
        return
    send(enrollment.created_by.telegram_id,
         f"{enrollment.student} ({enrollment.group.number}-guruh): {enrollment.get_review_status_display()}.\n"
         f"Buxgalter izohi: {enrollment.review_comment}")
