"""Direktor paneli uchun hisobotlar."""

from datetime import datetime, time, timedelta
from decimal import Decimal

from django.db.models import Sum
from django.db.models.functions import Coalesce
from django.utils import timezone

from apps.accounts.models import Branch

from apps.students.models import Enrollment, Group

from .models import (
    CashAccount, CashTransfer, Expense, ExpenseRequest, ExternalSchoolPayment, LedgerEntry, Payment, Refund, Supplier,
)


def group_debts(branch=None):
    groups = Group.objects.select_related("branch", "category")
    if branch:
        groups = groups.filter(branch=branch)
    rows = []
    for g in groups:
        enrollments = [e for e in g.enrollments.filter(status__in=[Enrollment.Status.ACTIVE, Enrollment.Status.FINISHED])]
        total = sum((e.total_due for e in enrollments), Decimal(0))
        debt = sum((e.debt for e in enrollments), Decimal(0))
        rows.append({
            "group": g.number, "group_id": g.pk, "branch_id": g.branch_id, "branch": g.branch.name, "category": g.category.code,
            "start_date": g.start_date, "students": len(enrollments),
            "contract_total": total, "paid": total - debt, "debt": debt,
        })
    return sorted(rows, key=lambda r: r["debt"], reverse=True)


def period_summary(date_from, date_to, branch=None, debts=None):
    """Davr bo'yicha tushum, xarajat va foyda: pul jurnali asosida (pul haqiqatan kirgan yoki chiqqan kun).

    Tushum = tasdiqlangan o'quvchi to'lovlari + tashqi avtomaktab to'lovlari − qaytarilgan pul.
    Xarajat = bosh buxgalter tasdiqlagan xarajatlar. Kassalar orasidagi o'tkazmalar hisobga kirmaydi.
    """
    tz = timezone.get_current_timezone()
    start = timezone.make_aware(datetime.combine(date_from, time.min), tz)
    end = timezone.make_aware(datetime.combine(date_to + timedelta(days=1), time.min), tz)

    def docs(model):
        ids = LedgerEntry.objects.filter(doc_type=model._meta.model_name, created_at__gte=start, created_at__lt=end).values("doc_id")
        return model.objects.filter(pk__in=ids)

    def by_branch(qs, branch_field, amount_field="amount"):
        return dict(qs.order_by().values_list(branch_field).annotate(s=Sum(amount_field)))

    income = by_branch(docs(Payment), "branch")
    refunds = by_branch(docs(Refund), "enrollment__group__branch", "approved_amount")
    expenses = by_branch(docs(Expense).annotate(b=Coalesce("for_branch", "account__branch")), "b")
    schools = docs(ExternalSchoolPayment).aggregate(s=Sum("amount"))["s"] or Decimal(0)
    new = {}
    for bid in Enrollment.objects.filter(date__gte=date_from, date__lte=date_to, transfer_in__isnull=True, is_opening=False).values_list("group__branch", flat=True):
        new[bid] = new.get(bid, 0) + 1
    debt = {}
    for r in group_debts(branch) if debts is None else debts:
        debt[r["branch_id"]] = debt.get(r["branch_id"], Decimal(0)) + r["debt"]

    rows = []
    for b in Branch.objects.filter(pk=branch.pk) if branch else Branch.objects.all():
        inc = income.get(b.pk, Decimal(0)) - refunds.get(b.pk, Decimal(0)) + (schools if b.is_central else 0)
        exp = expenses.get(b.pk, Decimal(0))
        row = {"branch": b, "income": inc, "expense": exp, "profit": inc - exp,
               "new_students": new.get(b.pk, 0), "debt": debt.get(b.pk, Decimal(0))}
        if b.is_active or inc or exp or row["debt"]:
            rows.append(row)
    rows.sort(key=lambda r: (r["branch"].is_central, -r["income"]))
    total = {k: sum((r[k] for r in rows), Decimal(0)) for k in ("income", "expense", "profit", "debt")}
    total["new_students"] = sum(r["new_students"] for r in rows)
    return {"rows": rows, "total": total}


def dashboard(branch=None):
    accounts = CashAccount.objects.select_related("branch").order_by("-branch__is_central", "branch__name", "-kind", "id")
    if branch:
        accounts = accounts.filter(branch=branch)
    in_transit = CashTransfer.objects.filter(status=CashTransfer.Status.IN_TRANSIT).aggregate(s=Sum("amount"))["s"] or 0
    debts = group_debts(branch)
    return {
        "accounts": [{"name": str(a), "kind": a.kind, "branch": a.branch.name, "balance": a.balance} for a in accounts],
        "in_transit": in_transit,
        "students_debt": sum((r["debt"] for r in debts), Decimal(0)),
        "suppliers_debt": sum((s.debt for s in Supplier.objects.all()), Decimal(0)),
        "pending": {
            "expense_requests": ExpenseRequest.objects.filter(status=ExpenseRequest.Status.PENDING).count(),
            "refunds": Refund.objects.filter(status=Refund.Status.PENDING).count(),
            "bank_payments": Payment.objects.filter(status=Payment.Status.PENDING).count(),
            "transfers": CashTransfer.objects.filter(status=CashTransfer.Status.IN_TRANSIT).count(),
        },
        "group_debts": debts,
    }
