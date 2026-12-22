"""Direktor paneli uchun hisobotlar."""

from decimal import Decimal

from django.db.models import Sum

from apps.students.models import Enrollment, Group

from .models import CashAccount, CashTransfer, ExpenseRequest, Payment, Refund, Supplier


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
            "group": g.number, "group_id": g.pk, "branch": g.branch.name, "category": g.category.code,
            "start_date": g.start_date, "students": len(enrollments),
            "contract_total": total, "paid": total - debt, "debt": debt,
        })
    return sorted(rows, key=lambda r: r["debt"], reverse=True)


def dashboard(branch=None):
    accounts = CashAccount.objects.select_related("branch")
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
