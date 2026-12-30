"""Sozlamalar oynasi (B dizayn): foydalanuvchilar, rollar, filiallar, guruhlar, ustozlar, kalendar, xizmatchilar.

Har bir bo'lim bitta umumiy ro'yxat + forma shabloni orqali ishlaydi (SECTIONS).
"""

from django import forms
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import ProtectedError
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.accounts.models import CAPABILITIES, Branch, Role, User
from apps.finance.models import CashAccount, ExpenseCategory, Supplier, SupplierBill
from apps.staff.models import CalendarException, Employee, WeeklySchedule
from apps.students.models import Category, ExternalSchool, Group

DATE = forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")


# --- formalar ---------------------------------------------------------------

class UserForm(forms.ModelForm):
    password = forms.CharField(label="Parol", required=False, widget=forms.PasswordInput(render_value=False),
                               help_text="Yangi foydalanuvchi uchun majburiy. Tahrirlashda bo'sh qoldirsangiz o'zgarmaydi.")

    class Meta:
        model = User
        fields = ["username", "last_name", "first_name", "phone", "role", "branch", "telegram_id", "is_active"]
        labels = {"username": "Login", "last_name": "Familiya", "first_name": "Ism", "is_active": "Faol (tizimga kira oladi)"}
        help_texts = {"username": "", "telegram_id": "Xodim botga telefon raqamini yuborganda o'zi to'ldiriladi.",
                      "branch": "Markaziy ofis xodimlari uchun Markaziy ofisni tanlang."}

    def __init__(self, *args, editor=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.editor = editor
        self.fields["role"].required = True
        self.fields["branch"].required = True

    def clean_password(self):
        pw = self.cleaned_data.get("password")
        if not self.instance.pk and not pw:
            raise forms.ValidationError("Parol kiriting.")
        if pw and len(pw) < 8:
            raise forms.ValidationError("Parol kamida 8 belgi bo'lsin.")
        return pw

    def clean(self):
        data = super().clean()
        # O'zini o'zi bloklab qo'ymasligi uchun.
        if self.instance.pk and self.editor and self.instance.pk == self.editor.pk:
            if not data.get("is_active"):
                self.add_error("is_active", "O'z hisobingizni o'chira olmaysiz.")
            role = data.get("role")
            if role and not role.can_settings and not self.instance.is_superuser:
                self.add_error("role", "Bu rolda Sozlamalar huquqi yo'q: o'zingizni Sozlamalardan chiqarib qo'yasiz.")
        return data

    def save(self, commit=True):
        user = super().save(commit=False)
        if self.cleaned_data.get("password"):
            user.set_password(self.cleaned_data["password"])
        if commit:
            user.save()
        return user


class RoleForm(forms.ModelForm):
    class Meta:
        model = Role
        fields = ["name"] + [f"can_{c}" for c, _ in CAPABILITIES]


def _model_form(model_cls, field_list, labels=None, widgets=None):
    meta = type("Meta", (), {"model": model_cls, "fields": field_list, "labels": labels or {}, "widgets": widgets or {}})
    return type(f"{model_cls.__name__}AutoForm", (forms.ModelForm,), {"Meta": meta})


# --- bo'limlar ----------------------------------------------------------------

def _yes(v):
    return "Ha" if v else "Yo'q"


SECTIONS = {
    "foydalanuvchilar": {
        "title": "Foydalanuvchilar", "hint": "Xodimlar, ularning roli, filiali va paroli.",
        "model": User, "form": UserForm, "cap": "settings",
        "queryset": lambda: User.objects.select_related("role", "branch").order_by("-is_active", "last_name"),
        "columns": [("Login", lambda u: u.username), ("F.I.Sh.", lambda u: u.get_full_name()),
                    ("Rol", lambda u: u.role_name), ("Filial", lambda u: u.branch or "—"),
                    ("Telefon", lambda u: u.phone), ("Telegram", lambda u: "ulangan" if u.telegram_id else "—"),
                    ("Faol", lambda u: _yes(u.is_active))],
        "deletable": False,
    },
    "rollar": {
        "title": "Rollar", "hint": "Har bir rol qaysi ishlarni qila olishini belgilang. Yangi rol qo'shish mumkin.",
        "model": Role, "form": RoleForm, "cap": "settings",
        "queryset": lambda: Role.objects.all(),
        "columns": [("Nomi", lambda r: r.name), ("Huquqlar", lambda r: ", ".join(r.capability_labels) or "—"),
                    ("Xodimlar", lambda r: r.users.count())],
        "deletable": True,
    },
    "filiallar": {
        "title": "Filiallar", "hint": "Markaziy ofis bitta bo'ladi.",
        "model": Branch, "cap": "settings",
        "form": _model_form(Branch, ["name", "address", "phone", "is_central", "is_active"]),
        "queryset": lambda: Branch.objects.all(),
        "columns": [("Nomi", lambda b: b.name), ("Manzil", lambda b: b.address), ("Telefon", lambda b: b.phone),
                    ("Markaziy", lambda b: _yes(b.is_central)), ("Faol", lambda b: _yes(b.is_active))],
        "deletable": True,
    },
    "toifalar": {
        "title": "Toifalar (A, B, BC ...)", "hint": "Standart narx yangi guruh ochganda taklif qilinadi.",
        "model": Category, "cap": "settings",
        "form": _model_form(Category, ["code", "default_price", "duration_months"]),
        "queryset": lambda: Category.objects.all(),
        "columns": [("Kod", lambda c: c.code), ("Standart narx", lambda c: c.default_price), ("Muddat (oy)", lambda c: c.duration_months)],
        "money_cols": {1},
        "deletable": True,
    },
    "guruhlar": {
        "title": "Guruhlar", "hint": "Guruh raqami filial ichida takrorlanmaydi.",
        "model": Group, "cap": "settings",
        "form": _model_form(Group, ["number", "branch", "category", "start_date", "end_date", "price", "teacher", "status"],
                            widgets={"start_date": DATE, "end_date": DATE}),
        "queryset": lambda: Group.objects.select_related("branch", "category", "teacher"),
        "columns": [("Raqam", lambda g: g.number), ("Filial", lambda g: g.branch), ("Toifa", lambda g: g.category),
                    ("Boshlanish", lambda g: g.start_date.strftime("%d.%m.%Y")), ("Narx", lambda g: g.price),
                    ("Ustoz", lambda g: g.teacher or "—"), ("Holat", lambda g: g.get_status_display())],
        "money_cols": {4},
        "deletable": True,
    },
    "ustozlar": {
        "title": "Ustozlar va xodimlar (maosh)", "hint": "Ishga qabul qilingan kundan boshlab tabel har kuni avtomatik yoziladi.",
        "model": Employee, "cap": "staff",
        "form": _model_form(Employee, ["full_name", "position", "branch", "hired_on", "fired_on", "pay_type", "rate", "user"],
                            labels={"user": "Tizimdagi foydalanuvchi (ixtiyoriy)"}, widgets={"hired_on": DATE, "fired_on": DATE}),
        "queryset": lambda: Employee.objects.select_related("branch"),
        "columns": [("F.I.Sh.", lambda e: e.full_name), ("Lavozim", lambda e: e.position), ("Filial", lambda e: e.branch),
                    ("Ishga kirgan", lambda e: e.hired_on.strftime("%d.%m.%Y")), ("Maosh turi", lambda e: e.get_pay_type_display()),
                    ("Stavka", lambda e: e.rate)],
        "money_cols": {5},
        "deletable": True,
    },
    "ish-jadvali": {
        "title": "Haftalik ish kunlari", "hint": "Filial tanlanmagan qator hamma filiallar uchun amal qiladi.",
        "model": WeeklySchedule, "cap": "staff",
        "form": _model_form(WeeklySchedule, ["branch", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"],
                            labels={"branch": "Filial (bo'sh = hammasi)"}),
        "queryset": lambda: WeeklySchedule.objects.select_related("branch"),
        "columns": [("Filial", lambda w: w.branch or "Hamma filiallar"),
                    ("Ish kunlari", lambda w: ", ".join(n for n, f in [("Du", w.monday), ("Se", w.tuesday), ("Cho", w.wednesday),
                     ("Pa", w.thursday), ("Ju", w.friday), ("Sha", w.saturday), ("Ya", w.sunday)] if f))],
        "deletable": True,
    },
    "bayramlar": {
        "title": "Bayramlar va maxsus kunlar", "hint": "Bayram = dam olish kuni. Qo'shimcha ish kuni uchun \"Ish kuni\" ni belgilang.",
        "model": CalendarException, "cap": "staff",
        "form": _model_form(CalendarException, ["date", "comment", "is_workday", "branch"],
                            labels={"date": "Sana", "comment": "Izoh", "is_workday": "Ish kuni", "branch": "Filial (bo'sh = hammasi)"},
                            widgets={"date": DATE}),
        "queryset": lambda: CalendarException.objects.select_related("branch").order_by("-date"),
        "columns": [("Sana", lambda c: c.date.strftime("%d.%m.%Y")), ("Izoh", lambda c: c.comment),
                    ("Turi", lambda c: "Ish kuni" if c.is_workday else "Dam"), ("Filial", lambda c: c.branch or "Hammasi")],
        "deletable": True,
    },
    "xizmatchilar": {
        "title": "Tashqi xizmatchilar (biz qarzdormiz)",
        "hint": "Kommunal, yoqilg'i, ta'mir, ijara, oylik, soliq, ehtiyot qismlar, internet. Qarz = hisob-fakturalar − tasdiqlangan to'lovlar.",
        "model": Supplier, "cap": "accounting",
        "form": _model_form(Supplier, ["name", "kind", "service", "phone", "tin"]),
        "queryset": lambda: Supplier.objects.all(),
        "columns": [("Nomi", lambda s: s.name), ("Turi", lambda s: s.get_kind_display()), ("Izoh", lambda s: s.service),
                    ("Telefon", lambda s: s.phone), ("Qarz", lambda s: s.debt)],
        "money_cols": {4},
        "deletable": True,
    },
    "hisob-fakturalar": {
        "title": "Xizmatchilar hisob-fakturalari (qarz)", "hint": "Xizmat ko'rsatilganda yozing; to'lov Xarajatlar oynasida xizmatchini tanlab yoziladi.",
        "model": SupplierBill, "cap": "accounting",
        "form": _model_form(SupplierBill, ["supplier", "branch", "amount", "date", "due_date", "comment"],
                            labels={"supplier": "Xizmatchi", "amount": "Summa", "date": "Sana", "due_date": "To'lov muddati",
                                    "comment": "Izoh", "branch": "Filial"}, widgets={"date": DATE, "due_date": DATE}),
        "queryset": lambda: SupplierBill.objects.select_related("supplier", "branch").order_by("-date"),
        "columns": [("Sana", lambda b: b.date.strftime("%d.%m.%Y")), ("Xizmatchi", lambda b: b.supplier), ("Summa", lambda b: b.amount),
                    ("Muddat", lambda b: b.due_date.strftime("%d.%m.%Y") if b.due_date else "—"), ("Izoh", lambda b: b.comment)],
        "money_cols": {2},
        "deletable": False,
    },
    "bank-hisoblari": {
        "title": "Bank hisoblari", "hint": "Inkassatsiyada filial savdo pulini shu hisoblardan biriga yuboradi. Birinchisi asosiy hisob.",
        "model": CashAccount, "cap": "accounting",
        "form": _model_form(CashAccount, ["name", "bank_name", "account_number"],
                            labels={"name": "Nomi (masalan: Asosiy hisob)", "bank_name": "Bank", "account_number": "Hisob raqami"}),
        "queryset": lambda: CashAccount.objects.filter(kind=CashAccount.Kind.CENTRAL_BANK).order_by("id"),
        "columns": [("Nomi", lambda a: a.name or "Asosiy bank hisobi"), ("Bank", lambda a: a.bank_name), ("Hisob raqami", lambda a: a.account_number),
                    ("Qoldiq", lambda a: a.balance)],
        "money_cols": {3},
        "deletable": True,
        "before_save": "bank",
    },
    "tashqi-maktablar": {
        "title": "Franshizasiz (tashqi) avtomaktablar", "hint": "Ularning o'quvchilarini MyGov'ga biz kiritamiz; har bir o'quvchi uchun maktab bizga qarzdor bo'ladi.",
        "model": ExternalSchool, "cap": "accounting",
        "form": _model_form(ExternalSchool, ["name", "contact", "phone", "tin", "price_per_student", "is_active"]),
        "queryset": lambda: ExternalSchool.objects.all(),
        "columns": [("Nomi", lambda x: x.name), ("Mas'ul", lambda x: x.contact), ("Telefon", lambda x: x.phone),
                    ("O'quvchi narxi", lambda x: x.price_per_student), ("Qarzi", lambda x: x.debt)],
        "money_cols": {3, 4},
        "deletable": True,
    },
    "xarajat-turlari": {
        "title": "Xarajat turlari", "hint": "",
        "model": ExpenseCategory, "cap": "settings",
        "form": _model_form(ExpenseCategory, ["name"], labels={"name": "Nomi"}),
        "queryset": lambda: ExpenseCategory.objects.all(),
        "columns": [("Nomi", lambda c: c.name)],
        "deletable": True,
    },
}

GROUPS = [
    ("Foydalanuvchilar va huquqlar", ["foydalanuvchilar", "rollar"]),
    ("Tuzilma", ["filiallar", "toifalar", "guruhlar"]),
    ("Ustozlar va kalendar", ["ustozlar", "ish-jadvali", "bayramlar"]),
    ("Moliya", ["bank-hisoblari", "xizmatchilar", "hisob-fakturalar", "tashqi-maktablar", "xarajat-turlari"]),
]


def _section(request, slug):
    sec = SECTIONS.get(slug)
    if not sec:
        raise Http404
    if not (request.user.can(sec["cap"]) or request.user.can("settings")):
        raise PermissionDenied
    return sec


def _form_kwargs(sec, request):
    return {"editor": request.user} if sec["form"] is UserForm else {}


# --- ko'rinishlar --------------------------------------------------------------

@login_required
def settings_home(request):
    user = request.user
    groups = []
    for title, slugs in GROUPS:
        items = [(s, SECTIONS[s]) for s in slugs if user.can(SECTIONS[s]["cap"]) or user.can("settings")]
        if items:
            groups.append((title, items))
    if user.can("settings"):
        groups.append(("Sinov", [("__demo__", {"title": "Test ma'lumotlari", "hint": "Sinab ko'rish uchun yuklash va keyin to'liq o'chirish"})]))
    start = []
    if user.can("import_data") or user.can("accounting"):
        start = [("__old__", {"title": "Eski o'quvchilar", "hint": "Dasturgacha o'qiyotganlarni qo'lda kiritish"})]
        if user.sees_all_branches:
            start.append(("__opening__", {"title": "Boshlang'ich qoldiqlar", "hint": "Kassa va bankda hozir turgan pul"}))
    if user.can("import_data"):
        start.append(("__import__", {"title": "Excel'dan yuklash", "hint": "Guruhlar, o'quvchilar, qoldiqlar, qarzlar"}))
    if start:
        groups.append(("Boshlang'ich ma'lumot", start))
    if user.can("settings") or user.can("accounting"):
        groups.append(("Ulanishlar", [("__claude__", {"title": "Claude ulanishi", "hint": "Claude dasturdan o'qiydi va yozadi: yoqish, uzish, jurnal"})]))
    if not groups:
        raise PermissionDenied
    return render(request, "web/settings_home.html", {"groups": groups})


@login_required
def section_list(request, slug):
    sec = _section(request, slug)
    money = sec.get("money_cols", set())
    rows = [{"pk": obj.pk, "cells": [(fn(obj), i in money) for i, (_, fn) in enumerate(sec["columns"])]} for obj in sec["queryset"]()]
    return render(request, "web/settings_list.html", {"sec": sec, "slug": slug, "rows": rows, "headers": [h for h, _ in sec["columns"]]})


@login_required
def section_edit(request, slug, pk=None):
    sec = _section(request, slug)
    obj = get_object_or_404(sec["model"], pk=pk) if pk else None
    form = sec["form"](request.POST or None, instance=obj, **_form_kwargs(sec, request))
    if request.method == "POST" and form.is_valid():
        item = form.save(commit=False)
        if sec.get("before_save") == "bank" and not item.pk:
            central = Branch.objects.filter(is_central=True).first()
            if central is None:
                messages.error(request, "Avval Markaziy ofis filialini yarating.")
                return redirect("settings-section", slug=slug)
            item.branch, item.kind = central, CashAccount.Kind.CENTRAL_BANK
        item.save()
        form.save_m2m()
        messages.success(request, "Saqlandi.")
        return redirect("settings-section", slug=slug)
    return render(request, "web/settings_form.html", {"sec": sec, "slug": slug, "form": form, "obj": obj})


@login_required
@require_POST
def section_delete(request, slug, pk):
    sec = _section(request, slug)
    if not sec.get("deletable"):
        raise PermissionDenied
    obj = get_object_or_404(sec["model"], pk=pk)
    if isinstance(obj, Role) and obj.users.exists():
        messages.error(request, "Bu rolda xodimlar bor. Avval ularga boshqa rol bering.")
        return redirect("settings-section", slug=slug)
    try:
        obj.delete()
        messages.success(request, "O'chirildi.")
    except ProtectedError:
        messages.error(request, "O'chirib bo'lmaydi: bu yozuvga boshqa ma'lumotlar bog'langan. Uni nofaol qilib qo'ying.")
    return redirect("settings-section", slug=slug)


class LoginView(auth_views.LoginView):
    """Bazada foydalanuvchi bo'lmasa, avval birinchi sozlash sahifasiga."""

    def dispatch(self, request, *args, **kwargs):
        if not User.objects.exists():
            return redirect("first-run")
        return super().dispatch(request, *args, **kwargs)

    def get_default_redirect_url(self):
        # Har bir rol o'z oynasiga: buxgalter, filial menejeri, rahbar paneli...
        from django.urls import reverse

        from .views import home_url_name
        return reverse(home_url_name(self.request.user))


# --- birinchi ishga tushirish ----------------------------------------------------

class FirstRunForm(forms.Form):
    last_name = forms.CharField(label="Familiya")
    first_name = forms.CharField(label="Ism")
    username = forms.CharField(label="Login")
    phone = forms.CharField(label="Telefon", required=False)
    password = forms.CharField(label="Parol (kamida 8 belgi)", widget=forms.PasswordInput, min_length=8)
    central_name = forms.CharField(label="Markaziy ofis nomi", initial="Markaziy ofis")


def first_run(request):
    """Bazada hali birorta foydalanuvchi bo'lmasa: direktor hisobini shu yerda yaratish."""
    if User.objects.exists():
        return redirect("dashboard")
    form = FirstRunForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        central, _ = Branch.objects.get_or_create(is_central=True, defaults={"name": d["central_name"]})
        user = User.objects.create_user(
            d["username"], password=d["password"], first_name=d["first_name"], last_name=d["last_name"], phone=d["phone"],
            role=Role.default("director"), branch=central, is_staff=True, is_superuser=True,
        )
        for code in ("central_cashier", "accountant", "branch_manager", "branch_cashier", "teacher"):
            Role.default(code)
        login(request, user)
        messages.success(request, "Xush kelibsiz! Endi Sozlamalarda filiallar va xodimlarni qo'shing.")
        return redirect("settings")
    return render(request, "web/first_run.html", {"form": form})


# --- test ma'lumotlari ----------------------------------------------------------

CLEAR_WORD = "O'CHIRISH"


@login_required
def demo_data(request):
    """Test ma'lumotlarini yuklash va to'liq o'chirish (faqat sozlamalar huquqi borlar)."""
    from apps.accounts import demo

    if not request.user.can("settings"):
        raise PermissionDenied
    if request.method == "POST":
        action = request.POST.get("action")
        try:
            if action in ("load", "load_small"):
                info = demo.load(small=action == "load_small")
                messages.success(request, "Test ma'lumotlari yuklandi: " + ", ".join(f"{k}: {v}" for k, v in info.items() if k != "loginlar") + ".")
            elif action == "clear":
                if request.POST.get("confirm", "").strip().upper() != CLEAR_WORD:
                    messages.error(request, f"O'chirish uchun maydonga {CLEAR_WORD} deb yozing.")
                else:
                    demo.clear()
                    messages.success(request, "Test ma'lumotlari o'chirildi. Endi haqiqiy filiallar, guruhlar va o'quvchilarni kiritishingiz mumkin.")
                    if not User.objects.filter(pk=request.user.pk).exists():
                        return redirect("first-run")
        except demo.DemoError as e:
            messages.error(request, str(e))
        return redirect("demo-data")
    from apps.accounts.models import DemoDataset

    marker = DemoDataset.objects.first()
    return render(request, "web/demo_data.html", {
        "marker": marker, "can_load": demo.can_load(), "password": demo.PASSWORD, "clear_word": CLEAR_WORD,
        "is_demo_user": bool(marker and request.user.username in marker.usernames),
    })
