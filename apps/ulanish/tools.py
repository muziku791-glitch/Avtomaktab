"""Claude ishlata oladigan amallar.

Qoidalar:
- Amal ulangan xodimning huquqida bajariladi (user.can). Pul amallari faqat apps.finance.services orqali.
- Tasdiqlash (xarajat, o'quvchi, kelgan pul), pul qaytarish, o'chirish, login va parollar bu yerda ataylab yo'q.
- Pasport va JSHSHIR yozish mumkin, lekin o'qib berilmaydi: faqat "bor/yo'q".
"""

from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Q
from django.utils import timezone

from apps.accounts.models import Branch, DemoDataset, User
from apps.finance import services
from apps.finance.models import (
    CashAccount, Expense, ExpenseCategory, LedgerEntry, Payment, PaymentMethod, Supplier, SupplierBill,
)
from apps.finance.reports import group_debts, period_summary
from apps.staff.models import Employee
from apps.students.models import Category, Enrollment, ExternalSchool, Group, Student, valid_pinfl

TOOLS = {}
S, N, B = {"type": "string"}, {"type": "number"}, {"type": "boolean"}


def d(schema, text):
    return {**schema, "description": text}


def tool(name, title, text, props=None, required=(), caps=(), write=False):
    def deco(fn):
        TOOLS[name] = {"fn": fn, "caps": caps, "write": write, "spec": {
            "name": name, "title": title, "description": text,
            "inputSchema": {"type": "object", "properties": props or {}, "required": list(required), "additionalProperties": False},
            "annotations": {"title": title, "readOnlyHint": not write, "destructiveHint": False, "openWorldHint": False}}}
        return fn
    return deco


# --- qiymatlarni o'qish -------------------------------------------------------

def money(v, name="summa"):
    try:
        x = Decimal(str(v).replace(" ", "").replace("\u00a0", ""))
    except InvalidOperation:
        raise ValidationError(f"{name}: son bo'lishi kerak.")
    if not x.is_finite() or x < 0 or x >= 10 ** 12 or x != x.quantize(Decimal("0.01")):
        raise ValidationError(f"{name}: noto'g'ri summa.")
    return x


def day(v, name="sana", default=None):
    if v in (None, ""):
        return default
    try:
        return date.fromisoformat(str(v))
    except ValueError:
        raise ValidationError(f"{name}: YYYY-MM-DD ko'rinishida yozing.")


def find(model, value, name, field="name", **extra):
    row = model.objects.filter(**{f"{field}__iexact": str(value).strip()}, **extra).first()
    if row is None:
        have = ", ".join(str(getattr(x, field)) for x in model.objects.filter(**extra)[:30])
        raise ValidationError(f"{name} topilmadi: {value}. Borlari: {have or 'hali yo`q'}")
    return row


def branch_of(user, value):
    b = find(Branch, value, "Filial")
    if not user.sees_all_branches and b.pk != user.branch_id:
        raise PermissionDenied("Bu boshqa filialga tegishli.")
    return b


def group_of(user, a):
    return find(Group, a["guruh"], "Guruh", field="number", branch=branch_of(user, a["filial"]))


def account_of(kassa, filial=None, bank=None):
    K = CashAccount.Kind
    kinds = {"savdo": K.BRANCH_INCOME, "xarajat": K.BRANCH_EXPENSE, "markaziy": K.CENTRAL_CASH, "bank": K.CENTRAL_BANK}
    if kassa not in kinds:
        raise ValidationError("kassa: savdo, xarajat, markaziy yoki bank bo'lishi kerak.")
    if kassa == "bank":
        rows = list(services.bank_accounts())
        if bank:
            rows = [r for r in rows if bank.lower() in (r.name.lower(), r.account_number.lower())]
        if len(rows) != 1:
            raise ValidationError("bank: hisob nomi yoki raqamini aniq yozing (bank hisobi bo'lmasa, avval qo'shing).")
        return rows[0]
    if kassa == "markaziy":
        return services.get_account(services.central_branch(), kinds[kassa])
    if not filial:
        raise ValidationError("filial kerak.")
    b = find(Branch, filial, "Filial", is_central=False)
    return services.get_account(b, kinds[kassa])


def save(obj):
    obj.full_clean()
    obj.save()
    return obj


def apply(obj, a, mapping):
    """Berilgan maydonlarnigina yozadi: yozilmagani o'zgarmaydi."""
    for key, (field, conv) in mapping.items():
        if a.get(key) is not None:
            setattr(obj, field, conv(a[key]))
    return obj


def text(v):
    return str(v).strip()


def period(a):
    today = timezone.localdate()
    start, end = day(a.get("dan"), "dan", today.replace(day=1)), day(a.get("gacha"), "gacha", today)
    if start > end or (end - start).days > 800:
        raise ValidationError("Sana oralig'i noto'g'ri.")
    return start, end


PERIOD = {"dan": d(S, "YYYY-MM-DD, standart: oy boshi"), "gacha": d(S, "YYYY-MM-DD, standart: bugun")}


# --- o'qish -------------------------------------------------------------------

@tool("umumiy_holat", "Umumiy holat", "Filiallar, kassa va bank qoldiqlari, shu oy natijasi, test rejimi. Ishni shundan boshlang.", caps=("reports",))
def overview(user, a):
    today = timezone.localdate()
    debts = group_debts()
    month = period_summary(today.replace(day=1), today, debts=debts)
    return {
        "sana": today, "test_rejimi": DemoDataset.objects.exists(), "ulangan_xodim": f"{user} ({user.role_name})",
        "bugun": period_summary(today, today, debts=debts)["total"], "shu_oy": month["total"],
        "filiallar": [{"nomi": r["branch"].name, "tushum": r["income"], "xarajat": r["expense"], "foyda": r["profit"], "qarz": r["debt"]} for r in month["rows"]],
        "qoldiqlar": [{"kassa": x.get_kind_display(), "filial": x.branch.name, "hisob": x.name, "qoldiq": x.balance}
                      for x in CashAccount.objects.select_related("branch")],
        "tasdiq_kutayotgan_xarajatlar": Expense.objects.filter(status=Expense.Status.PENDING).count(),
    }


@tool("hisobot", "Davr hisoboti", "Tushum, xarajat, foyda va yangi o'quvchilar filiallar bo'yicha.", PERIOD, caps=("reports",))
def report(user, a):
    start, end = period(a)
    s = period_summary(start, end)
    return {"dan": start, "gacha": end, "jami": s["total"],
            "filiallar": [{"nomi": r["branch"].name, **{k: v for k, v in r.items() if k != "branch"}} for r in s["rows"]]}


@tool("guruhlar", "Guruhlar", "Guruhlar: narx, ustoz, o'quvchi soni, to'langan va qarz.", {"filial": S}, caps=("reports", "settings"))
def groups(user, a):
    b = branch_of(user, a["filial"]) if a.get("filial") else None
    debts = {r["group_id"]: r for r in group_debts(b)}
    rows = Group.objects.select_related("branch", "category", "teacher")
    return [{"guruh": g.number, "filial": g.branch.name, "toifa": g.category.code, "narx": g.price, "boshlanish": g.start_date, "tugash": g.end_date,
             "ustoz": g.teacher.full_name if g.teacher else "", "holat": g.get_status_display(), "oquvchi": debts[g.pk]["students"],
             "tolangan": debts[g.pk]["paid"], "qarz": debts[g.pk]["debt"]} for g in (rows.filter(branch=b) if b else rows)]


@tool("oquvchilar", "O'quvchilar", "O'quvchilarni qidirish: shartnoma, to'langan, qarz. Pasport va JSHSHIR berilmaydi, faqat bor-yo'qligi.",
      {"qidiruv": d(S, "ism, telefon yoki guruh raqami"), "filial": S, "guruh": S, "faqat_qarzdor": B, "sahifa": d({"type": "integer"}, "1 dan boshlab, har sahifada 50 ta")},
      caps=("reports", "payments"))
def students(user, a):
    from apps.web.views import search_enrollments
    qs = Enrollment.objects.filter(status=Enrollment.Status.ACTIVE).select_related("student", "group__branch", "group__category")
    if not user.sees_all_branches:
        qs = qs.filter(group__branch=user.branch)
    if a.get("filial"):
        qs = qs.filter(group__branch=branch_of(user, a["filial"]))
    if a.get("guruh"):
        qs = qs.filter(group__number=text(a["guruh"]))
    qs = search_enrollments(qs, a.get("qidiruv") or "").order_by("student__last_name", "student__first_name", "id")
    page = max(int(a.get("sahifa") or 1), 1)
    rows = [e for e in qs if e.debt > 0] if a.get("faqat_qarzdor") else qs
    total = len(rows) if isinstance(rows, list) else rows.count()
    return {"jami": total, "sahifa": page, "qatorlar": [{
        "id": e.pk, "oquvchi": f"{e.student} {e.student.middle_name}".strip(), "telefon": e.student.phone, "guruh": e.group.number,
        "filial": e.group.branch.name, "shartnoma": e.total_due, "tolangan": e.paid, "qarz": e.debt, "tekshiruv": e.get_review_status_display(),
        "jshshir_bor": valid_pinfl(e.student.pinfl), "pasport_bor": bool(e.student.passport), "eski": e.is_opening,
    } for e in rows[(page - 1) * 50:page * 50]]}


@tool("kassa_harakati", "Kassa harakati", "Pul jurnali: kirim (+) va chiqim (−). Eng yangi 200 ta yozuv.",
      {**PERIOD, "kassa": d({**S, "enum": ["savdo", "xarajat", "markaziy", "bank"]}, "bo'sh bo'lsa hammasi"), "filial": S, "bank": S}, caps=("reports",))
def ledger(user, a):
    start, end = period(a)
    qs = LedgerEntry.objects.filter(created_at__date__gte=start, created_at__date__lte=end).select_related("account__branch", "created_by")
    if a.get("kassa"):
        qs = qs.filter(account=account_of(a["kassa"], a.get("filial"), a.get("bank")))
    elif a.get("filial"):
        qs = qs.filter(account__branch=branch_of(user, a["filial"]))
    return {"jami_yozuv": qs.count(), "qatorlar": [{"vaqt": timezone.localtime(x.created_at).strftime("%Y-%m-%d %H:%M"), "kassa": str(x.account), "filial": x.account.branch.name,
            "summa": x.amount, "izoh": x.comment, "kim": str(x.created_by)} for x in qs.order_by("-id")[:200]]}


@tool("xarajatlar", "Xarajatlar", "Yozilgan xarajatlar va ularning holati. Eng yangi 200 tasi.", PERIOD, caps=("reports",))
def expenses(user, a):
    start, end = period(a)
    qs = Expense.objects.filter(date__gte=start, date__lte=end).select_related("account__branch", "for_branch", "category", "supplier").order_by("-id")
    return [{"id": x.pk, "sana": x.date, "qayerdan": x.source_label, "turi": str(x.category or ""), "kimga": str(x.supplier or ""), "summa": x.amount,
             "izoh": x.comment, "holat": x.get_status_display()} for x in qs[:200]]


@tool("royxatlar", "Ma'lumotnomalar", "Filiallar, toifalar, ustozlar, bank hisoblari, xarajat turlari, xizmatchilar va tashqi maktablar qarzi, loginlar (parolsiz).", caps=("settings", "accounting"))
def lists(user, a):
    return {
        "filiallar": [{"nomi": b.name, "manzil": b.address, "telefon": b.phone, "markaziy": b.is_central, "faol": b.is_active} for b in Branch.objects.all()],
        "toifalar": [{"kod": c.code, "narx": c.default_price, "oy": c.duration_months} for c in Category.objects.all()],
        "ustozlar": [{"fish": e.full_name, "lavozim": e.position, "filial": e.branch.name, "ishga_kirgan": e.hired_on, "maosh_turi": e.get_pay_type_display(),
                      "stavka": e.rate, "ketgan": e.fired_on} for e in Employee.objects.select_related("branch")],
        "bank_hisoblari": [{"nomi": x.name, "bank": x.bank_name, "raqam": x.account_number, "qoldiq": x.balance} for x in services.bank_accounts()],
        "xarajat_turlari": [c.name for c in ExpenseCategory.objects.all()],
        "xizmatchilar": [{"nomi": s.name, "turi": s.get_kind_display(), "qarzimiz": s.debt} for s in Supplier.objects.all()],
        "tashqi_maktablar": [{"nomi": s.name, "bizga_qarzi": s.debt} for s in ExternalSchool.objects.all()],
        "loginlar": [{"login": u.username, "ism": u.get_full_name(), "rol": u.role_name, "filial": str(u.branch or ""), "faol": u.is_active}
                     for u in User.objects.select_related("role", "branch")],
    }


# --- yozish: tuzilma -----------------------------------------------------------

@tool("filial_saqlash", "Filialni saqlash", "Filial qo'shadi; shu nomli filial bo'lsa, yozilgan maydonlarini yangilaydi.",
      {"nomi": S, "yangi_nomi": S, "manzil": S, "telefon": S, "faol": B}, ["nomi"], ("settings",), True)
def save_branch(user, a):
    b = Branch.objects.filter(name__iexact=text(a["nomi"])).first() or Branch(name=text(a["nomi"]))
    new = b.pk is None
    save(apply(b, a, {"yangi_nomi": ("name", text), "manzil": ("address", text), "telefon": ("phone", text), "faol": ("is_active", bool)}))
    return {"yangi": new, "filial": b.name}


@tool("toifa_saqlash", "Toifani saqlash", "Toifa (A, B, BC...) qo'shadi yoki yangilaydi.", {"kod": S, "narx": N, "oy": d({"type": "integer"}, "o'qish muddati")},
      ["kod"], ("settings",), True)
def save_category(user, a):
    c = Category.objects.filter(code__iexact=text(a["kod"])).first() or Category(code=text(a["kod"]).upper())
    new = c.pk is None
    save(apply(c, a, {"narx": ("default_price", money), "oy": ("duration_months", int)}))
    return {"yangi": new, "toifa": c.code, "narx": c.default_price}


@tool("guruh_saqlash", "Guruhni saqlash", "Guruh qo'shadi yoki yangilaydi (filial va raqam bo'yicha). Yangi guruhga toifa va boshlanish shart; narx yozilmasa toifa narxi olinadi.",
      {"filial": S, "raqam": S, "toifa": S, "boshlanish": d(S, "YYYY-MM-DD"), "tugash": d(S, "YYYY-MM-DD"), "narx": N, "ustoz": d(S, "F.I.Sh."),
       "holat": {**S, "enum": ["open", "studying", "finished"]}}, ["filial", "raqam"], ("settings",), True)
def save_group(user, a):
    b = branch_of(user, a["filial"])
    g = Group.objects.filter(branch=b, number__iexact=text(a["raqam"])).first() or Group(branch=b, number=text(a["raqam"]))
    new = g.pk is None
    if new and not (a.get("toifa") and a.get("boshlanish")):
        raise ValidationError("Yangi guruh uchun toifa va boshlanish sanasi kerak.")
    apply(g, a, {"toifa": ("category", lambda v: find(Category, v, "Toifa", field="code")), "boshlanish": ("start_date", day), "tugash": ("end_date", day),
                 "narx": ("price", money), "ustoz": ("teacher", lambda v: find(Employee, v, "Ustoz", field="full_name")), "holat": ("status", text)})
    if new and a.get("narx") is None:
        g.price = g.category.default_price
    save(g)
    return {"yangi": new, "guruh": g.number, "filial": b.name, "toifa": g.category.code, "narx": g.price}


@tool("ustoz_saqlash", "Ustozni saqlash", "Ustoz yoki xodim qo'shadi yoki yangilaydi (F.I.Sh. va filial bo'yicha). Bu login ochmaydi, tabel va maosh uchun.",
      {"fish": S, "filial": S, "lavozim": S, "ishga_kirgan": d(S, "YYYY-MM-DD"), "maosh_turi": {**S, "enum": ["monthly", "daily", "hourly"]}, "stavka": N},
      ["fish", "filial"], ("staff",), True)
def save_employee(user, a):
    b = branch_of(user, a["filial"])
    e = Employee.objects.filter(full_name__iexact=text(a["fish"]), branch=b).first() or Employee(full_name=text(a["fish"]), branch=b)
    new = e.pk is None
    if new and (a.get("stavka") is None or not a.get("ishga_kirgan")):
        raise ValidationError("Yangi ustoz uchun stavka va ishga kirgan sana kerak.")
    save(apply(e, a, {"lavozim": ("position", text), "ishga_kirgan": ("hired_on", day), "maosh_turi": ("pay_type", text), "stavka": ("rate", money)}))
    return {"yangi": new, "ustoz": e.full_name, "filial": b.name, "stavka": e.rate}


@tool("bank_hisobi_saqlash", "Bank hisobini saqlash", "Markaziy bank hisobini qo'shadi yoki yangilaydi (nomi bo'yicha).", {"nomi": S, "bank": S, "raqam": S},
      ["nomi"], ("accounting", "settings"), True)
def save_bank(user, a):
    x = services.bank_accounts().filter(name__iexact=text(a["nomi"])).first()
    new = x is None
    x = x or CashAccount(branch=services.central_branch(), kind=CashAccount.Kind.CENTRAL_BANK, name=text(a["nomi"]))
    save(apply(x, a, {"bank": ("bank_name", text), "raqam": ("account_number", text)}))
    return {"yangi": new, "hisob": str(x)}


@tool("xarajat_turi_qoshish", "Xarajat turi", "Xarajat turini qo'shadi.", {"nomi": S}, ["nomi"], ("settings",), True)
def save_expense_type(user, a):
    c = ExpenseCategory.objects.filter(name__iexact=text(a["nomi"])).first()
    return {"yangi": c is None, "nomi": (c or save(ExpenseCategory(name=text(a["nomi"])))).name}


@tool("xizmatchi_saqlash", "Tashqi xizmatchi", "Biz qarzdor bo'ladigan tashkilotni qo'shadi yoki yangilaydi.",
      {"nomi": S, "turi": {**S, "enum": Supplier.Kind.values}, "izoh": S, "telefon": S}, ["nomi"], ("accounting", "settings"), True)
def save_supplier(user, a):
    s = Supplier.objects.filter(name__iexact=text(a["nomi"])).first() or Supplier(name=text(a["nomi"]))
    new = s.pk is None
    save(apply(s, a, {"turi": ("kind", text), "izoh": ("service", text), "telefon": ("phone", text)}))
    return {"yangi": new, "nomi": s.name, "turi": s.get_kind_display()}


@tool("test_malumot_yuklash", "Test ma'lumotlari", "Bo'sh dasturga ozgina test ma'lumoti yuklaydi (2 filial, 32 o'quvchi, 6 oylik pul harakati). Faqat bo'sh bazada ishlaydi. "
      "O'chirish: Sozlamalar → Test ma'lumotlari. Foydalanuvchi so'ragandagina ishlating.", caps=("settings",), write=True)
def load_demo(user, a):
    from apps.accounts import demo
    try:
        info = demo.load(small=True)
    except demo.DemoError as e:
        raise ValidationError(str(e))
    return {k: v for k, v in info.items() if k != "loginlar"}


# --- yozish: o'quvchi va pul ----------------------------------------------------

PERSON = {"familiya": S, "ism": S, "otasi": S, "telefon": S, "jshshir": d(S, "14 raqam"), "pasport": S, "tugilgan": d(S, "YYYY-MM-DD"),
          "shartnoma_raqami": S, "narx": d(N, "yozilmasa guruh narxi"), "chegirma": N}


def person(r):
    pinfl = text(r.get("jshshir") or "")
    if pinfl and not valid_pinfl(pinfl):
        raise ValidationError("JSHSHIR 14 ta raqam bo'lishi kerak.")
    data = {"last_name": text(r.get("familiya") or ""), "first_name": text(r.get("ism") or ""), "middle_name": text(r.get("otasi") or ""), "phone": text(r.get("telefon") or ""),
            "pinfl": pinfl, "passport": text(r.get("pasport") or ""), "birth_date": day(r.get("tugilgan"), "tugilgan")}
    Student(**data).full_clean()
    return data


@tool("eski_oquvchilar_qoshish", "Eski o'quvchilarni kiritish",
      "Dasturgacha o'qiyotgan o'quvchilar, bir martada 100 tagacha. Oldingi to'lovi kassaga tushmaydi. Bitta qatorda xato bo'lsa, hech biri yozilmaydi.",
      {"filial": S, "guruh": S, "oquvchilar": {"type": "array", "maxItems": 100, "minItems": 1, "items": {
          "type": "object", "required": ["familiya", "ism"], "additionalProperties": False,
          "properties": {**PERSON, "tolagan": d(N, "shu kungacha to'lagani"), "sana": d(S, "shartnoma sanasi, yozilmasa guruh boshlangan kun")}}}},
      ["filial", "guruh", "oquvchilar"], ("accounting", "import_data"), True)
def add_old(user, a):
    g, errors, done = group_of(user, a), [], []
    if len(a["oquvchilar"]) > 100:
        raise ValidationError("Bir martada 100 tagacha.")
    for i, r in enumerate(a["oquvchilar"], 1):
        try:
            done.append(services.add_old_student(
                group=g, student_data=person(r), price=money(r["narx"], "narx") if r.get("narx") is not None else g.price, discount=money(r.get("chegirma") or 0),
                paid=money(r.get("tolagan") or 0), date=day(r.get("sana"), default=g.start_date), contract_number=text(r.get("shartnoma_raqami") or ""), user=user))
        except ValidationError as e:
            errors.append(f"{i}-qator ({r.get('familiya', '')} {r.get('ism', '')}): {'; '.join(e.messages)}")
    if errors:
        raise ValidationError(["Hech narsa yozilmadi."] + errors[:20])
    return {"kiritildi": len(done), "guruh": g.number, "jami_qarz": sum((e.debt for e in done), Decimal(0))}


@tool("yangi_oquvchi", "Yangi o'quvchi", "Yangi o'quvchini guruhga qabul qiladi (to'lovsiz). Hujjatlarini bosh buxgalter dasturda tekshiradi.",
      {"filial": S, "guruh": S, **PERSON}, ["filial", "guruh", "familiya", "ism"], ("payments",), True)
def add_new(user, a):
    g, data = group_of(user, a), person(a)
    if g.status == Group.Status.FINISHED:
        raise ValidationError("Bu guruh tugagan.")
    if Enrollment.objects.filter(group=g, status=Enrollment.Status.ACTIVE, student__last_name__iexact=data["last_name"], student__first_name__iexact=data["first_name"]).exists():
        raise ValidationError("Bu guruhda shu ismli o'quvchi allaqachon bor.")
    price, discount = money(a["narx"], "narx") if a.get("narx") is not None else g.price, money(a.get("chegirma") or 0)
    if discount > price:
        raise ValidationError("Chegirma shartnoma narxidan katta.")
    e = Enrollment.objects.create(student=Student.objects.create(**data), group=g, price=price, discount=discount, date=timezone.localdate(),
                                  contract_number=text(a.get("shartnoma_raqami") or ""), created_by=user)
    return {"id": e.pk, "oquvchi": str(e.student), "guruh": g.number, "qarz": e.debt}


@tool("boshlangich_qoldiq", "Boshlang'ich qoldiq", "Dastur ishga tushganda kassa yoki bankda turgan pul. Kassa ishlay boshlagach o'zgarmaydi.",
      {"kassa": {**S, "enum": ["savdo", "xarajat", "markaziy", "bank"]}, "filial": d(S, "savdo va xarajat uchun"), "bank": d(S, "bank hisobi nomi"), "summa": N},
      ["kassa", "summa"], ("accounting", "import_data"), True)
def opening(user, a):
    x = account_of(a["kassa"], a.get("filial"), a.get("bank"))
    services.set_opening_balance(account=x, amount=money(a["summa"]), user=user)
    return {"kassa": str(x), "qoldiq": x.balance}


def no_repeat(qs, a, field="created_at"):
    """Ulanish uzilib, so'rov qayta yuborilsa, pul ikki marta yozilmasin."""
    if not a.get("takror") and qs.filter(**{f"{field}__gte": timezone.now() - timedelta(minutes=10)}).exists():
        raise ValidationError("Xuddi shunday yozuv hozirgina kiritilgan. Rostdan ham ikkinchisi bo'lsa, takror=true bilan yuboring.")


REPEAT = {"takror": d(B, "10 daqiqa ichida aynan shunday ikkinchi yozuv bo'lsa, true")}


@tool("tolov_yozish", "To'lov yozish", "O'quvchidan olingan to'lov. oquvchi_id ni 'oquvchilar' amalidan oling. Naqd darhol kassaga tushadi, boshqalari bank tasdig'ini kutadi.",
      {"oquvchi_id": {"type": "integer"}, "summa": N, "turi": {**S, "enum": PaymentMethod.values},
       "joy": d({**S, "enum": ["filial", "markaz"]}, "naqd qayerda olingan; standart: o'quvchining filiali"), "izoh": S, **REPEAT}, ["oquvchi_id", "summa", "turi"], ("payments",), True)
def pay(user, a):
    e = Enrollment.objects.select_for_update().filter(pk=a["oquvchi_id"]).first()
    if e is None or a["turi"] not in PaymentMethod.values:
        raise ValidationError("O'quvchi topilmadi yoki to'lov turi noto'g'ri.")
    no_repeat(Payment.objects.filter(enrollment=e, amount=money(a["summa"]), method=a["turi"]), a)
    p = services.receive_payment(enrollment=e, amount=money(a["summa"]), method=a["turi"], user=user, comment=text(a.get("izoh") or "")[:255],
                                 branch=services.central_branch() if a.get("joy") == "markaz" else e.group.branch)
    return {"chek": p.pk, "oquvchi": str(e.student), "summa": p.amount, "holat": p.get_status_display(), "kassa": str(p.account), "qolgan_qarz": e.debt}


@tool("xarajat_yozish", "Xarajat yozish", "Markaziy kassa yoki bankdan xarajat. Pul bosh buxgalter dasturda tasdiqlagandan keyin yechiladi.",
      {"kassa": {**S, "enum": ["markaziy", "bank"]}, "bank": S, "summa": N, "turi": d(S, "xarajat turi nomi"), "xizmatchi": S, "filial": d(S, "qaysi filial uchun"),
       "sana": d(S, "YYYY-MM-DD"), "izoh": S, **REPEAT}, ["kassa", "summa", "izoh"], ("accounting", "central_cash"), True)
def spend(user, a):
    if a["kassa"] not in ("markaziy", "bank"):
        raise ValidationError("kassa: markaziy yoki bank.")
    x = account_of(a["kassa"], bank=a.get("bank"))
    services.lock_account(x)
    # Expense'da yaratilgan vaqt yo'q: shu kunning kutayotgan yozuvlari bilan solishtiramiz.
    when = day(a.get("sana"), default=timezone.localdate())
    if not a.get("takror") and Expense.objects.filter(account=x, amount=money(a["summa"]), date=when, comment=text(a["izoh"])[:255], status=Expense.Status.PENDING).exists():
        raise ValidationError("Aynan shunday xarajat tasdiq kutib turibdi. Rostdan ham ikkinchisi bo'lsa, takror=true bilan yuboring.")
    e = services.record_expense(account=x, amount=money(a["summa"]), user=user, date=when, comment=text(a["izoh"])[:255],
                                category=find(ExpenseCategory, a["turi"], "Xarajat turi") if a.get("turi") else None,
                                supplier=find(Supplier, a["xizmatchi"], "Xizmatchi") if a.get("xizmatchi") else None,
                                for_branch=find(Branch, a["filial"], "Filial", is_central=False) if a.get("filial") else None)
    return {"id": e.pk, "qayerdan": e.source_label, "summa": e.amount, "holat": e.get_status_display()}


@tool("qarz_yozish", "Bizning qarzimiz", "Xizmatchidan kelgan hisob-faktura: biz to'lashimiz kerak bo'lgan qarz.",
      {"xizmatchi": S, "summa": N, "sana": d(S, "YYYY-MM-DD"), "muddat": d(S, "YYYY-MM-DD"), "filial": S, "izoh": S, **REPEAT}, ["xizmatchi", "summa"], ("accounting",), True)
def bill(user, a):
    s = find(Supplier, a["xizmatchi"], "Xizmatchi")
    amount, when = money(a["summa"]), day(a.get("sana"), default=timezone.localdate())
    if amount == 0:
        raise ValidationError("Summa noldan katta bo'lishi kerak.")
    if not a.get("takror") and SupplierBill.objects.filter(supplier=s, amount=amount, date=when).exists():
        raise ValidationError("Shu kunga aynan shunday qarz yozilgan. Rostdan ham ikkinchisi bo'lsa, takror=true bilan yuboring.")
    save(SupplierBill(supplier=s, amount=amount, date=when, due_date=day(a.get("muddat")), comment=text(a.get("izoh") or ""),
                      branch=find(Branch, a["filial"], "Filial") if a.get("filial") else None))
    return {"xizmatchi": s.name, "jami_qarzimiz": s.debt}


def allowed(user, t) -> bool:
    return any(user.can(c) for c in t["caps"])
