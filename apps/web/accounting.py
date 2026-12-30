"""Bosh buxgalter, MyGov, tashqi haq-qarz, filial menejeri oynasi va kassa daftari."""

from datetime import timedelta
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.finance import cashbook, services
from apps.finance.models import CashAccount, CashTransfer, Expense, ExpenseRequest, Payment, Refund, Supplier, SupplierBill
from apps.finance.reports import expense_types, group_debts, monthly_flow, supplier_aging
from apps.students import mygov
from apps.students.models import Enrollment, ExternalSchool, ExternalStudent, MyGovRecord, MyGovUpload

from .forms import CashbookFilter, ExternalStudentForm, MyGovUploadForm, SchoolPaymentForm, SupplierBillForm
from .views import MONTHS, _back, _need_any, _run, visible_accounts


def _accounting(user):
    if not user.can("accounting"):
        raise PermissionDenied


def accounting_counts():
    return {
        "students": Enrollment.objects.filter(review_status=Enrollment.Review.PENDING).count(),
        "spends": Expense.objects.filter(status=Expense.Status.PENDING).count(),
        "requests": ExpenseRequest.objects.filter(status=ExpenseRequest.Status.PENDING).count(),
        "refunds": Refund.objects.filter(status=Refund.Status.PENDING).count(),
        "transfers": CashTransfer.objects.filter(status=CashTransfer.Status.IN_TRANSIT, kind__in=[
            CashTransfer.Kind.HANDOVER, CashTransfer.Kind.COLLECTION, CashTransfer.Kind.RETURN, CashTransfer.Kind.BANK_DEPOSIT]).count(),
        "bank_payments": Payment.objects.filter(status=Payment.Status.PENDING).count(),
        "mygov_red": MyGovRecord.objects.filter(status=MyGovRecord.Status.UNMATCHED, upload__applied=True).count(),
    }


# --- bosh buxgalter ----------------------------------------------------------

SHOWN_TASKS = 5


def _bars(rows):
    """Diagramma uchun ulush: eng kattasi 100%. Manfiy yoki nol qiymatda ustun chizilmaydi."""
    top = max([r["sum"] for r in rows] + [0])
    for r in rows:
        r["pct"] = max(1, int(r["sum"] * 100 / top)) if r["sum"] > 0 else 0
    return rows


def _short(value):
    """Ustun tepasidagi yozuv: mln so'mda."""
    mln = Decimal(value) / 1_000_000
    return f"{mln:.0f}" if abs(mln) >= 10 or mln == 0 else f"{mln:.1f}".replace(".", ",")


def _tasks(user):
    """Buxgalterdan javob kutayotgan hamma ish bitta ro'yxatda: eng ko'p kutayotgani birinchi."""
    approver, out = user.can("approve"), []

    def add(obj, when, icon, color, title, note, amount, url, **extra):
        out.append({"obj": obj, "date": timezone.localtime(when).date() if hasattr(when, "hour") else when, "icon": icon, "color": color,
                    "title": title, "note": note, "amount": amount, "url": url, "yes": "approve", "yes_label": "Tasdiqlash", "can": approver, **extra})

    for x in Expense.objects.filter(status=Expense.Status.PENDING).select_related(
            "account__branch", "for_branch", "category", "supplier", "created_by").order_by("date", "id")[:50]:
        what = ", ".join(str(v) for v in (x.category, x.comment, x.supplier) if v) or "xarajat"
        add(x, x.date, "receipt", "q-orange", f"{x.source_label}: {what}", f"Xarajat · {x.created_by}", x.amount,
            reverse("spend-action", args=[x.pk]), receipt=x.receipt)
    for r in ExpenseRequest.objects.filter(status=ExpenseRequest.Status.PENDING).select_related("branch", "requested_by").order_by("id")[:50]:
        add(r, r.requested_at, "receipt", "q-orange", f"{r.branch}: {r.purpose}", f"Filialning pul so'rovi · {r.requested_by}", r.amount,
            reverse("expense-action", args=[r.pk]))
    for r in Refund.objects.filter(status=Refund.Status.PENDING).select_related("enrollment__student", "enrollment__group").order_by("id")[:50]:
        add(r, r.created_at, "scale", "q-purple", f"{r.enrollment.student}, {r.enrollment.group.number}-guruh", f"Pul qaytarish · {r.reason}",
            r.requested_amount, reverse("refund-action", args=[r.pk]))
    for p in Payment.objects.filter(status=Payment.Status.PENDING).select_related("enrollment__student", "enrollment__group", "branch").order_by("id")[:50]:
        add(p, p.created_at, "wallet", "q-amber", f"{p.enrollment.student}, {p.enrollment.group.number}-guruh",
            f"{p.get_method_display()}: bankda tekshiring", p.amount, reverse("payment-action", args=[p.pk]), yes="confirm", can=True)
    waiting = []
    for t in CashTransfer.objects.filter(status=CashTransfer.Status.IN_TRANSIT).select_related(
            "from_account__branch", "to_account__branch", "sent_by").order_by("id"):
        if services.can_receive(user, t):
            add(t, t.sent_at, "wallet", "q-amber", f"{t.from_label} → {t.to_label}", f"Kelgan pul · {t.sent_by}", t.amount,
                reverse("transfer-action", args=[t.pk]), yes="accept", yes_label="Bankka tushdi" if t.to_bank else "Qabul qilindi", can=True)
        else:
            waiting.append(t)
    for e in Enrollment.objects.filter(review_status=Enrollment.Review.PENDING).select_related("student", "group__branch").order_by("date", "id")[:50]:
        add(e, e.date, "users", "q-green", f"{e.student}, {e.group.number}-guruh",
            "Yangi o'quvchi · " + ("hujjatlari to'liq" if e.checks_ok else "hujjatida kamchilik bor"), None, reverse("review-queue"), review=True)
    out.sort(key=lambda r: r["date"])
    return out, waiting


@login_required
def accounting_home(request):
    user = request.user
    _accounting(user)
    counts, today = accounting_counts(), timezone.localdate()
    tasks, waiting = _tasks(user)
    debts, aging = group_debts(), supplier_aging(today)

    flow = monthly_flow(today)
    top = max([max(m["income"], m["expense"]) for m in flow] + [0])
    for m in flow:
        m["name"] = MONTHS[m["first"].month - 1].capitalize()
        m["short"] = m["name"] if len(m["name"]) < 5 else m["name"][:3]
        for k in ("income", "expense"):
            m[k + "_h"] = max(2, int(m[k] * 100 / top)) if m[k] > 0 else 0
            m[k + "_s"] = _short(m[k])

    K, accounts = CashAccount.Kind, list(CashAccount.objects.select_related("branch").order_by("id"))
    money = [{"name": (a.name or a.bank_name or "Bank hisobi") if a.kind == K.CENTRAL_BANK else "Markaziy kassa", "sum": a.balance} for a in accounts if a.kind in (K.CENTRAL_CASH, K.CENTRAL_BANK)]
    for kind, name in ((K.BRANCH_INCOME, "Filiallar savdo kassasi"), (K.BRANCH_EXPENSE, "Filiallar xarajat kassasi")):
        rows = [a.balance for a in accounts if a.kind == kind]
        if rows:
            money.append({"name": name, "sum": sum(rows, Decimal(0))})
    money.sort(key=lambda r: -r["sum"])

    by_branch = {}
    for r in debts:
        row = by_branch.setdefault(r["branch_id"], {"name": r["branch"], "pk": r["branch_id"], "sum": Decimal(0)})
        row["sum"] += r["debt"]
    types = expense_types(today.replace(day=1), today)
    return render(request, "web/acc_home.html", {
        "c": counts, "today_date": today, "waiting": sum(v for k, v in counts.items() if k != "mygov_red"),
        "tasks": tasks[:SHOWN_TASKS], "more_tasks": tasks[SHOWN_TASKS:], "others_wait": waiting,
        "flow": flow, "flow_any": top > 0, "month_name": MONTHS[today.month - 1],
        "money": _bars(money), "money_total": sum((r["sum"] for r in money), Decimal(0)),
        "types": _bars(types), "types_total": sum((r["sum"] for r in types), Decimal(0)),
        "branch_debts": _bars(sorted((r for r in by_branch.values() if r["sum"] > 0), key=lambda r: -r["sum"])),
        "aging": aging,
        "students_debt": sum((r["debt"] for r in debts), Decimal(0)),
        "schools_debt": sum((x.debt for x in ExternalSchool.objects.all()), Decimal(0)),
        "suppliers_debt": sum((b["sum"] for b in aging["buckets"]), Decimal(0)) - aging["advance"],
    })


@login_required
def review_queue(request):
    user = request.user
    _accounting(user)
    status = request.GET.get("status", Enrollment.Review.PENDING)
    qs = Enrollment.objects.select_related("student", "group__branch", "group__category", "created_by", "reviewed_by")
    if status in Enrollment.Review.values:
        qs = qs.filter(review_status=status)
    branch = request.GET.get("branch", "")
    if branch.isdigit():
        qs = qs.filter(group__branch_id=int(branch))
    from apps.accounts.models import Branch
    return render(request, "web/acc_review.html", {
        "rows": list(qs.order_by("-date", "-id")[:200]), "status": status, "statuses": Enrollment.Review.choices,
        "branches": Branch.objects.filter(is_central=False), "branch": branch,
    })


@login_required
@require_POST
def review_action(request, pk):
    e = get_object_or_404(Enrollment, pk=pk)
    decision = request.POST.get("decision", "")
    labels = {"approved": "Tasdiqlandi.", "held": "Kutishga qo'yildi.", "rejected": "Rad etildi."}
    _run(request, services.review_enrollment, f"{e.student}: {labels.get(decision, '')}", enrollment=e, user=request.user,
         decision=decision, comment=request.POST.get("comment", ""))
    return _back(request, "review-queue")


# --- MyGov ----------------------------------------------------------------------

@login_required
def mygov_page(request):
    user = request.user
    _accounting(user)
    form = MyGovUploadForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        try:
            upload = mygov.create_preview(fileobj=form.cleaned_data["file"], user=user)
        except Exception:  # buzilgan yoki skan qilingan PDF
            messages.error(request, "PDF'ni o'qib bo'lmadi. Fayl MyGov'dan yuklab olingan asl PDF ekanini tekshiring.")
        else:
            if not upload.records.exists():
                messages.error(request, "PDF ichida JSHSHIR (14 xonali raqam) topilmadi. Bu fayl skan qilingan rasm bo'lishi mumkin.")
            return redirect("mygov-preview", pk=upload.pk)
    tab = request.GET.get("tab", "uploaded")
    q = request.GET.get("q", "").strip()
    uploaded = Enrollment.objects.filter(mygov_at__isnull=False).select_related("student", "group__branch", "group__teacher").order_by("-mygov_at")
    waiting = Enrollment.objects.filter(mygov_at__isnull=True, review_status=Enrollment.Review.APPROVED,
                                        status=Enrollment.Status.ACTIVE).select_related("student", "group__branch")
    ext_uploaded = ExternalStudent.objects.filter(mygov_at__isnull=False).select_related("school")
    if q:
        cond = Q(student__last_name__icontains=q) | Q(student__first_name__icontains=q) | Q(student__pinfl=q) | Q(mygov_class_number=q)
        uploaded, waiting = uploaded.filter(cond), waiting.filter(cond)
        ext_uploaded = ext_uploaded.filter(Q(last_name__icontains=q) | Q(first_name__icontains=q) | Q(pinfl=q) | Q(mygov_class_number=q))
    red = MyGovRecord.objects.filter(status=MyGovRecord.Status.UNMATCHED, upload__applied=True).select_related("upload")
    return render(request, "web/mygov.html", {
        "form": form, "tab": tab, "q": q,
        "uploaded": uploaded[:300], "waiting": waiting[:300], "ext_uploaded": ext_uploaded[:300], "red": red,
        "uploads": MyGovUpload.objects.select_related("uploaded_by")[:10],
        "counts": {"uploaded": uploaded.count() + ext_uploaded.count(), "waiting": waiting.count(), "red": red.count()},
    })


@login_required
def mygov_preview(request, pk):
    user = request.user
    _accounting(user)
    upload = get_object_or_404(MyGovUpload, pk=pk)
    if request.method == "POST" and not upload.applied:
        try:
            n = mygov.apply_upload(upload=upload, user=user)
        except PermissionDenied as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, f"{n} ta o'quvchi \"MyGov'ga yuklanganlar\"ga o'tkazildi, ismlari MyGov bo'yicha to'g'rilandi.")
            return redirect("mygov")
    records = list(upload.records.select_related("enrollment__student", "enrollment__group__branch", "external_student__school"))
    for r in records:
        r.name_changed = r.status == MyGovRecord.Status.MATCHED and mygov.nice_case(r.full_name) != r.old_name
    return render(request, "web/mygov_preview.html", {
        "upload": upload, "records": records,
        "matched": sum(1 for r in records if r.status == MyGovRecord.Status.MATCHED),
        "unmatched": sum(1 for r in records if r.status == MyGovRecord.Status.UNMATCHED),
    })


@login_required
@require_POST
def mygov_dismiss(request, pk):
    rec = get_object_or_404(MyGovRecord, pk=pk)
    _run(request, mygov.dismiss_record, "Ro'yxatdan olib tashlandi (tarixda saqlanadi).", record=rec, user=request.user,
         reason=request.POST.get("reason", ""))
    return redirect(reverse("mygov") + "?tab=red")


# --- tashqi haq-qarz ---------------------------------------------------------------

@login_required
def receivables(request):
    user = request.user
    _need_any(user, "accounting", "reports")
    can_edit = user.can("accounting")
    bill_form = SupplierBillForm(prefix="bill", initial={"date": timezone.localdate()})
    if request.method == "POST" and can_edit:
        bill_form = SupplierBillForm(request.POST, prefix="bill")
        if bill_form.is_valid():
            SupplierBill.objects.create(**bill_form.cleaned_data)
            messages.success(request, "Qarz yozildi.")
            return redirect("receivables")
    suppliers = list(Supplier.objects.all())
    by_kind = []
    for value, label in Supplier.Kind.choices:
        items = [s for s in suppliers if s.kind == value]
        if items:
            by_kind.append({"label": label, "items": items, "debt": sum((Decimal(s.debt) for s in items), Decimal(0))})
    schools = list(ExternalSchool.objects.all())
    debts = group_debts()
    return render(request, "web/receivables.html", {
        "by_kind": by_kind, "schools": schools, "bill_form": bill_form, "can_edit": can_edit,
        "suppliers_debt": sum((g["debt"] for g in by_kind), Decimal(0)),
        "schools_debt": sum((x.debt for x in schools), Decimal(0)),
        "group_debts": [r for r in debts if r["debt"] > 0][:40],
        "students_debt": sum((r["debt"] for r in debts), Decimal(0)),
    })


@login_required
def school_detail(request, pk):
    user = request.user
    _need_any(user, "accounting", "reports")
    school = get_object_or_404(ExternalSchool, pk=pk)
    can_edit = user.can("accounting")
    st_form = ExternalStudentForm(prefix="st", initial={"category": "B"})
    pay_form = SchoolPaymentForm(prefix="pay", initial={"date": timezone.localdate()})
    if request.method == "POST" and can_edit:
        if request.POST.get("action") == "student":
            st_form = ExternalStudentForm(request.POST, prefix="st")
            if st_form.is_valid():
                d = st_form.cleaned_data
                price = d.pop("price")
                ExternalStudent.objects.create(school=school, price=school.price_per_student if price is None else price,
                                               date=timezone.localdate(), created_by=user, **d)
                messages.success(request, f"O'quvchi qo'shildi. {school} qarzi oshdi.")
                return redirect("school-detail", pk=school.pk)
        elif request.POST.get("action") == "pay":
            pay_form = SchoolPaymentForm(request.POST, prefix="pay")
            if pay_form.is_valid():
                d = pay_form.cleaned_data
                if _run(request, services.receive_school_payment, "To'lov qabul qilindi.", school=school, amount=d["amount"],
                        account=d["account"], date=d["date"], comment=d["comment"], user=user):
                    return redirect("school-detail", pk=school.pk)
    return render(request, "web/school.html", {
        "school": school, "students": school.students.all(), "payments": school.payments.select_related("account"),
        "st_form": st_form, "pay_form": pay_form, "can_edit": can_edit,
    })


# --- filial menejeri ------------------------------------------------------------------

@login_required
def branch_home(request):
    user = request.user
    _need_any(user, "branch_cash", "payments")
    if not user.branch_id:
        return redirect("students")
    branch = user.branch
    income = services.get_account(branch, CashAccount.Kind.BRANCH_INCOME)
    expense = services.get_account(branch, CashAccount.Kind.BRANCH_EXPENSE)
    transfers = list(CashTransfer.objects.filter(status=CashTransfer.Status.IN_TRANSIT).filter(
        Q(from_account__branch=branch) | Q(to_account__branch=branch)).select_related("from_account__branch", "to_account__branch"))
    for t in transfers:
        t.can_receive = services.can_receive(user, t)
    today = timezone.localdate()
    payments = list(Payment.objects.filter(branch=branch, created_at__date=today).exclude(status=Payment.Status.REJECTED).select_related(
        "enrollment__student", "enrollment__group").order_by("-created_at"))
    return render(request, "web/branch_home.html", {
        "today_date": today, "today_payments": payments, "today_total": sum((p.amount for p in payments), Decimal(0)),
        "branch": branch, "income": income, "expense": expense,
        "income_sent": services.sent_total(income), "income_free": services.available_balance(income),
        "available": services.available_balance(expense), "pending_total": services.pending_expenses_total(expense),
        "transfers": transfers,
        "fix_needed": Enrollment.objects.filter(group__branch=branch, review_status__in=[Enrollment.Review.HELD, Enrollment.Review.REJECTED]).select_related("student", "group"),
        "in_review": Enrollment.objects.filter(group__branch=branch, review_status=Enrollment.Review.PENDING).count(),
        "pending_spends": Expense.objects.filter(account=expense, status=Expense.Status.PENDING),
        "active_students": Enrollment.objects.filter(group__branch=branch, status=Enrollment.Status.ACTIVE).count(),
    })


# --- kassa daftari ----------------------------------------------------------------

def _cashbook_accounts(user):
    return visible_accounts(user)


@login_required
def cashbook_view(request):
    user = request.user
    _need_any(user, "branch_cash", "central_cash", "accounting", "reports")
    accounts = _cashbook_accounts(user)
    today = timezone.localdate()
    data = request.GET.copy()
    data.setdefault("date_from", (today.replace(day=1)).isoformat())
    data.setdefault("date_to", today.isoformat())
    form = CashbookFilter(data, accounts=accounts)
    book = None
    if form.is_valid():
        d = form.cleaned_data
        d_from, d_to = d["date_from"] or today.replace(day=1), d["date_to"] or today
        if d_to < d_from:
            d_from, d_to = d_to, d_from
        if d_to - d_from > timedelta(days=740):
            d_from = d_to - timedelta(days=740)
        if d["account"]:
            chosen = [d["account"]]
        elif user.branch_id and not user.branch.is_central and not user.sees_all_branches:
            chosen = list(accounts.filter(kind__in=[CashAccount.Kind.BRANCH_INCOME, CashAccount.Kind.BRANCH_EXPENSE]))
        else:
            chosen = list(accounts.filter(branch__is_central=True)) or list(accounts[:1])
        book = cashbook.build(chosen, d_from, d_to, d["category"])
        fmt = request.GET.get("format")
        name = f"kassa-daftari-{d_from:%Y%m%d}-{d_to:%Y%m%d}"
        if fmt == "xlsx":
            resp = HttpResponse(cashbook.to_xlsx(book), content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
            resp["Content-Disposition"] = f'attachment; filename="{name}.xlsx"'
            return resp
        if fmt == "pdf":
            resp = HttpResponse(cashbook.to_pdf(book), content_type="application/pdf")
            resp["Content-Disposition"] = f'attachment; filename="{name}.pdf"'
            return resp
    balances = [{"account": a, "balance": a.balance} for a in (book.accounts if book else [])]
    return render(request, "web/cashbook.html", {"form": form, "book": book, "balances": balances,
                                                 "query": request.GET.urlencode()})

