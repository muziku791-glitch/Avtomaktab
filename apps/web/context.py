from django.urls import reverse

from apps.accounts.models import CAPABILITIES, DemoDataset
from apps.finance.models import CashTransfer, ExpenseRequest, Payment, Refund
from apps.students.models import Enrollment


def sidebar(request):
    user = getattr(request, "user", None)
    if not user or not user.is_authenticated:
        return {}
    can = {c: user.can(c) for c, _ in CAPABILITIES}
    extra = {}
    if can.get("accounting"):
        from apps.web.accounting import accounting_counts
        c = accounting_counts()
        extra = {"counts": c, "acc_badge": c["students"] + c["spends"] + c["requests"] + c["refunds"] + c["transfers"] + c["bank_payments"],
                 "mygov_red": c["mygov_red"]}
    from apps.web.views import home_url_name, only_central_cash
    place = "Markaziy kassa" if only_central_cash(user) else ("Barcha filiallar" if user.sees_all_branches else str(user.branch or "Imkon avtomaktabi"))
    counts = extra.pop("counts", None)
    return {
        **extra,
        "can": can, "place": place, "home_name": home_url_name(user),
        "notices": _notices(user, can, counts),
        "demo_mode": DemoDataset.objects.exists(),
    }


def _notices(user, can, counts):
    """Qo'ng'iroqcha: shu xodimdan javob kutayotgan ishlar."""
    out = []

    def add(count, text, url, fragment=""):
        if count:
            out.append({"count": count, "text": text, "url": reverse(url) + fragment})

    T = CashTransfer
    moving = T.objects.filter(status=T.Status.IN_TRANSIT)
    if counts:
        add(counts["students"], "Yangi o'quvchilarni tekshirish", "review-queue")
        add(counts["spends"], "Xarajatlarni tasdiqlash", "expenses")
        add(counts["requests"], "Filialning pul so'rovi", "expenses")
        add(counts["refunds"], "O'quvchiga pul qaytarish so'rovi", "accounting")
        add(counts["transfers"], "Kelgan pulni tasdiqlash", "cash")
        add(counts["mygov_red"], "MyGov'da bor, bizda yo'q o'quvchilar", "mygov", "?tab=red")
    elif can["central_cash"]:
        add(moving.filter(kind__in=[T.Kind.HANDOVER, T.Kind.RETURN, T.Kind.BANK_WITHDRAW]).count(), "Kelgan pulni qabul qilish", "central-home")
        add(ExpenseRequest.objects.filter(status=ExpenseRequest.Status.APPROVED).count(), "Filialga pul berish", "central-home")
        add(Refund.objects.filter(status=Refund.Status.APPROVED).count(), "O'quvchiga pul qaytarish", "central-home")
    if counts or can["central_cash"]:
        add(Payment.objects.filter(status=Payment.Status.PENDING).count(), "Karta va bank to'lovlarini tasdiqlash", "cash")
    if can["branch_cash"] and user.branch_id and not user.branch.is_central:
        add(moving.filter(to_account__branch=user.branch).count(), "Markazdan kelgan pulni qabul qilish", "branch-home")
        R = Enrollment.Review
        add(Enrollment.objects.filter(group__branch=user.branch, status=Enrollment.Status.ACTIVE, review_status__in=[R.HELD, R.REJECTED]).count(),
            "Buxgalter qaytargan o'quvchilar", "branch-home")
    return out
