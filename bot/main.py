"""Telegram bot: xodimlar uchun tasdiqlash tugmalari, xabarnomalar va direktor hisoboti.

Ishga tushirish: python -m bot.main  (TELEGRAM_BOT_TOKEN .env da bo'lishi kerak)
"""

import asyncio
import logging
import os

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from aiogram import Bot, Dispatcher, F  # noqa: E402
from aiogram.filters import Command, CommandStart  # noqa: E402
from aiogram.types import CallbackQuery, KeyboardButton, Message, ReplyKeyboardMarkup  # noqa: E402
from asgiref.sync import sync_to_async  # noqa: E402
from django.conf import settings  # noqa: E402

from apps.accounts.models import User  # noqa: E402
from apps.finance import services  # noqa: E402
from apps.finance.models import CashTransfer, Expense, ExpenseRequest, Payment, Refund  # noqa: E402
from apps.finance.reports import dashboard  # noqa: E402

dp = Dispatcher()


def _money(v) -> str:
    return f"{int(v):,}".replace(",", " ") + " so'm"


@sync_to_async
def _user_by_tg(tg_id):
    return User.objects.filter(telegram_id=tg_id, is_active=True).select_related("branch", "role").first()


@sync_to_async
def _link_phone(tg_id, phone):
    digits = "".join(ch for ch in phone if ch.isdigit())[-9:]
    user = User.objects.filter(phone__endswith=digits, is_active=True).select_related("role").first() if len(digits) == 9 else None
    if user:
        user.telegram_id = tg_id
        user.save(update_fields=["telegram_id"])
    return user


@dp.message(CommandStart())
async def start(message: Message):
    user = await _user_by_tg(message.from_user.id)
    if user:
        await message.answer(f"Salom, {user}! Rolingiz: {user.role_name}.\n/hisobot — qisqa hisobot")
        return
    kb = ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text="Telefon raqamni yuborish", request_contact=True)]], resize_keyboard=True)
    await message.answer("Tizimga ulanish uchun telefon raqamingizni yuboring.", reply_markup=kb)


@dp.message(F.contact)
async def contact(message: Message):
    if message.contact.user_id != message.from_user.id:
        await message.answer("Faqat o'z raqamingizni yuboring.")
        return
    user = await _link_phone(message.from_user.id, message.contact.phone_number)
    await message.answer(f"Ulandi: {user} ({user.role_name})" if user else "Bu raqam tizimda topilmadi. Administratorga murojaat qiling.")


@dp.message(Command("hisobot"))
async def report(message: Message):
    user = await _user_by_tg(message.from_user.id)
    if not user or not await sync_to_async(user.can)("reports"):
        await message.answer("Bu buyruq faqat markaziy ofis uchun.")
        return
    d = await sync_to_async(dashboard)()
    lines = [f"{a['name']}: {_money(a['balance'])}" for a in d["accounts"]]
    lines += [
        f"Yo'lda: {_money(d['in_transit'])}",
        f"O'quvchilar qarzi: {_money(d['students_debt'])}",
        f"Xizmatchilarga qarz: {_money(d['suppliers_debt'])}",
        f"Tasdiq kutayotgan xarajat so'rovlari: {d['pending']['expense_requests']}",
    ]
    await message.answer("\n".join(lines))


@dp.callback_query(F.data.startswith("exp:"))
async def expense_decision(cb: CallbackQuery):
    """Bosh buxgalterga yuborilgan xabardagi 'Tasdiqlash' / 'Rad etish' tugmalari: exp:<id>:ok | exp:<id>:no"""
    user = await _user_by_tg(cb.from_user.id)
    _, req_id, action = cb.data.split(":")
    try:
        req = await sync_to_async(ExpenseRequest.objects.get)(pk=int(req_id))
        await sync_to_async(services.decide_expense)(request=req, user=user, approve=action == "ok")
        await cb.message.edit_text(cb.message.text + ("\n\nTasdiqlandi" if action == "ok" else "\n\nRad etildi"))
    except Exception as exc:  # foydalanuvchiga tushunarli xabar
        await cb.answer(str(exc), show_alert=True)


@dp.callback_query(F.data.startswith("spd:"))
async def spend_decision(cb: CallbackQuery):
    """Bosh buxgalter: yozilgan xarajatni tasdiqlash. spd:<id>:ok | spd:<id>:no"""
    user = await _user_by_tg(cb.from_user.id)
    _, eid, action = cb.data.split(":")
    try:
        e = await sync_to_async(Expense.objects.get)(pk=int(eid))
        await sync_to_async(services.decide_spend)(expense=e, user=user, approve=action == "ok")
        await cb.message.edit_text(cb.message.text + ("\n\nTasdiqlandi" if action == "ok" else "\n\nRad etildi"))
    except Exception as exc:
        await cb.answer(str(exc), show_alert=True)


@dp.callback_query(F.data.startswith("trf:"))
async def transfer_accept(cb: CallbackQuery):
    """'Qabul qildim' tugmasi: trf:<id>:ok"""
    user = await _user_by_tg(cb.from_user.id)
    _, trf_id, _ = cb.data.split(":")
    try:
        trf = await sync_to_async(CashTransfer.objects.get)(pk=int(trf_id))
        await sync_to_async(services.accept_transfer)(transfer=trf, user=user)
        await cb.message.edit_text(cb.message.text + "\n\nQabul qilindi")
    except Exception as exc:
        await cb.answer(str(exc), show_alert=True)


@dp.callback_query(F.data.startswith("pay:"))
async def payment_decision(cb: CallbackQuery):
    """Markaziy kassir yoki buxgalter: bank to'lovini tasdiqlash. pay:<id>:ok | pay:<id>:no"""
    user = await _user_by_tg(cb.from_user.id)
    _, pid, action = cb.data.split(":")
    try:
        p = await sync_to_async(Payment.objects.get)(pk=int(pid))
        await sync_to_async(services.confirm_bank_payment)(payment=p, user=user, approve=action == "ok")
        await cb.message.edit_text(cb.message.text + ("\n\nTasdiqlandi" if action == "ok" else "\n\nRad etildi"))
    except Exception as exc:
        await cb.answer(str(exc), show_alert=True)


@dp.callback_query(F.data.startswith("ref:"))
async def refund_decision(cb: CallbackQuery):
    """Bosh buxgalter: pul qaytarishni tasdiqlash (so'ralgan summa bilan). ref:<id>:ok | ref:<id>:no"""
    user = await _user_by_tg(cb.from_user.id)
    _, rid, action = cb.data.split(":")
    try:
        r = await sync_to_async(Refund.objects.get)(pk=int(rid))
        await sync_to_async(services.decide_refund)(refund=r, user=user, approve=action == "ok")
        await cb.message.edit_text(cb.message.text + ("\n\nTasdiqlandi" if action == "ok" else "\n\nRad etildi"))
    except Exception as exc:
        await cb.answer(str(exc), show_alert=True)


async def main():
    logging.basicConfig(level=logging.INFO)
    if not settings.TELEGRAM_BOT_TOKEN:
        logging.warning("TELEGRAM_BOT_TOKEN .env da yo'q: bot o'chirilgan. Token qo'shib, xizmatni qayta ishga tushiring.")
        while True:
            await asyncio.sleep(3600)
    bot = Bot(settings.TELEGRAM_BOT_TOKEN)
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
