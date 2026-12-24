"""Pul bilan bog'liq barcha amallar shu yerda.

Qoidalar:
- Har bir pul harakati LedgerEntry orqali yoziladi; qoldiq qo'lda o'zgarmaydi.
- Filial kirim kassasidan faqat markazga topshirish mumkin (xarajat yo'q).
- Naqd to'lov filial kassasiga; karta/terminal/o'tkazma markaziy bank hisobiga, markaz tasdig'idan keyin.
- Filial savdo (kirim) pulini markaziy kassaga yoki inkassatsiya bilan tanlangan bank hisobiga yuboradi;
  bosh buxgalter (naqdni markaziy kassir ham) qabul qilmaguncha pul savdo kassasi qoldig'ida turadi,
  lekin "band": uni qayta yuborib bo'lmaydi. Kassadan faqat qabul qilinganda yechiladi.
- Markaziy kassadan bankka: kassir yuboradi, buxgalter bankda ko'rib tasdiqlaydi. Bankdan naqd: buxgalter yozadi,
  kassir pulni olgach tasdiqlaydi. Bank hisobidan xarajatni faqat bosh buxgalter yozadi.
- Xarajat kassasiga markaz oylik pul yuboradi, filial qabul qiladi; ortgan pulni markazga qaytarish mumkin.
- Har bir xarajat, pul so'rovi va pul qaytarish bosh buxgalter tasdig'idan o'tadi (summa chegarasi yo'q).
  Xarajat puli hisobdan faqat tasdiqdan keyin yechiladi.
"""

from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from apps.accounts.models import Branch
from apps.students.models import Enrollment, ExternalSchool, GroupTransfer, Student

from . import notify
from .models import (
    CashAccount,
    CashTransfer,
    Expense,
    ExpenseRequest,
    ExternalSchoolPayment,
    LedgerEntry,
    Payment,
    PaymentMethod,
    Refund,
)


# --- yordamchilar -----------------------------------------------------------

def _require(user, *capabilities: str):
    """Sanab o'tilgan huquqlardan kamida bittasi bo'lishi kerak."""
    if not any(user.can(c) for c in capabilities):
        raise PermissionDenied("Bu amal uchun huquqingiz yo'q.")


def _require_branch(user, branch: Branch):
    if user.sees_all_branches:
        return
    if user.branch_id != branch.id:
        raise PermissionDenied("Bu boshqa filialga tegishli.")


def _positive(amount) -> Decimal:
    amount = Decimal(amount)
    if amount <= 0:
        raise ValidationError("Summa noldan katta bo'lishi kerak.")
    return amount


def _post(account: CashAccount, amount: Decimal, doc, user, comment=""):
    return LedgerEntry.objects.create(
        account=account,
        amount=amount,
        doc_type=doc._meta.model_name,
        doc_id=doc.pk,
        comment=comment,
        created_by=user,
    )


def _locked_balance(account: CashAccount) -> Decimal:
    # Bir vaqtda ikki amal qoldiqni buzmasligi uchun kassa qatorini bloklaymiz.
    CashAccount.objects.select_for_update().filter(pk=account.pk).first()
    return Decimal(account.balance)


def lock_account(account: CashAccount):
    CashAccount.objects.select_for_update().filter(pk=account.pk).first()


def get_account(branch: Branch, kind: str) -> CashAccount:
    if kind == CashAccount.Kind.CENTRAL_BANK:
        # Bir nechta bank hisobi bo'lishi mumkin: birinchisi asosiy hisob.
        account = CashAccount.objects.filter(branch=branch, kind=kind).order_by("id").first()
        return account or CashAccount.objects.create(branch=branch, kind=kind)
    account, _ = CashAccount.objects.get_or_create(branch=branch, kind=kind)
    return account


def bank_accounts():
    return CashAccount.objects.filter(kind=CashAccount.Kind.CENTRAL_BANK).order_by("id")


def pending_expenses_total(account: CashAccount) -> Decimal:
    return Expense.objects.filter(account=account, status=Expense.Status.PENDING).aggregate(s=Sum("amount"))["s"] or Decimal(0)


# Bu turlarda pul qabul qilinmaguncha yuborgan kassaning qoldig'ida turadi.
HELD_KINDS = (CashTransfer.Kind.HANDOVER, CashTransfer.Kind.COLLECTION,
              CashTransfer.Kind.BANK_DEPOSIT, CashTransfer.Kind.BANK_WITHDRAW)


def sent_total(account: CashAccount) -> Decimal:
    """Yuborilgan, lekin hali tasdiqlanmagan pul: qoldiqda turibdi, ammo band."""
    return CashTransfer.objects.filter(
        from_account=account, status=CashTransfer.Status.IN_TRANSIT, kind__in=HELD_KINDS,
    ).aggregate(s=Sum("amount"))["s"] or Decimal(0)


def available_balance(account: CashAccount) -> Decimal:
    """Qoldiqdan tasdiq kutayotgan xarajat va yuborilgan savdo puli ayirilgan summa: shuncha pulni ishlatish mumkin."""
    return Decimal(account.balance) - pending_expenses_total(account) - sent_total(account)


def _require_sendable(source: CashAccount, amount: Decimal):
    _locked_balance(source)
    if available_balance(source) < amount:
        raise ValidationError("Kassada buncha bo'sh pul yo'q (yuborilgan, lekin hali tasdiqlanmagan pul ham hisobga olinadi).")


def _debited(transfer: CashTransfer) -> Decimal:
    """Shu o'tkazma bo'yicha yuborgan kassadan jurnalda yechilgan summa."""
    net = LedgerEntry.objects.filter(
        account=transfer.from_account, doc_type=transfer._meta.model_name, doc_id=transfer.pk,
    ).aggregate(s=Sum("amount"))["s"] or Decimal(0)
    return -net


def central_branch() -> Branch:
    return Branch.objects.get(is_central=True)


# --- boshlang'ich ma'lumot (dastur ishga tushganda) --------------------------

OPENING_DOCS = ("openingbalance", "importjob")


def opening_state(account: CashAccount) -> dict:
    """Kassaning boshlang'ich qoldig'i: kiritilganmi va hali tuzatsa bo'ladimi."""
    opening = account.entries.filter(doc_type__in=OPENING_DOCS)
    entered = opening.exists()
    return {
        "entered": entered,
        "amount": opening.aggregate(s=Sum("amount"))["s"] or Decimal(0),
        "editable": not entered or not account.entries.exclude(doc_type__in=OPENING_DOCS).exists(),
    }


@transaction.atomic
def set_opening_balance(*, account: CashAccount, amount, user) -> Decimal:
    """Kassa yoki bankda dastur ishga tushganda turgan pul. Har kassaga bir marta yoziladi.

    Kassada boshqa harakat boshlanmagan bo'lsa, xatoni tuzatsa bo'ladi: farqi alohida yozuv bo'lib tushadi.
    """
    _require(user, "accounting", "import_data")
    amount = Decimal(amount)
    if amount < 0:
        raise ValidationError("Qoldiq manfiy bo'lishi mumkin emas.")
    lock_account(account)
    state = opening_state(account)
    if not state["editable"]:
        raise ValidationError(f"{account}: boshlang'ich qoldiq yozilgan va kassa ishlay boshlagan, endi o'zgartirib bo'lmaydi.")
    diff = amount - state["amount"]
    if diff:
        LedgerEntry.objects.create(
            account=account, amount=diff, doc_type="openingbalance", doc_id=account.pk, created_by=user,
            comment="Boshlang'ich qoldiq tuzatildi" if state["entered"] else "Boshlang'ich qoldiq (qo'lda)",
        )
    return amount


@transaction.atomic
def add_old_student(*, group, student_data: dict, price, discount, paid, date, contract_number="", user) -> Enrollment:
    """Dastur ishga tushishidan oldin o'qiyotgan o'quvchi. Oldingi to'lovi kassaga tushmaydi, faqat qarzini kamaytiradi.

    Buxgalter kiritsa darhol tasdiqlangan bo'ladi; filial kiritsa oldingi to'lovini bosh buxgalter tekshiradi.
    """
    _require(user, "payments", "accounting", "import_data")
    _require_branch(user, group.branch)
    price, discount, paid = Decimal(price), Decimal(discount or 0), Decimal(paid or 0)
    if discount > price:
        raise ValidationError("Chegirma shartnoma narxidan katta.")
    if paid > price - discount:
        raise ValidationError("To'langan summa shartnoma summasidan katta.")
    # Ikki marta bosilganda yoki ikki kishi kiritganda takror yozilmasligi uchun guruhni bloklaymiz.
    type(group).objects.select_for_update().filter(pk=group.pk).first()
    active = Enrollment.objects.filter(status=Enrollment.Status.ACTIVE)
    pinfl = student_data.get("pinfl") or ""
    if pinfl and active.filter(student__pinfl=pinfl).exists():
        raise ValidationError("Bu JSHSHIR bilan faol o'quvchi allaqachon bor.")
    same = active.filter(group=group, student__last_name__iexact=student_data["last_name"], student__first_name__iexact=student_data["first_name"])
    if any(not (pinfl and e.student.pinfl) for e in same.select_related("student")):
        raise ValidationError("Bu guruhda shu ismli o'quvchi allaqachon bor. Boshqa odam bo'lsa, ikkalasiga JSHSHIR kiriting.")
    trusted = user.can("accounting") or user.can("import_data")
    now = timezone.now()
    return Enrollment.objects.create(
        student=Student.objects.create(**student_data), group=group, contract_number=contract_number,
        price=price, discount=discount, carried_over=paid, is_opening=True, date=date, created_by=user,
        review_status=Enrollment.Review.APPROVED if trusted else Enrollment.Review.PENDING,
        review_comment="Eski o'quvchi", reviewed_by=user if trusted else None, reviewed_at=now if trusted else None,
    )


def can_delete_old_student(user, enrollment: Enrollment) -> bool:
    if not enrollment.is_opening or enrollment.status != Enrollment.Status.ACTIVE:
        return False
    if not user.sees_all_branches and user.branch_id != enrollment.group.branch_id:
        return False
    if not (user.can("accounting") or user.can("import_data")
            or (enrollment.created_by_id == user.pk and enrollment.review_status != Enrollment.Review.APPROVED)):
        return False
    return not (enrollment.payments.exists() or enrollment.refunds.exists() or enrollment.transfers_out.exists())


@transaction.atomic
def delete_old_student(*, enrollment: Enrollment, user) -> bool:
    """Xato kiritilgan eski o'quvchini o'chirish: faqat hali pul harakati bo'lmagan bo'lsa."""
    enrollment = Enrollment.objects.select_for_update().get(pk=enrollment.pk)
    if not can_delete_old_student(user, enrollment):
        raise ValidationError("Bu o'quvchini o'chirib bo'lmaydi.")
    student = enrollment.student
    enrollment.delete()
    if not student.enrollments.exists():
        student.delete()
    return True


# --- o'quvchi to'lovlari ----------------------------------------------------

@transaction.atomic
def receive_payment(*, enrollment: Enrollment, amount, method: str, user, receipt_number="", comment="", branch=None) -> Payment:
    """Kassir to'lov qabul qiladi. Naqd darhol tasdiqlanadi, qolganlari markaz tasdig'ini kutadi."""
    _require(user, "payments")
    # branch: pul qaysi kassada olingani. Berilmasa, kassirning o'z filiali.
    branch = branch or user.branch or enrollment.group.branch
    _require_branch(user, enrollment.group.branch)
    _require_branch(user, branch)
    amount = _positive(amount)
    if enrollment.status != Enrollment.Status.ACTIVE:
        raise ValidationError("Shartnoma faol emas.")

    if method == PaymentMethod.CASH:
        account = get_account(branch, CashAccount.Kind.CENTRAL_CASH if branch.is_central else CashAccount.Kind.BRANCH_INCOME)
        status = Payment.Status.CONFIRMED
    else:
        account = get_account(central_branch(), CashAccount.Kind.CENTRAL_BANK)
        status = Payment.Status.PENDING

    payment = Payment.objects.create(
        enrollment=enrollment, amount=amount, method=method, account=account, branch=branch,
        status=status, receipt_number=receipt_number, comment=comment, created_by=user,
    )
    if status == Payment.Status.CONFIRMED:
        payment.confirmed_at = timezone.now()
        payment.confirmed_by = user
        payment.save(update_fields=["confirmed_at", "confirmed_by"])
        _post(account, amount, payment, user, "O'quvchi to'lovi (naqd)")
    else:
        notify.bank_payment_pending(payment)
    return payment


@transaction.atomic
def confirm_bank_payment(*, payment: Payment, user, approve=True, comment="") -> Payment:
    """Markaziy kassir yoki bosh buxgalter karta/terminal/o'tkazma to'lovini bank ko'chirmasi bilan solishtirib tasdiqlaydi."""
    _require(user, "central_cash", "accounting")
    payment = Payment.objects.select_for_update().get(pk=payment.pk)
    if payment.status != Payment.Status.PENDING:
        raise ValidationError("To'lov allaqachon ko'rib chiqilgan.")
    payment.confirmed_by = user
    payment.confirmed_at = timezone.now()
    if approve:
        payment.status = Payment.Status.CONFIRMED
        _post(payment.account, payment.amount, payment, user, "O'quvchi to'lovi (bank)")
    else:
        payment.status = Payment.Status.REJECTED
        payment.comment = comment or payment.comment
    payment.save()
    return payment


# --- filialdan markazga topshirish -----------------------------------------

@transaction.atomic
def send_to_central(*, branch: Branch, amount, user, courier="", comment="") -> CashTransfer:
    _require(user, "branch_cash")
    _require_branch(user, branch)
    amount = _positive(amount)
    source = get_account(branch, CashAccount.Kind.BRANCH_INCOME)
    _require_sendable(source, amount)
    transfer = CashTransfer.objects.create(
        kind=CashTransfer.Kind.HANDOVER,
        from_account=source,
        to_account=get_account(central_branch(), CashAccount.Kind.CENTRAL_CASH),
        amount=amount, courier=courier, comment=comment, sent_by=user,
    )
    notify.handover_sent(transfer)
    return transfer


def _require_receiver(user, transfer: CashTransfer):
    """Kim qabul qiladi: naqd markazga — markaziy kassir yoki buxgalter; bankka — buxgalter; filialga — filial."""
    K = CashTransfer.Kind
    if transfer.kind in (K.HANDOVER, K.RETURN):
        _require(user, "central_cash", "accounting")
    elif transfer.kind in (K.COLLECTION, K.BANK_DEPOSIT):
        _require(user, "accounting")
    elif transfer.kind == K.BANK_WITHDRAW:
        _require(user, "central_cash")
    else:
        _require(user, "branch_cash")
        _require_branch(user, transfer.to_account.branch)


def can_receive(user, transfer: CashTransfer) -> bool:
    try:
        _require_receiver(user, transfer)
    except PermissionDenied:
        return False
    return True


@transaction.atomic
def send_to_bank(*, branch: Branch, amount, bank_account: CashAccount, user, courier="", comment="") -> CashTransfer:
    """Inkassatsiya: savdo pulini tanlangan bank hisobiga. Buxgalter bank ko'chirmasini ko'rib qabul qiladi."""
    _require(user, "branch_cash")
    _require_branch(user, branch)
    amount = _positive(amount)
    if bank_account.kind != CashAccount.Kind.CENTRAL_BANK:
        raise ValidationError("Bank hisobini tanlang.")
    source = get_account(branch, CashAccount.Kind.BRANCH_INCOME)
    _require_sendable(source, amount)
    transfer = CashTransfer.objects.create(
        kind=CashTransfer.Kind.COLLECTION, from_account=source, to_account=bank_account,
        amount=amount, courier=courier, comment=comment, sent_by=user,
    )
    notify.collection_sent(transfer)
    return transfer


@transaction.atomic
def central_to_bank(*, amount, bank_account: CashAccount, user, courier="", comment="") -> CashTransfer:
    """Markaziy kassir naqdni bankka topshiradi. Buxgalter bankda ko'rguncha pul kassada (band) turadi."""
    _require(user, "central_cash")
    amount = _positive(amount)
    if bank_account.kind != CashAccount.Kind.CENTRAL_BANK:
        raise ValidationError("Bank hisobini tanlang.")
    source = get_account(central_branch(), CashAccount.Kind.CENTRAL_CASH)
    _require_sendable(source, amount)
    transfer = CashTransfer.objects.create(
        kind=CashTransfer.Kind.BANK_DEPOSIT, from_account=source, to_account=bank_account,
        amount=amount, courier=courier, comment=comment, sent_by=user,
    )
    notify.bank_deposit_sent(transfer)
    return transfer


@transaction.atomic
def bank_to_central(*, amount, bank_account: CashAccount, user, courier="", comment="") -> CashTransfer:
    """Buxgalter bankdan naqd yechishni yozadi. Markaziy kassir pulni olgach tasdiqlaydi."""
    _require(user, "accounting")
    amount = _positive(amount)
    if bank_account.kind != CashAccount.Kind.CENTRAL_BANK:
        raise ValidationError("Bank hisobini tanlang.")
    _require_sendable(bank_account, amount)
    transfer = CashTransfer.objects.create(
        kind=CashTransfer.Kind.BANK_WITHDRAW, from_account=bank_account,
        to_account=get_account(central_branch(), CashAccount.Kind.CENTRAL_CASH),
        amount=amount, courier=courier, comment=comment, sent_by=user,
    )
    notify.bank_withdraw_sent(transfer)
    return transfer


@transaction.atomic
def send_deposit(*, branch: Branch, amount, user, comment="") -> CashTransfer:
    """Markaz filial xarajat kassasiga oylik pul yuboradi. Filial menejeri qabul qilgach kassaga tushadi."""
    _require(user, "central_cash")
    amount = _positive(amount)
    if branch.is_central:
        raise ValidationError("Filialni tanlang.")
    source = get_account(central_branch(), CashAccount.Kind.CENTRAL_CASH)
    _locked_balance(source)
    if available_balance(source) < amount:
        raise ValidationError("Markaziy kassada yetarli bo'sh pul yo'q (tasdiq kutayotgan pullar ham hisobga olinadi).")
    transfer = CashTransfer.objects.create(
        kind=CashTransfer.Kind.DEPOSIT, from_account=source,
        to_account=get_account(branch, CashAccount.Kind.BRANCH_EXPENSE),
        amount=amount, comment=comment, sent_by=user,
    )
    _post(source, -amount, transfer, user, "Oylik xarajat puli yuborildi (yo'lda)")
    notify.expense_funded(transfer)
    return transfer


@transaction.atomic
def return_leftover(*, branch: Branch, amount, user, courier="", comment="") -> CashTransfer:
    """Filial xarajat kassasida ortgan pulni markaziy kassaga qaytaradi."""
    _require(user, "branch_cash")
    _require_branch(user, branch)
    amount = _positive(amount)
    source = get_account(branch, CashAccount.Kind.BRANCH_EXPENSE)
    _locked_balance(source)
    if available_balance(source) < amount:
        raise ValidationError("Xarajat kassasida buncha bo'sh pul yo'q (tasdiq kutayotgan xarajatlar ham hisobga olinadi).")
    transfer = CashTransfer.objects.create(
        kind=CashTransfer.Kind.RETURN, from_account=source,
        to_account=get_account(central_branch(), CashAccount.Kind.CENTRAL_CASH),
        amount=amount, courier=courier, comment=comment, sent_by=user,
    )
    _post(source, -amount, transfer, user, "Xarajat qoldig'i markazga qaytarildi (yo'lda)")
    notify.handover_sent(transfer)
    return transfer


@transaction.atomic
def accept_transfer(*, transfer: CashTransfer, user, received_amount=None, comment="") -> CashTransfer:
    """Qabul qiluvchi 'Qabul qildim' bosadi. Farq bo'lsa, haqiqiy summa yoziladi."""
    transfer = CashTransfer.objects.select_for_update().get(pk=transfer.pk)
    if transfer.status != CashTransfer.Status.IN_TRANSIT:
        raise ValidationError("O'tkazma allaqachon yopilgan.")
    _require_receiver(user, transfer)

    received = transfer.amount if received_amount is None else Decimal(received_amount)
    if received < 0 or received > transfer.amount:
        raise ValidationError("Qabul qilingan summa noto'g'ri.")
    transfer.received_amount = received
    transfer.status = CashTransfer.Status.ACCEPTED
    transfer.accepted_by = user
    transfer.accepted_at = timezone.now()
    if comment:
        transfer.comment = comment
    transfer.save()
    # Savdo puli yuborilganda emas, shu yerda yechiladi; qolgan turlar yuborilganda yechilgan.
    remaining = transfer.amount - _debited(transfer)
    if remaining > 0:
        _locked_balance(transfer.from_account)
        _post(transfer.from_account, -remaining, transfer, user, "O'tkazma qabul qilindi, kassadan yechildi")
    _post(transfer.to_account, received, transfer, user, "O'tkazma qabul qilindi")
    shortage = transfer.amount - received
    if shortage:
        # Kamomad manba kassada "qaytarilgan" emas: u alohida kamomad sifatida jurnalda qoladi.
        transfer.comment = (transfer.comment + f" | Kamomad: {shortage}").strip(" |")
        transfer.save(update_fields=["comment"])
    notify.transfer_closed(transfer)
    return transfer


@transaction.atomic
def reject_transfer(*, transfer: CashTransfer, user, comment="") -> CashTransfer:
    transfer = CashTransfer.objects.select_for_update().get(pk=transfer.pk)
    if transfer.status != CashTransfer.Status.IN_TRANSIT:
        raise ValidationError("O'tkazma allaqachon yopilgan.")
    _require_receiver(user, transfer)
    transfer.status = CashTransfer.Status.REJECTED
    transfer.comment = comment or transfer.comment
    transfer.accepted_by = user
    transfer.accepted_at = timezone.now()
    transfer.save()
    debited = _debited(transfer)
    if debited > 0:
        _post(transfer.from_account, debited, transfer, user, "O'tkazma rad etildi, pul qaytdi")
    notify.transfer_closed(transfer)
    return transfer


# --- xarajat so'rovlari ----------------------------------------------------

@transaction.atomic
def request_expense(*, branch: Branch, amount, purpose: str, user, category=None) -> ExpenseRequest:
    _require(user, "branch_cash")
    _require_branch(user, branch)
    req = ExpenseRequest.objects.create(
        branch=branch, amount=_positive(amount), purpose=purpose, category=category, requested_by=user,
    )
    notify.expense_requested(req)
    return req


@transaction.atomic
def decide_expense(*, request: ExpenseRequest, user, approve: bool, comment="") -> ExpenseRequest:
    """Bosh buxgalter. Summa chegarasi yo'q: har bir so'rov shu yerdan o'tadi."""
    _require(user, "approve")
    request = ExpenseRequest.objects.select_for_update().get(pk=request.pk)
    if request.status != ExpenseRequest.Status.PENDING:
        raise ValidationError("So'rov allaqachon ko'rib chiqilgan.")
    request.status = ExpenseRequest.Status.APPROVED if approve else ExpenseRequest.Status.REJECTED
    request.decided_by = user
    request.decided_at = timezone.now()
    request.decision_comment = comment
    request.save()
    notify.expense_decided(request)
    return request


@transaction.atomic
def fund_expense(*, request: ExpenseRequest, user, comment="") -> CashTransfer:
    """Markaziy kassir tasdiqlangan so'rov bo'yicha filialga pul chiqaradi."""
    _require(user, "central_cash")
    request = ExpenseRequest.objects.select_for_update().get(pk=request.pk)
    if request.status != ExpenseRequest.Status.APPROVED:
        raise ValidationError("So'rov buxgalter tomonidan tasdiqlanmagan.")
    source = get_account(central_branch(), CashAccount.Kind.CENTRAL_CASH)
    _locked_balance(source)
    if available_balance(source) < request.amount:
        raise ValidationError("Markaziy kassada yetarli bo'sh pul yo'q (tasdiq kutayotgan pullar ham hisobga olinadi).")
    transfer = CashTransfer.objects.create(
        kind=CashTransfer.Kind.EXPENSE_FUNDING,
        from_account=source,
        to_account=get_account(request.branch, CashAccount.Kind.BRANCH_EXPENSE),
        amount=request.amount, comment=comment, expense_request=request, sent_by=user,
    )
    _post(source, -request.amount, transfer, user, "Xarajat puli berildi (yo'lda)")
    request.status = ExpenseRequest.Status.FUNDED
    request.save(update_fields=["status"])
    notify.expense_funded(transfer)
    return transfer


@transaction.atomic
def record_expense(*, account: CashAccount, amount, user, date, category=None, supplier=None, comment="", receipt=None,
                   for_branch=None) -> Expense:
    if account.kind == CashAccount.Kind.BRANCH_INCOME:
        raise ValidationError("Filial savdo kassasidan xarajat qilib bo'lmaydi; pul markazga yoki bankka yuboriladi.")
    if account.kind == CashAccount.Kind.BRANCH_EXPENSE:
        _require(user, "branch_cash")
        _require_branch(user, account.branch)
        for_branch = None
    elif account.kind == CashAccount.Kind.CENTRAL_BANK:
        _require(user, "accounting")
    else:
        _require(user, "central_cash", "accounting")
    amount = _positive(amount)
    _locked_balance(account)
    if available_balance(account) < amount:
        raise ValidationError("Hisobda yetarli pul yo'q (tasdiq kutayotgan xarajatlar ham hisobga olinadi).")
    expense = Expense.objects.create(
        account=account, amount=amount, created_by=user, date=date,
        category=category, supplier=supplier, comment=comment, receipt=receipt or "", for_branch=for_branch,
    )
    notify.expense_pending(expense)
    return expense


@transaction.atomic
def decide_spend(*, expense: Expense, user, approve: bool, comment="") -> Expense:
    """Bosh buxgalter yozilgan xarajatni tasdiqlaydi: shundagina pul hisobdan yechiladi."""
    _require(user, "approve")
    expense = Expense.objects.select_for_update().get(pk=expense.pk)
    if expense.status != Expense.Status.PENDING:
        raise ValidationError("Xarajat allaqachon ko'rib chiqilgan.")
    expense.decided_by = user
    expense.decided_at = timezone.now()
    expense.decision_comment = comment
    if approve:
        if _locked_balance(expense.account) - sent_total(expense.account) < expense.amount:
            raise ValidationError("Hisobda yetarli pul yo'q.")
        expense.status = Expense.Status.APPROVED
        expense.save()
        _post(expense.account, -expense.amount, expense, user, expense.comment or "Xarajat")
    else:
        expense.status = Expense.Status.REJECTED
        expense.save()
    notify.expense_spend_decided(expense)
    return expense


# --- guruhga o'tkazish va pul qaytarish -------------------------------------

@transaction.atomic
def transfer_to_group(*, enrollment: Enrollment, new_group, user, price=None, discount=Decimal(0), date=None) -> Enrollment:
    """To'langan summa yangi shartnomaga o'tadi; kassalarda pul harakati yo'q."""
    _require(user, "payments")
    _require_branch(user, enrollment.group.branch)
    enrollment = Enrollment.objects.select_for_update().get(pk=enrollment.pk)
    if enrollment.status != Enrollment.Status.ACTIVE:
        raise ValidationError("Shartnoma faol emas.")
    if open_refunds_total(enrollment):
        raise ValidationError("Bu o'quvchida yopilmagan pul qaytarish so'rovi bor. Avval u hal bo'lsin.")
    # Bank tasdig'ini kutayotgan to'lovlar yangi shartnomaga ko'chadi: tasdiqlangach yangi qarz kamayadi.
    pending = list(enrollment.payments.select_for_update().filter(status=Payment.Status.PENDING).values_list("pk", flat=True))
    paid = enrollment.paid
    date = date or timezone.localdate()
    new = Enrollment.objects.create(
        student=enrollment.student, group=new_group,
        price=new_group.price if price is None else price, discount=discount,
        date=date, carried_over=paid, created_by=user,
        # Hujjatlar o'zgarmaydi: buxgalter tekshiruvi natijasi yangi guruhga ham o'tadi.
        contract_number=enrollment.contract_number, contract_file=enrollment.contract_file,
        review_status=enrollment.review_status, review_comment=enrollment.review_comment,
        reviewed_by=enrollment.reviewed_by, reviewed_at=enrollment.reviewed_at,
    )
    Payment.objects.filter(pk__in=pending).update(enrollment=new)
    GroupTransfer.objects.create(from_enrollment=enrollment, to_enrollment=new, amount=paid, date=date, created_by=user)
    enrollment.status = Enrollment.Status.TRANSFERRED
    enrollment.save(update_fields=["status"])
    return new


def open_refunds_total(enrollment: Enrollment, exclude=None) -> Decimal:
    """So'ralgan yoki tasdiqlangan, lekin hali berilmagan qaytarishlar summasi."""
    qs = enrollment.refunds.filter(status__in=[Refund.Status.PENDING, Refund.Status.APPROVED])
    if exclude is not None:
        qs = qs.exclude(pk=exclude.pk)
    return sum((r.requested_amount if r.approved_amount is None else r.approved_amount for r in qs), Decimal(0))


@transaction.atomic
def request_refund(*, enrollment: Enrollment, amount, reason: str, user) -> Refund:
    _require(user, "payments")
    _require_branch(user, enrollment.group.branch)
    amount = _positive(amount)
    enrollment = Enrollment.objects.select_for_update().get(pk=enrollment.pk)
    if enrollment.status != Enrollment.Status.ACTIVE:
        raise ValidationError("Shartnoma faol emas.")
    if open_refunds_total(enrollment):
        raise ValidationError("Bu o'quvchi uchun pul qaytarish so'rovi allaqachon yuborilgan.")
    if amount > enrollment.paid:
        raise ValidationError("Qaytariladigan summa to'langan summadan katta.")
    refund = Refund.objects.create(enrollment=enrollment, requested_amount=amount, reason=reason, requested_by=user)
    notify.refund_requested(refund)
    return refund


@transaction.atomic
def decide_refund(*, refund: Refund, user, approve: bool, approved_amount=None) -> Refund:
    _require(user, "approve")
    refund = Refund.objects.select_for_update().get(pk=refund.pk)
    if refund.status != Refund.Status.PENDING:
        raise ValidationError("So'rov allaqachon ko'rib chiqilgan.")
    refund.decided_by = user
    if approve:
        amount = _positive(refund.requested_amount if approved_amount is None else approved_amount)
        enrollment = Enrollment.objects.select_for_update().get(pk=refund.enrollment_id)
        others = sum((r.approved_amount for r in enrollment.refunds.filter(status=Refund.Status.APPROVED)), Decimal(0))
        if amount > enrollment.paid - others:
            raise ValidationError("Summa o'quvchi to'lagan puldan katta yoki bu pul boshqa so'rov bilan qaytarilgan.")
        refund.status = Refund.Status.APPROVED
        refund.approved_amount = amount
    else:
        refund.status = Refund.Status.REJECTED
    refund.save()
    return refund


@transaction.atomic
def pay_refund(*, refund: Refund, account: CashAccount, user) -> Refund:
    _require(user, "central_cash")
    if account.kind not in (CashAccount.Kind.CENTRAL_CASH, CashAccount.Kind.CENTRAL_BANK):
        raise ValidationError("Pul faqat markaziy kassa yoki bankdan qaytariladi.")
    refund = Refund.objects.select_for_update().get(pk=refund.pk)
    if refund.status != Refund.Status.APPROVED:
        raise ValidationError("Qaytarish buxgalter tomonidan tasdiqlanmagan.")
    enrollment = Enrollment.objects.select_for_update().get(pk=refund.enrollment_id)
    if refund.approved_amount > enrollment.paid:
        raise ValidationError("Bu o'quvchining puli allaqachon qaytarilgan yoki boshqa guruhga o'tkazilgan.")
    _locked_balance(account)
    if available_balance(account) < refund.approved_amount:
        raise ValidationError("Hisobda yetarli bo'sh pul yo'q (tasdiq kutayotgan pullar ham hisobga olinadi).")
    refund.status = Refund.Status.PAID
    refund.account = account
    refund.paid_by = user
    refund.save()
    _post(account, -refund.approved_amount, refund, user, "O'quvchiga pul qaytarildi")
    enrollment.status = Enrollment.Status.CANCELLED
    enrollment.save(update_fields=["status"])
    return refund


# --- bosh buxgalter: yangi o'quvchilar tekshiruvi ---------------------------

@transaction.atomic
def review_enrollment(*, enrollment: Enrollment, user, decision: str, comment="") -> Enrollment:
    """decision: approved | held | rejected. Kutish va rad etishda izoh majburiy."""
    _require(user, "accounting")
    R = Enrollment.Review
    if decision not in (R.APPROVED, R.HELD, R.REJECTED):
        raise ValidationError("Qaror noto'g'ri.")
    if decision != R.APPROVED and not comment.strip():
        raise ValidationError("Menejer nimani tuzatishi kerakligini izohda yozing.")
    enrollment = Enrollment.objects.select_for_update().get(pk=enrollment.pk)
    enrollment.review_status = decision
    enrollment.review_comment = comment.strip()
    enrollment.reviewed_by = user
    enrollment.reviewed_at = timezone.now()
    enrollment.save(update_fields=["review_status", "review_comment", "reviewed_by", "reviewed_at"])
    notify.enrollment_reviewed(enrollment)
    return enrollment


def resubmit_enrollment(*, enrollment: Enrollment, user) -> Enrollment:
    """Menejer kamchilikni tuzatdi: o'quvchi yana buxgalter tekshiruviga tushadi."""
    _require(user, "payments")
    _require_branch(user, enrollment.group.branch)
    if enrollment.review_status in (Enrollment.Review.HELD, Enrollment.Review.REJECTED):
        enrollment.review_status = Enrollment.Review.PENDING
        enrollment.save(update_fields=["review_status"])
    return enrollment


# --- tashqi avtomaktablar ----------------------------------------------------

@transaction.atomic
def receive_school_payment(*, school: ExternalSchool, amount, account: CashAccount, user, date=None, comment="") -> ExternalSchoolPayment:
    """Tashqi avtomaktab qarzini to'ladi: naqd markaziy kassaga yoki bank hisobiga."""
    _require(user, "accounting")
    if account.kind not in (CashAccount.Kind.CENTRAL_CASH, CashAccount.Kind.CENTRAL_BANK):
        raise ValidationError("Pul markaziy kassa yoki bank hisobiga tushadi.")
    payment = ExternalSchoolPayment.objects.create(
        school=school, amount=_positive(amount), account=account, date=date or timezone.localdate(),
        comment=comment, created_by=user,
    )
    _post(account, payment.amount, payment, user, f"Tashqi avtomaktab to'lovi: {school}")
    return payment
