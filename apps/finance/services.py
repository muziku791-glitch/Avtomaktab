"""Pul bilan bog'liq barcha amallar shu yerda.

Qoidalar:
- Har bir pul harakati LedgerEntry orqali yoziladi; qoldiq qo'lda o'zgarmaydi.
- Filial kirim kassasidan faqat markazga topshirish mumkin (xarajat yo'q).
- Naqd to'lov filial kassasiga; karta/terminal/o'tkazma markaziy bank hisobiga, markaz tasdig'idan keyin.
- Har bir xarajat so'rovi va pul qaytarish bosh direktor tasdig'idan o'tadi.
- O'tkazma qabul qiluvchi "Qabul qildim" bosmaguncha "yo'lda" turadi.
"""

from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import Branch, Role
from apps.students.models import Enrollment, GroupTransfer

from . import notify
from .models import (
    CashAccount,
    CashTransfer,
    Expense,
    ExpenseRequest,
    LedgerEntry,
    Payment,
    PaymentMethod,
    Refund,
)


# --- yordamchilar -----------------------------------------------------------

def _require_role(user, *roles):
    if user.is_superuser:
        return
    if user.role not in roles:
        raise PermissionDenied("Bu amal uchun huquqingiz yo'q.")


def _require_branch(user, branch: Branch):
    if user.is_superuser or user.sees_all_branches:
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


def get_account(branch: Branch, kind: str) -> CashAccount:
    account, _ = CashAccount.objects.get_or_create(branch=branch, kind=kind)
    return account


def central_branch() -> Branch:
    return Branch.objects.get(is_central=True)


# --- o'quvchi to'lovlari ----------------------------------------------------

@transaction.atomic
def receive_payment(*, enrollment: Enrollment, amount, method: str, user, receipt_number="", comment="") -> Payment:
    """Kassir to'lov qabul qiladi. Naqd darhol tasdiqlanadi, qolganlari markaz tasdig'ini kutadi."""
    _require_role(user, Role.BRANCH_CASHIER, Role.BRANCH_MANAGER, Role.CENTRAL_CASHIER)
    branch = user.branch or enrollment.group.branch
    _require_branch(user, enrollment.group.branch)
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
    """Markaziy kassir karta/terminal/o'tkazma to'lovini bank ko'chirmasi bilan solishtirib tasdiqlaydi."""
    _require_role(user, Role.CENTRAL_CASHIER)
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
    _require_role(user, Role.BRANCH_CASHIER, Role.BRANCH_MANAGER)
    _require_branch(user, branch)
    amount = _positive(amount)
    source = get_account(branch, CashAccount.Kind.BRANCH_INCOME)
    if _locked_balance(source) < amount:
        raise ValidationError("Kassada buncha pul yo'q.")
    transfer = CashTransfer.objects.create(
        kind=CashTransfer.Kind.HANDOVER,
        from_account=source,
        to_account=get_account(central_branch(), CashAccount.Kind.CENTRAL_CASH),
        amount=amount, courier=courier, comment=comment, sent_by=user,
    )
    _post(source, -amount, transfer, user, "Markazga topshirildi (yo'lda)")
    notify.handover_sent(transfer)
    return transfer


@transaction.atomic
def accept_transfer(*, transfer: CashTransfer, user, received_amount=None, comment="") -> CashTransfer:
    """Qabul qiluvchi 'Qabul qildim' bosadi. Farq bo'lsa, haqiqiy summa yoziladi."""
    transfer = CashTransfer.objects.select_for_update().get(pk=transfer.pk)
    if transfer.status != CashTransfer.Status.IN_TRANSIT:
        raise ValidationError("O'tkazma allaqachon yopilgan.")
    if transfer.kind == CashTransfer.Kind.HANDOVER:
        _require_role(user, Role.CENTRAL_CASHIER)
    else:
        _require_role(user, Role.BRANCH_MANAGER, Role.BRANCH_CASHIER)
        _require_branch(user, transfer.to_account.branch)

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
    if transfer.kind == CashTransfer.Kind.HANDOVER:
        _require_role(user, Role.CENTRAL_CASHIER)
    else:
        _require_role(user, Role.BRANCH_MANAGER, Role.BRANCH_CASHIER)
        _require_branch(user, transfer.to_account.branch)
    transfer.status = CashTransfer.Status.REJECTED
    transfer.comment = comment or transfer.comment
    transfer.accepted_by = user
    transfer.accepted_at = timezone.now()
    transfer.save()
    _post(transfer.from_account, transfer.amount, transfer, user, "O'tkazma rad etildi, pul qaytdi")
    notify.transfer_closed(transfer)
    return transfer


# --- xarajat so'rovlari ----------------------------------------------------

@transaction.atomic
def request_expense(*, branch: Branch, amount, purpose: str, user, category=None) -> ExpenseRequest:
    _require_role(user, Role.BRANCH_MANAGER, Role.BRANCH_CASHIER)
    _require_branch(user, branch)
    req = ExpenseRequest.objects.create(
        branch=branch, amount=_positive(amount), purpose=purpose, category=category, requested_by=user,
    )
    notify.expense_requested(req)
    return req


@transaction.atomic
def decide_expense(*, request: ExpenseRequest, user, approve: bool, comment="") -> ExpenseRequest:
    """Faqat bosh direktor. Summa chegarasi yo'q: har bir so'rov shu yerdan o'tadi."""
    _require_role(user, Role.DIRECTOR)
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
    _require_role(user, Role.CENTRAL_CASHIER)
    request = ExpenseRequest.objects.select_for_update().get(pk=request.pk)
    if request.status != ExpenseRequest.Status.APPROVED:
        raise ValidationError("So'rov direktor tomonidan tasdiqlanmagan.")
    source = get_account(central_branch(), CashAccount.Kind.CENTRAL_CASH)
    if _locked_balance(source) < request.amount:
        raise ValidationError("Markaziy kassada yetarli pul yo'q.")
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
def record_expense(*, account: CashAccount, amount, user, date, category=None, supplier=None, comment="", receipt=None) -> Expense:
    if account.kind == CashAccount.Kind.BRANCH_INCOME:
        raise ValidationError("Filial kirim kassasidan xarajat qilib bo'lmaydi; pul markazga topshiriladi.")
    if account.kind == CashAccount.Kind.BRANCH_EXPENSE:
        _require_role(user, Role.BRANCH_MANAGER, Role.BRANCH_CASHIER)
        _require_branch(user, account.branch)
    else:
        _require_role(user, Role.CENTRAL_CASHIER)
    amount = _positive(amount)
    if _locked_balance(account) < amount:
        raise ValidationError("Hisobda yetarli pul yo'q.")
    expense = Expense.objects.create(
        account=account, amount=amount, created_by=user, date=date,
        category=category, supplier=supplier, comment=comment, receipt=receipt or "",
    )
    _post(account, -amount, expense, user, comment or "Xarajat")
    return expense


# --- guruhga o'tkazish va pul qaytarish -------------------------------------

@transaction.atomic
def transfer_to_group(*, enrollment: Enrollment, new_group, user, price=None, discount=Decimal(0), date=None) -> Enrollment:
    """To'langan summa yangi shartnomaga o'tadi; kassalarda pul harakati yo'q."""
    _require_role(user, Role.BRANCH_CASHIER, Role.BRANCH_MANAGER, Role.CENTRAL_CASHIER)
    _require_branch(user, enrollment.group.branch)
    enrollment = Enrollment.objects.select_for_update().get(pk=enrollment.pk)
    if enrollment.status != Enrollment.Status.ACTIVE:
        raise ValidationError("Shartnoma faol emas.")
    paid = enrollment.paid
    date = date or timezone.localdate()
    new = Enrollment.objects.create(
        student=enrollment.student, group=new_group,
        price=new_group.price if price is None else price, discount=discount,
        date=date, carried_over=paid, created_by=user,
    )
    GroupTransfer.objects.create(from_enrollment=enrollment, to_enrollment=new, amount=paid, date=date, created_by=user)
    enrollment.status = Enrollment.Status.TRANSFERRED
    enrollment.save(update_fields=["status"])
    return new


@transaction.atomic
def request_refund(*, enrollment: Enrollment, amount, reason: str, user) -> Refund:
    _require_role(user, Role.BRANCH_CASHIER, Role.BRANCH_MANAGER, Role.CENTRAL_CASHIER)
    _require_branch(user, enrollment.group.branch)
    amount = _positive(amount)
    if amount > enrollment.paid:
        raise ValidationError("Qaytariladigan summa to'langan summadan katta.")
    refund = Refund.objects.create(enrollment=enrollment, requested_amount=amount, reason=reason, requested_by=user)
    notify.refund_requested(refund)
    return refund


@transaction.atomic
def decide_refund(*, refund: Refund, user, approve: bool, approved_amount=None) -> Refund:
    _require_role(user, Role.DIRECTOR)
    refund = Refund.objects.select_for_update().get(pk=refund.pk)
    if refund.status != Refund.Status.PENDING:
        raise ValidationError("So'rov allaqachon ko'rib chiqilgan.")
    refund.decided_by = user
    if approve:
        refund.status = Refund.Status.APPROVED
        refund.approved_amount = refund.requested_amount if approved_amount is None else Decimal(approved_amount)
    else:
        refund.status = Refund.Status.REJECTED
    refund.save()
    return refund


@transaction.atomic
def pay_refund(*, refund: Refund, account: CashAccount, user) -> Refund:
    _require_role(user, Role.CENTRAL_CASHIER)
    if account.kind not in (CashAccount.Kind.CENTRAL_CASH, CashAccount.Kind.CENTRAL_BANK):
        raise ValidationError("Pul faqat markaziy kassa yoki bankdan qaytariladi.")
    refund = Refund.objects.select_for_update().get(pk=refund.pk)
    if refund.status != Refund.Status.APPROVED:
        raise ValidationError("Qaytarish direktor tomonidan tasdiqlanmagan.")
    if _locked_balance(account) < refund.approved_amount:
        raise ValidationError("Hisobda yetarli pul yo'q.")
    refund.status = Refund.Status.PAID
    refund.account = account
    refund.paid_by = user
    refund.save()
    _post(account, -refund.approved_amount, refund, user, "O'quvchiga pul qaytarildi")
    enrollment = refund.enrollment
    enrollment.status = Enrollment.Status.CANCELLED
    enrollment.save(update_fields=["status"])
    return refund
