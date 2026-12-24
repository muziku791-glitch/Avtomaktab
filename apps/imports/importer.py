"""Excel'dan boshlang'ich ma'lumotlarni yuklash.

Qoida: fayl to'liq tekshiriladi; bitta qatorda xato bo'lsa ham hech narsa yozilmaydi
(xatolar ro'yxati qator raqami bilan qaytadi, foydalanuvchi tuzatib qayta yuklaydi).
"""

from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone
from openpyxl import load_workbook

from apps.accounts.models import Branch
from apps.finance import services
from apps.finance.models import CashAccount, LedgerEntry, Supplier, SupplierBill
from apps.staff.models import Employee
from apps.students.models import Category, Enrollment, Group, Student, valid_pinfl

from .models import ImportJob
from .templates_xlsx import OPTIONAL_TAIL, TEMPLATES


class RowError(Exception):
    pass


class _Abort(Exception):
    pass


def _text(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).strip()


def _money(v, field, required=True) -> Decimal:
    if v in (None, ""):
        if required:
            raise RowError(f"'{field}' bo'sh")
        return Decimal(0)
    try:
        d = Decimal(str(v).replace(" ", "").replace(" ", "").replace(",", "."))
    except InvalidOperation:
        raise RowError(f"'{field}' son emas: {v}")
    if d < 0:
        raise RowError(f"'{field}' manfiy bo'lishi mumkin emas")
    return d


def _date(v, field, required=True):
    if v in (None, ""):
        if required:
            raise RowError(f"'{field}' bo'sh")
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    s = _text(v)
    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    raise RowError(f"'{field}' sana noto'g'ri: {v} (YYYY-MM-DD yoki DD.MM.YYYY)")


def _required(v, field) -> str:
    s = _text(v)
    if not s:
        raise RowError(f"'{field}' bo'sh")
    return s


def _branch(name) -> Branch:
    name = _required(name, "Filial")
    b = Branch.objects.filter(name__iexact=name).first()
    if not b:
        raise RowError(f"Filial topilmadi: {name}")
    return b


KIND_ALIASES = {}
for value, label in CashAccount.Kind.choices:
    KIND_ALIASES[value] = value
    KIND_ALIASES[label.lower()] = value


# --- har bir tur uchun qator ishlovchilari ------------------------------------

def _row_groups(r, user):
    branch = _branch(r[0])
    number = _required(r[1], "Guruh raqami")
    code = _required(r[2], "Toifa").upper()
    start = _date(r[3], "Boshlanish sanasi")
    price = _money(r[4], "Narx")
    category, _ = Category.objects.get_or_create(code=code, defaults={"default_price": price})
    teacher = None
    if _text(r[5]):
        teacher = Employee.objects.filter(full_name__iexact=_text(r[5])).first()
        if not teacher:
            raise RowError(f"Ustoz topilmadi: {r[5]} (avval Ustozlar bo'limida qo'shing)")
    if Group.objects.filter(branch=branch, number=number).exists():
        raise RowError(f"{branch} filialida {number}-guruh allaqachon bor")
    Group.objects.create(branch=branch, number=number, category=category, start_date=start, price=price, teacher=teacher)


def _row_students(r, user):
    last, first = _required(r[0], "Familiya"), _required(r[1], "Ism")
    branch = _branch(r[5])
    number = _required(r[6], "Guruh raqami")
    group = Group.objects.filter(branch=branch, number=number).first()
    if not group:
        raise RowError(f"{branch} filialida {number}-guruh topilmadi (avval guruhlarni yuklang)")
    price = _money(r[8], "Shartnoma narxi", required=False) or group.price
    discount = _money(r[9], "Chegirma", required=False)
    paid = _money(r[10], "Shu kungacha to'langan", required=False)
    if paid > price - discount:
        raise RowError("To'langan summa shartnoma summasidan katta")
    pinfl = _text(r[3])
    if pinfl and not valid_pinfl(pinfl):
        raise RowError(f"JSHSHIR 14 ta raqam bo'lishi kerak: {pinfl}")
    passport, birth_date = _text(r[12]), _date(r[13], "Tug'ilgan sana", required=False)
    student = Student.objects.filter(pinfl=pinfl).first() if pinfl else None
    if not student:
        student = Student.objects.create(last_name=last, first_name=first, middle_name=_text(r[2]), pinfl=pinfl, phone=_text(r[4]),
                                         passport=passport, birth_date=birth_date)
    elif (passport and not student.passport) or (birth_date and not student.birth_date):
        student.passport = student.passport or passport
        student.birth_date = student.birth_date or birth_date
        student.save(update_fields=["passport", "birth_date"])
    # Eski to'lovlar pul jurnaliga yozilmaydi (u pullar avval kassaga tushib bo'lgan),
    # faqat shartnomadagi "oldingi to'lov" sifatida qarzni kamaytiradi.
    Enrollment.objects.create(
        student=student, group=group, contract_number=_text(r[7]), price=price, discount=discount,
        carried_over=paid, is_opening=True, date=_date(r[11], "Shartnoma sanasi", required=False) or group.start_date, created_by=user,
        # Eski o'quvchilar allaqachon qabul qilingan: buxgalter tekshiruviga tushmaydi.
        review_status=Enrollment.Review.APPROVED, review_comment="Excel'dan yuklangan", reviewed_by=user, reviewed_at=timezone.now(),
    )


def _bank_account(branch, wanted) -> CashAccount:
    """Bank hisobi nomi yoki raqami bo'yicha. Hisob bitta bo'lsa, ko'rsatish shart emas."""
    banks = list(CashAccount.objects.filter(branch=branch, kind=CashAccount.Kind.CENTRAL_BANK).order_by("id"))
    if wanted:
        key = wanted.replace(" ", "").lower()
        found = [b for b in banks if key in (b.name.replace(" ", "").lower(), b.account_number.replace(" ", "").lower())]
        if len(found) == 1:
            return found[0]
        raise RowError(f"Bank hisobi {'bir nechta' if found else 'topilmadi'}: {wanted} (Sozlamalar → Bank hisoblari)")
    if len(banks) > 1:
        raise RowError("Bank hisobi bir nechta: oxirgi ustunda hisob nomi yoki raqamini yozing")
    return banks[0] if banks else CashAccount.objects.create(branch=branch, kind=CashAccount.Kind.CENTRAL_BANK)


def _row_cash_balances(r, user, job):
    branch = _branch(r[0])
    raw = _required(r[1], "Kassa turi").lower()
    kind = KIND_ALIASES.get(raw)
    if not kind:
        raise RowError(f"Kassa turi noto'g'ri: {r[1]}")
    amount = _money(r[2], "Qoldiq")
    if kind == CashAccount.Kind.CENTRAL_BANK:
        account = _bank_account(branch, _text(r[3]))
    else:
        account, _ = CashAccount.objects.get_or_create(branch=branch, kind=kind)
    services.lock_account(account)
    if account.entries.exists():
        raise RowError(f"{account}: bu kassada allaqachon harakat bor, boshlang'ich qoldiq faqat bo'sh kassaga yoziladi")
    if amount:
        LedgerEntry.objects.create(account=account, amount=amount, doc_type="importjob", doc_id=job.pk,
                                   comment="Boshlang'ich qoldiq (Excel)", created_by=user)


def _row_supplier_debts(r, user):
    name = _required(r[0], "Xizmatchi nomi")
    supplier = Supplier.objects.filter(name__iexact=name).first() or Supplier.objects.create(
        name=name, service=_text(r[1]) or "Boshqa", phone=_text(r[2]), tin=_text(r[3]))
    amount = _money(r[4], "Qarz summasi")
    if amount:
        SupplierBill.objects.create(supplier=supplier, amount=amount, date=_date(r[5], "Sana", required=False) or date.today(),
                                    comment="Boshlang'ich qarz (Excel)")


HANDLERS = {
    ImportJob.Kind.GROUPS: _row_groups,
    ImportJob.Kind.STUDENTS: _row_students,
    ImportJob.Kind.CASH_BALANCES: _row_cash_balances,
    ImportJob.Kind.SUPPLIER_DEBTS: _row_supplier_debts,
}


def run_import(job: ImportJob) -> ImportJob:
    handler = HANDLERS[job.kind]
    expected = len(TEMPLATES[job.kind])
    errors, count = [], 0
    try:
        wb = load_workbook(job.file, read_only=True, data_only=True)
    except Exception:
        job.status, job.errors = ImportJob.Status.FAILED, ["Fayl o'qilmadi. Shablondagi .xlsx formatida yuklang."]
        job.save()
        return job
    rows = list(wb.active.iter_rows(values_only=True))
    header = [_text(c) for c in rows[0][:expected]] if rows else []
    while header and not header[-1]:
        header.pop()
    old = TEMPLATES[job.kind][:expected - OPTIONAL_TAIL.get(job.kind, 0)]
    if header not in (TEMPLATES[job.kind], old):
        job.status, job.errors = ImportJob.Status.FAILED, ["Sarlavha qatori shablonga mos emas. Shablonni qayta yuklab oling."]
        job.save()
        return job
    try:
        with transaction.atomic():
            for i, row in enumerate(rows[1:], start=2):
                row = list(row) + [None] * (expected - len(row))
                if all(c in (None, "") for c in row[:expected]):
                    continue
                try:
                    with transaction.atomic():
                        if job.kind == ImportJob.Kind.CASH_BALANCES:
                            handler(row, job.created_by, job)
                        else:
                            handler(row, job.created_by)
                    count += 1
                except RowError as exc:
                    errors.append(f"{i}-qator: {exc}")
            if errors:
                raise _Abort
    except _Abort:
        count = 0
    job.errors = errors
    job.rows_imported = count
    job.status = ImportJob.Status.FAILED if errors else ImportJob.Status.DONE
    job.save()
    return job
