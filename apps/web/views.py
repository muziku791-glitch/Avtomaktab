from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from apps.accounts.models import Branch
from apps.finance import services
from apps.finance.models import (
    CashAccount, CashTransfer, Expense, ExpenseRequest, Payment, PaymentAttachment, Refund, Supplier,
)
from apps.finance.reports import dashboard as dashboard_data
from apps.finance.reports import period_summary
from apps.students.models import Enrollment, Group, Student

from .forms import (
    BankMoveForm, DepositForm, EnrollForm, ExpenseForm, ExpenseRequestForm, GroupTransferForm, OldStudentForm, PaymentForm, RefundForm, ReturnForm,
    SendMoneyForm, StudentDocsForm,
)


def _back(request, default):
    nxt = request.POST.get("next")
    if nxt and url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        return redirect(nxt)
    return redirect(default)


def _need_any(user, *caps):
    if not any(user.can(c) for c in caps):
        raise PermissionDenied


def _scope(user):
    if not user.sees_all_branches and not user.branch_id:
        raise PermissionDenied
    return None if user.sees_all_branches else user.branch


def only_central_cash(user) -> bool:
    """Markaziy kassir: faqat o'z kassasi va u bilan bog'liq o'tkazmalarni ko'radi."""
    return user.can("central_cash") and not (user.can("reports") or user.can("accounting") or user.can("approve"))


def visible_accounts(user):
    qs = CashAccount.objects.select_related("branch").order_by("-branch__is_central", "branch__name", "kind", "id")
    if only_central_cash(user):
        return qs.filter(kind=CashAccount.Kind.CENTRAL_CASH)
    return qs if user.sees_all_branches else qs.filter(branch=user.branch)


def visible_transfers(user):
    qs = CashTransfer.objects.select_related("from_account__branch", "to_account__branch", "sent_by")
    if only_central_cash(user):
        K = CashAccount.Kind.CENTRAL_CASH
        return qs.filter(Q(from_account__kind=K) | Q(to_account__kind=K))
    return qs if user.sees_all_branches else qs.filter(Q(from_account__branch=user.branch) | Q(to_account__branch=user.branch))


MONTHS = ["yanvar", "fevral", "mart", "aprel", "may", "iyun", "iyul", "avgust", "sentabr", "oktabr", "noyabr", "dekabr"]


def month_from(request):
    """?oy=2026-12 → (oyning 1-kuni, oxirgi kuni, oldingi oy, keyingi oy)."""
    today = timezone.localdate()
    try:
        first = datetime.strptime(request.GET.get("oy", ""), "%Y-%m").date()
    except ValueError:
        first = today.replace(day=1)
    nxt = (first + timedelta(days=32)).replace(day=1)
    prev = (first - timedelta(days=1)).replace(day=1)
    return first, nxt - timedelta(days=1), prev, nxt


def _groups_for(user):
    qs = Group.objects.exclude(status=Group.Status.FINISHED).select_related("branch", "category")
    return qs if user.sees_all_branches else qs.filter(branch=user.branch)


def _run(request, fn, ok_message, /, **kwargs):
    """Servisni chaqiradi; xatoni foydalanuvchiga tushunarli xabar qilib ko'rsatadi."""
    try:
        result = fn(**kwargs)
    except (ValidationError, PermissionDenied) as exc:
        messages.error(request, "; ".join(getattr(exc, "messages", [str(exc)])))
        return None
    messages.success(request, ok_message)
    return result or True


# --- bosh sahifa ------------------------------------------------------------

def home_url_name(user) -> str:
    """Kirgandan keyin ochiladigan birinchi sahifa: huquqqa qarab."""
    if user.can("accounting"):
        return "accounting"
    if only_central_cash(user):
        return "central-home"
    if user.can("reports"):
        return "dashboard"
    if user.can("branch_cash") and user.branch_id:
        return "branch-home"
    if user.can("payments"):
        return "students"
    if user.can("branch_cash") or user.can("central_cash"):
        return "cash"
    if user.can("staff"):
        return "timesheet"
    if user.can("settings"):
        return "settings"
    return "no-access"


@login_required
def dashboard(request):
    user = request.user
    if not user.can("reports"):
        target = home_url_name(user)
        if target == "dashboard":
            raise PermissionDenied
        return redirect(target)
    scope = _scope(user)
    data = dashboard_data(scope)
    today = timezone.localdate()
    first, last, prev_m, next_m = month_from(request)
    month = period_summary(first, last, scope, debts=data["group_debts"])
    top = max([r["income"] for r in month["rows"]] + [1])
    for r in month["rows"]:
        r["pct"] = max(0, min(100, int(r["income"] * 100 / top)))
    K = CashAccount.Kind
    by_kind = lambda *kinds: [a for a in data["accounts"] if a["kind"] in kinds]  # noqa: E731
    ctx = {
        "d": data,
        "central_money": by_kind(K.CENTRAL_CASH, K.CENTRAL_BANK),
        "branch_money": [{"title": t, "rows": rows, "sum": sum(a["balance"] for a in rows)} for t, rows in (
            ("Filiallar savdo kassasi", by_kind(K.BRANCH_INCOME)), ("Filiallar xarajat kassasi", by_kind(K.BRANCH_EXPENSE))) if rows],
        "today": period_summary(today, today, scope, debts=data["group_debts"])["total"], "today_date": today,
        "month": month, "month_first": first, "month_name": MONTHS[first.month - 1], "prev_name": MONTHS[prev_m.month - 1], "next_name": MONTHS[next_m.month - 1],
        "prev_m": prev_m, "next_m": next_m if next_m <= today else None,
        "money_total": sum(a["balance"] for a in data["accounts"]),
        "group_debts": [r for r in data["group_debts"] if r["debt"] > 0][:15],
        "suppliers": [s for s in Supplier.objects.all() if s.debt][:8],
        "expense_requests": ExpenseRequest.objects.filter(status=ExpenseRequest.Status.PENDING).select_related("branch")[:10],
        "pending_spends": Expense.objects.filter(status=Expense.Status.PENDING).select_related("account__branch", "category")[:10],
        "approved_refunds": Refund.objects.filter(status=Refund.Status.APPROVED).select_related("enrollment__student", "enrollment__group"),
        "is_central_cashier": user.can("central_cash"),
        "refunds": Refund.objects.filter(status=Refund.Status.PENDING).select_related("enrollment__student", "enrollment__group")[:10],
        "is_approver": user.can("approve"),
    }
    return render(request, "web/dashboard.html", ctx)


@login_required
def central_home(request):
    """Markaziy kassir oynasi: kassa qoldig'i va bugun qilinadigan ishlar."""
    user = request.user
    _need_any(user, "central_cash")
    account = services.get_account(services.central_branch(), CashAccount.Kind.CENTRAL_CASH)
    today = timezone.localdate()
    entries = account.entries.filter(created_at__date=today)
    transfers = [t for t in visible_transfers(user).filter(status=CashTransfer.Status.IN_TRANSIT)]
    for t in transfers:
        t.can_receive = services.can_receive(user, t)
    return render(request, "web/central_home.html", {
        "today_date": today, "account": account, "free": services.available_balance(account), "sent": services.sent_total(account),
        "pending_total": services.pending_expenses_total(account),
        "today_in": sum(e.amount for e in entries if e.amount > 0), "today_out": -sum(e.amount for e in entries if e.amount < 0),
        "to_accept": [t for t in transfers if t.can_receive], "waiting": [t for t in transfers if not t.can_receive],
        "to_fund": ExpenseRequest.objects.filter(status=ExpenseRequest.Status.APPROVED).select_related("branch"),
        "to_refund": Refund.objects.filter(status=Refund.Status.APPROVED).select_related("enrollment__student", "enrollment__group__branch"),
        "bank_payments": Payment.objects.filter(status=Payment.Status.PENDING).count(),
    })


# --- o'quvchilar --------------------------------------------------------------

def search_enrollments(qs, q):
    """Familiya va ism (istalgan tartibda), telefon, JSHSHIR yoki guruh raqami bo'yicha."""
    for word in q.split():
        qs = qs.filter(Q(student__last_name__icontains=word) | Q(student__first_name__icontains=word) | Q(student__middle_name__icontains=word)
                       | Q(student__phone__icontains=word) | Q(student__pinfl__startswith=word) | Q(group__number=word))
    return qs


@login_required
def pay_search(request):
    """To'lov olish: avval o'quvchini topamiz, keyin uning sahifasida to'lov kiritiladi."""
    user = request.user
    _need_any(user, "payments", "reports")
    q = request.GET.get("q", "").strip()
    rows = []
    if q:
        qs = Enrollment.objects.filter(status=Enrollment.Status.ACTIVE).select_related("student", "group__branch", "group__category")
        if not user.sees_all_branches:
            qs = qs.filter(group__branch=user.branch)
        rows = search_enrollments(qs, q).order_by("student__last_name", "student__first_name")[:40]
    return render(request, "web/pay_search.html", {"q": q, "rows": rows})

@login_required
def students(request):
    user = request.user
    _need_any(user, "payments", "reports")
    qs = Enrollment.objects.select_related("student", "group", "group__branch", "group__category").order_by("-date")
    if not user.sees_all_branches:
        qs = qs.filter(group__branch=user.branch)
    q = request.GET.get("q", "").strip()
    qs = search_enrollments(qs, q)
    status = request.GET.get("status", "active")
    if status:
        qs = qs.filter(status=status)
    group = request.GET.get("group", "").strip()
    if group.isdigit():
        qs = qs.filter(group_id=int(group))
    # Filial menejeri faol o'quvchilar ro'yxatini qarzlarsiz ko'radi; qarzlar rahbar va buxgalterda.
    show_debt = user.can("reports") or user.can("accounting")
    rows = list(qs[:300])
    if show_debt and request.GET.get("debt"):
        rows = [e for e in rows if e.debt > 0]
    return render(request, "web/students.html", {
        "rows": rows, "q": q, "status": status, "statuses": Enrollment.Status.choices, "show_debt": show_debt,
        "group": Group.objects.filter(pk=int(group)).select_related("branch").first() if group.isdigit() else None,
    })


@login_required
def enroll(request):
    user = request.user
    _need_any(user, "payments")
    groups = _groups_for(user)
    form = EnrollForm(request.POST or None, request.FILES or None, groups=groups)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        try:
            with transaction.atomic():
                if not user.sees_all_branches and d["group"].branch_id != user.branch_id:
                    raise PermissionDenied("Bu guruh boshqa filialga tegishli.")
                student = Student.objects.create(
                    last_name=d["last_name"], first_name=d["first_name"], middle_name=d["middle_name"],
                    phone=d["phone"], pinfl=d["pinfl"], passport=d["passport"], birth_date=d["birth_date"],
                )
                enrollment = Enrollment.objects.create(
                    student=student, group=d["group"], contract_number=d["contract_number"], contract_file=d["contract_file"] or "",
                    price=d["price"] if d["price"] is not None else d["group"].price,
                    discount=d["discount"] or 0, date=timezone.localdate(), created_by=user,
                )
                payment = None
                if d["first_payment"]:
                    payment = services.receive_payment(enrollment=enrollment, amount=d["first_payment"], method=d["method"], user=user)
                    if d["attachment"]:
                        PaymentAttachment.objects.create(payment=payment, file=d["attachment"], uploaded_by=user)
        except (ValidationError, PermissionDenied) as exc:
            messages.error(request, "; ".join(getattr(exc, "messages", [str(exc)])))
        else:
            messages.success(request, f"{student} {enrollment.group.number}-guruhga qabul qilindi. Hujjatlarni bosh buxgalter tekshiradi.")
            url = reverse("enrollment", args=[enrollment.pk])
            return redirect(f"{url}?chek={payment.pk}" if payment else url)
    return render(request, "web/enroll.html", {"form": form})


@login_required
def old_student(request):
    """Eski o'quvchini qo'lda kiritish: ketma-ket kiritish uchun guruh saqlanib qoladi."""
    user = request.user
    _need_any(user, "payments", "accounting", "import_data")
    groups = Group.objects.select_related("branch", "category")
    if not user.sees_all_branches:
        groups = groups.filter(branch=user.branch)
    group_id = request.GET.get("guruh", "")
    form = OldStudentForm(request.POST or None, groups=groups, initial={"group": group_id if group_id.isdigit() else None})
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        e = _run(request, services.add_old_student, f"{d['last_name']} {d['first_name']} kiritildi. Keyingisini yozishingiz mumkin.",
                 group=d["group"], price=d["price"] if d["price"] is not None else d["group"].price, discount=d["discount"], paid=d["paid"],
                 date=d["date"] or d["group"].start_date, contract_number=d["contract_number"], user=user,
                 student_data={k: d[k] for k in ("last_name", "first_name", "middle_name", "phone", "pinfl", "passport", "birth_date")})
        if e:
            return redirect(f"{request.path}?guruh={d['group'].pk}")
    recent = Enrollment.objects.filter(is_opening=True).select_related("student", "group__branch").order_by("-id")
    if not user.sees_all_branches:
        recent = recent.filter(group__branch=user.branch)
    return render(request, "web/old_student.html", {
        "form": form, "recent": recent[:15], "count": recent.count(),
        "needs_review": not (user.can("accounting") or user.can("import_data")),
    })


@login_required
def opening_balances(request):
    """Boshlang'ich qoldiqlar: dastur ishga tushganda kassa va bankda turgan pul."""
    user = request.user
    _need_any(user, "accounting", "import_data")
    if not user.sees_all_branches:
        raise PermissionDenied
    K = CashAccount.Kind
    for b in Branch.objects.filter(is_active=True):
        for kind in ([K.CENTRAL_CASH] if b.is_central else [K.BRANCH_INCOME, K.BRANCH_EXPENSE]):
            services.get_account(b, kind)
    if request.method == "POST":
        account = get_object_or_404(CashAccount, pk=request.POST.get("account"))
        raw = "".join(request.POST.get("amount", "").split())
        try:
            amount = Decimal(raw.replace(",", "."))
            if not amount.is_finite() or amount >= 10 ** 12:
                raise InvalidOperation
        except InvalidOperation:
            messages.error(request, "Summani son bilan yozing.")
        else:
            _run(request, services.set_opening_balance, f"{account}: boshlang'ich qoldiq saqlandi.", account=account, amount=amount, user=user)
        return redirect("opening-balances")
    rows = [{"account": a, "label": f"Bank: {a}" if a.kind == K.CENTRAL_BANK else a.get_kind_display(), **services.opening_state(a)}
            for a in visible_accounts(user)]
    return render(request, "web/opening_balances.html", {"rows": rows, "has_bank": any(r["account"].kind == K.CENTRAL_BANK for r in rows)})


@login_required
def receipt(request, pk):
    """To'lov cheki: 80 mm chek printeriga ham, oddiy A4 printerga ham tushadi."""
    from .words import money_words

    user = request.user
    _need_any(user, "payments", "reports", "accounting")
    p = get_object_or_404(Payment.objects.select_related("enrollment__student", "enrollment__group__branch", "enrollment__group__category", "branch", "created_by"), pk=pk)
    if not user.sees_all_branches and p.enrollment.group.branch_id != user.branch_id:
        raise PermissionDenied
    if p.status == Payment.Status.REJECTED:
        messages.error(request, "Rad etilgan to'lovga chek chiqarilmaydi.")
        return redirect("enrollment", pk=p.enrollment_id)
    return render(request, "web/receipt.html", {"p": p, "e": p.enrollment, "words": money_words(p.amount), "printed": timezone.now()})


@login_required
def enrollment(request, pk):
    user = request.user
    _need_any(user, "payments", "reports")
    e = get_object_or_404(Enrollment.objects.select_related("student", "group__branch", "group__category"), pk=pk)
    if not user.sees_all_branches and e.group.branch_id != user.branch_id:
        raise PermissionDenied
    pay_form = PaymentForm(prefix="pay")
    transfer_form = GroupTransferForm(prefix="trf", groups=_groups_for(user).exclude(pk=e.group_id))
    refund_form = RefundForm(prefix="ref")
    st = e.student
    docs_form = StudentDocsForm(prefix="doc", initial={
        "last_name": st.last_name, "first_name": st.first_name, "middle_name": st.middle_name, "pinfl": st.pinfl,
        "passport": st.passport, "birth_date": st.birth_date, "contract_number": e.contract_number})
    can_fix = user.can("payments") and e.review_status != Enrollment.Review.APPROVED

    if request.method == "POST":
        action = request.POST.get("action")
        if action == "docs" and can_fix:
            docs_form = StudentDocsForm(request.POST, request.FILES, prefix="doc")
            if docs_form.is_valid():
                d = docs_form.cleaned_data
                for f in ("last_name", "first_name", "middle_name", "pinfl", "passport", "birth_date"):
                    setattr(st, f, d[f])
                st.save()
                e.contract_number = d["contract_number"]
                if d["contract_file"]:
                    e.contract_file = d["contract_file"]
                e.save(update_fields=["contract_number", "contract_file"])
                services.resubmit_enrollment(enrollment=e, user=user)
                messages.success(request, "Ma'lumotlar saqlandi va qayta buxgalter tekshiruviga yuborildi.")
                return redirect("enrollment", pk=e.pk)
        elif action == "pay":
            pay_form = PaymentForm(request.POST, request.FILES, prefix="pay")
            if pay_form.is_valid():
                d = pay_form.cleaned_data
                payment = _run(request, services.receive_payment, "To'lov qabul qilindi.", enrollment=e,
                               amount=d["amount"], method=d["method"], user=user, receipt_number=d["receipt_number"])
                if payment and d["attachment"]:
                    PaymentAttachment.objects.create(payment=payment, file=d["attachment"], uploaded_by=user)
                if payment:
                    return redirect(f"{reverse('enrollment', args=[e.pk])}?chek={payment.pk}")
        elif action == "delete_old":
            if _run(request, services.delete_old_student, "O'quvchi o'chirildi.", enrollment=e, user=user):
                return redirect("students")
        elif action == "transfer":
            transfer_form = GroupTransferForm(request.POST, prefix="trf", groups=_groups_for(user).exclude(pk=e.group_id))
            if transfer_form.is_valid():
                new = _run(request, services.transfer_to_group, "O'quvchi yangi guruhga o'tkazildi.",
                           enrollment=e, new_group=transfer_form.cleaned_data["new_group"], user=user)
                if new:
                    return redirect("enrollment", pk=new.pk)
        elif action == "refund":
            refund_form = RefundForm(request.POST, prefix="ref")
            if refund_form.is_valid():
                if _run(request, services.request_refund, "Pul qaytarish so'rovi bosh buxgalterga yuborildi.", enrollment=e,
                        amount=refund_form.cleaned_data["amount"], reason=refund_form.cleaned_data["reason"], user=user):
                    return redirect("enrollment", pk=e.pk)

    ctx = {
        "e": e,
        "payments": e.payments.select_related("created_by").prefetch_related("attachments"),
        "refunds": e.refunds.all(),
        "pay_form": pay_form, "transfer_form": transfer_form, "refund_form": refund_form,
        "docs_form": docs_form, "can_fix": can_fix, "can_delete_old": services.can_delete_old_student(user, e),
        "new_receipt": e.payments.filter(pk=request.GET["chek"]).first() if request.GET.get("chek", "").isdigit() else None,
        "show_debt": user.can("reports") or user.can("accounting") or user.can("payments"),
    }
    return render(request, "web/enrollment.html", ctx)


# --- kassalar -----------------------------------------------------------------

@login_required
def cash(request):
    user = request.user
    _need_any(user, "central_cash", "branch_cash", "reports", "accounting")
    accounts = visible_accounts(user)
    transfers = visible_transfers(user)
    pending_payments = Payment.objects.none()
    if user.can("central_cash") or user.can("accounting"):
        pending_payments = Payment.objects.filter(status=Payment.Status.PENDING).select_related(
            "enrollment__student", "enrollment__group", "branch").prefetch_related("attachments")

    is_branch = user.can("branch_cash") and user.branch_id is not None and not user.branch.is_central
    accounts = list(accounts)
    for a in accounts:
        a.sent = services.sent_total(a)
    send_form = SendMoneyForm(prefix="snd")
    return_form = ReturnForm(prefix="ret")
    deposit_form = DepositForm(prefix="dep")
    to_bank_form = BankMoveForm(prefix="tob")
    from_bank_form = BankMoveForm(prefix="frb")
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "send" and is_branch:
            send_form = SendMoneyForm(request.POST, prefix="snd")
            if send_form.is_valid():
                d = send_form.cleaned_data
                if d["destination"] == "central":
                    ok = _run(request, services.send_to_central, "Pul markazga yuborildi. Qabul qilinishini kuting.",
                              branch=user.branch, amount=d["amount"], courier=d["courier"], user=user)
                else:
                    bank = get_object_or_404(CashAccount, pk=int(d["destination"].split(":")[1]), kind=CashAccount.Kind.CENTRAL_BANK)
                    ok = _run(request, services.send_to_bank, "Inkassatsiya yozildi. Buxgalter bankda ko'rgach tasdiqlaydi.",
                              branch=user.branch, amount=d["amount"], bank_account=bank, courier=d["courier"], user=user)
                if ok:
                    return redirect("cash")
        elif action == "return" and is_branch:
            return_form = ReturnForm(request.POST, prefix="ret")
            if return_form.is_valid():
                d = return_form.cleaned_data
                if _run(request, services.return_leftover, "Qoldiq markazga yuborildi. Qabul qilinishini kuting.",
                        branch=user.branch, amount=d["amount"], courier=d["courier"], comment=d["comment"], user=user):
                    return redirect("cash")
        elif action == "to_bank" and user.can("central_cash"):
            to_bank_form = BankMoveForm(request.POST, prefix="tob")
            if to_bank_form.is_valid():
                d = to_bank_form.cleaned_data
                if _run(request, services.central_to_bank, "Yozildi. Buxgalter bankda ko'rgach pul bank hisobiga o'tadi.",
                        amount=d["amount"], bank_account=d["bank"], courier=d["courier"], comment=d["comment"], user=user):
                    return redirect("cash")
        elif action == "from_bank" and user.can("accounting"):
            from_bank_form = BankMoveForm(request.POST, prefix="frb")
            if from_bank_form.is_valid():
                d = from_bank_form.cleaned_data
                if _run(request, services.bank_to_central, "Yozildi. Markaziy kassir pulni olgach kassaga tushadi.",
                        amount=d["amount"], bank_account=d["bank"], courier=d["courier"], comment=d["comment"], user=user):
                    return redirect("cash")
        elif action == "deposit" and user.can("central_cash"):
            deposit_form = DepositForm(request.POST, prefix="dep")
            if deposit_form.is_valid():
                d = deposit_form.cleaned_data
                if _run(request, services.send_deposit, "Xarajat puli filialga yuborildi. Filial qabul qilishini kuting.",
                        branch=d["branch"], amount=d["amount"], comment=d["comment"], user=user):
                    return redirect("cash")

    in_transit = list(transfers.filter(status=CashTransfer.Status.IN_TRANSIT))
    for t in in_transit:
        t.can_receive = services.can_receive(user, t)
    ctx = {
        "accounts": accounts,
        "in_transit": in_transit,
        "history": transfers.exclude(status=CashTransfer.Status.IN_TRANSIT)[:30],
        "pending_payments": pending_payments,
        "send_form": send_form, "return_form": return_form, "deposit_form": deposit_form,
        "is_branch": is_branch,
        "to_bank_form": to_bank_form, "from_bank_form": from_bank_form,
        "can_deposit": user.can("central_cash"), "can_withdraw": user.can("accounting"),
    }
    return render(request, "web/cash.html", ctx)


@login_required
@require_POST
def transfer_action(request, pk):
    t = get_object_or_404(CashTransfer, pk=pk)
    if request.POST.get("action") == "accept":
        received = request.POST.get("received_amount") or None
        _run(request, services.accept_transfer, "Pul qabul qilindi.", transfer=t, user=request.user, received_amount=received)
    else:
        _run(request, services.reject_transfer, "O'tkazma rad etildi, pul qaytarildi.", transfer=t, user=request.user,
             comment=request.POST.get("comment", ""))
    return _back(request, "cash")


@login_required
@require_POST
def payment_action(request, pk):
    p = get_object_or_404(Payment, pk=pk)
    approve = request.POST.get("action") == "confirm"
    _run(request, services.confirm_bank_payment, "To'lov tasdiqlandi." if approve else "To'lov rad etildi.",
         payment=p, user=request.user, approve=approve, comment=request.POST.get("comment", ""))
    return _back(request, "cash")


# --- xarajatlar ---------------------------------------------------------------

@login_required
def expenses(request):
    user = request.user
    _need_any(user, "central_cash", "branch_cash", "approve", "reports", "accounting")
    requests_qs = ExpenseRequest.objects.select_related("branch", "category", "requested_by")
    spends = Expense.objects.select_related("account__branch", "for_branch", "category", "supplier", "created_by", "decided_by").order_by("-id")
    if not user.sees_all_branches:
        requests_qs = requests_qs.filter(branch=user.branch)
        spends = spends.filter(account__branch=user.branch)
    elif only_central_cash(user):
        spends = spends.filter(account__kind=CashAccount.Kind.CENTRAL_CASH)
    is_branch = user.can("branch_cash") and not user.can("central_cash") and user.branch_id is not None
    can_spend_central = user.can("central_cash") or user.can("accounting")
    req_form = ExpenseRequestForm(prefix="req")
    pay_from = None
    if not is_branch and can_spend_central:
        services.get_account(services.central_branch(), CashAccount.Kind.CENTRAL_CASH)
        kinds = [CashAccount.Kind.CENTRAL_CASH] + ([CashAccount.Kind.CENTRAL_BANK] if user.can("accounting") else [])
        pay_from = CashAccount.objects.filter(kind__in=kinds).order_by("-kind", "id")
    exp_form = ExpenseForm(prefix="exp", accounts=pay_from)

    if request.method == "POST":
        if request.POST.get("action") == "request" and is_branch:
            req_form = ExpenseRequestForm(request.POST, prefix="req")
            if req_form.is_valid():
                d = req_form.cleaned_data
                if _run(request, services.request_expense, "So'rov bosh buxgalterga yuborildi.", branch=user.branch,
                        amount=d["amount"], purpose=d["purpose"], category=d["category"], user=user):
                    return redirect("expenses")
        elif request.POST.get("action") == "spend" and (is_branch or can_spend_central):
            exp_form = ExpenseForm(request.POST, request.FILES, prefix="exp", accounts=pay_from)
            if exp_form.is_valid():
                d = exp_form.cleaned_data
                account = services.get_account(user.branch, CashAccount.Kind.BRANCH_EXPENSE) if is_branch else d["account"]
                if _run(request, services.record_expense, "Xarajat yozildi. Bosh buxgalter tasdiqlagach kassadan yechiladi.",
                        account=account, for_branch=d.get("for_branch"),
                        amount=d["amount"], user=user, date=timezone.localdate(), category=d["category"],
                        supplier=d["supplier"], comment=d["comment"], receipt=d["receipt"]):
                    return redirect("expenses")

    balance = None
    if is_branch:
        acc = services.get_account(user.branch, CashAccount.Kind.BRANCH_EXPENSE)
        balance = {"balance": acc.balance, "available": services.available_balance(acc), "pending": services.pending_expenses_total(acc)}
    ctx = {
        "requests": requests_qs[:50],
        "pending_spends": spends.filter(status=Expense.Status.PENDING),
        "spends": spends.exclude(status=Expense.Status.PENDING)[:50],
        "req_form": req_form, "exp_form": exp_form,
        "is_branch": is_branch, "balance": balance,
        "is_approver": user.can("approve"),
        "is_central_cashier": user.can("central_cash"),
        "can_spend": is_branch or can_spend_central, "can_spend_bank": not is_branch and user.can("accounting"),
    }
    return render(request, "web/expenses.html", ctx)


@login_required
@require_POST
def expense_action(request, pk):
    r = get_object_or_404(ExpenseRequest, pk=pk)
    action = request.POST.get("action")
    if action in ("approve", "reject"):
        _run(request, services.decide_expense, "Tasdiqlandi." if action == "approve" else "Rad etildi.",
             request=r, user=request.user, approve=action == "approve", comment=request.POST.get("comment", ""))
    elif action == "fund":
        _run(request, services.fund_expense, "Pul filialga yuborildi. Filial qabul qilishini kuting.", request=r, user=request.user)
    return _back(request, "expenses")


@login_required
@require_POST
def spend_action(request, pk):
    e = get_object_or_404(Expense, pk=pk)
    approve = request.POST.get("action") == "approve"
    _run(request, services.decide_spend, "Xarajat tasdiqlandi, kassadan yechildi." if approve else "Xarajat rad etildi.",
         expense=e, user=request.user, approve=approve, comment=request.POST.get("comment", ""))
    return _back(request, "expenses")


@login_required
@require_POST
def refund_action(request, pk):
    r = get_object_or_404(Refund, pk=pk)
    action = request.POST.get("action")
    if action in ("approve", "reject"):
        _run(request, services.decide_refund, "Tasdiqlandi." if action == "approve" else "Rad etildi.",
             refund=r, user=request.user, approve=action == "approve", approved_amount=request.POST.get("approved_amount") or None)
    elif action == "pay":
        account = services.get_account(services.central_branch(), request.POST.get("kind", CashAccount.Kind.CENTRAL_CASH))
        _run(request, services.pay_refund, "Pul o'quvchiga qaytarildi.", refund=r, account=account, user=request.user)
    return _back(request, "dashboard")


# --- Excel import -------------------------------------------------------------

def _can_import(user):
    return user.can("import_data")


@login_required
def imports(request):
    from apps.imports.importer import run_import
    from apps.imports.models import ImportJob

    if not _can_import(request.user):
        raise PermissionDenied
    if request.method == "POST":
        kind, upload = request.POST.get("kind"), request.FILES.get("file")
        if kind not in ImportJob.Kind.values or not upload:
            messages.error(request, "Turini tanlang va .xlsx faylni biriktiring.")
        elif not upload.name.lower().endswith(".xlsx"):
            messages.error(request, "Faqat .xlsx fayl qabul qilinadi.")
        else:
            job = run_import(ImportJob.objects.create(kind=kind, file=upload, created_by=request.user))
            if job.status == ImportJob.Status.DONE:
                messages.success(request, f"{job.rows_imported} ta qator yuklandi.")
            else:
                messages.error(request, "Hech narsa yozilmadi: faylda xatolar bor. Pastdagi ro'yxatni tuzatib qayta yuklang.")
            return redirect("imports")
    jobs = ImportJob.objects.select_related("created_by")[:20]
    return render(request, "web/imports.html", {"kinds": ImportJob.Kind.choices, "jobs": jobs})


@login_required
def import_template(request, kind):
    from django.http import Http404, HttpResponse

    from apps.imports.templates_xlsx import TEMPLATES, build_template

    if not _can_import(request.user):
        raise PermissionDenied
    if kind not in TEMPLATES:
        raise Http404
    resp = HttpResponse(build_template(kind), content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    resp["Content-Disposition"] = f'attachment; filename="shablon-{kind}.xlsx"'
    return resp


# --- ustozlar tabeli va maosh ----------------------------------------------------

@login_required
def timesheet(request):
    import calendar
    from datetime import date as _date

    from apps.staff.models import Employee, Payroll, Timesheet
    from apps.staff.services import calculate_payroll

    user = request.user
    if not user.can("staff"):
        raise PermissionDenied
    try:
        year, month = (int(x) for x in request.GET.get("oy", timezone.localdate().strftime("%Y-%m")).split("-"))
        _date(year, month, 1)
    except ValueError:
        year, month = timezone.localdate().year, timezone.localdate().month
    employees = Employee.objects.select_related("branch").order_by("branch__name", "full_name")
    if not user.sees_all_branches:
        employees = employees.filter(branch=user.branch)

    if request.method == "POST":
        if request.POST.get("action") == "payroll":
            for emp in employees:
                calculate_payroll(emp, year, month)
            messages.success(request, "Maosh hisoblandi.")
        else:
            emp = get_object_or_404(employees, pk=request.POST.get("employee"))
            day = _date.fromisoformat(request.POST.get("date"))
            status = request.POST.get("status")
            if status not in Timesheet.Status.values:
                raise ValidationError("Holat noto'g'ri")
            Timesheet.objects.update_or_create(employee=emp, date=day, defaults={
                "status": status, "hours": 8 if status == Timesheet.Status.WORKED else 0, "auto": False})
            messages.success(request, f"{emp}: {day:%d.%m} tabeli o'zgartirildi.")
        return redirect(f"{request.path}?oy={year}-{month:02d}")

    days = list(range(1, calendar.monthrange(year, month)[1] + 1))
    marks = {(t.employee_id, t.date.day): t.status for t in Timesheet.objects.filter(employee__in=employees, date__year=year, date__month=month)}
    short = {"worked": "+", "day_off": "·", "sick": "K", "absent": "X", "vacation": "T"}
    rows = [{"emp": e, "cells": [(d, marks.get((e.pk, d), ""), short.get(marks.get((e.pk, d), ""), "")) for d in days],
             "worked": sum(1 for d in days if marks.get((e.pk, d)) == "worked")} for e in employees]
    prev_m = (year - 1, 12) if month == 1 else (year, month - 1)
    next_m = (year + 1, 1) if month == 12 else (year, month + 1)
    return render(request, "web/timesheet.html", {
        "rows": rows, "days": days, "year": year, "month": month, "employees": employees,
        "statuses": Timesheet.Status.choices,
        "payrolls": Payroll.objects.filter(employee__in=employees, month=_date(year, month, 1)).select_related("employee"),
        "prev": f"{prev_m[0]}-{prev_m[1]:02d}", "next": f"{next_m[0]}-{next_m[1]:02d}",
        "today": timezone.localdate().isoformat(),
    })


@login_required
def no_access(request):
    return render(request, "web/no_access.html")


def admin_redirect(request, rest=""):
    return redirect("settings")
