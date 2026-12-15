from apps.accounts.models import CAPABILITIES, DemoDataset
from apps.finance.models import CashAccount


def sidebar(request):
    user = getattr(request, "user", None)
    if not user or not user.is_authenticated:
        return {}
    can = {c: user.can(c) for c, _ in CAPABILITIES}
    accounts = CashAccount.objects.filter(kind=CashAccount.Kind.BRANCH_INCOME).select_related("branch").order_by("branch__name")
    if not user.sees_all_branches:
        accounts = accounts.filter(branch=user.branch)
    show_balances = can["reports"] or can["central_cash"] or can["branch_cash"]
    extra = {}
    if can.get("accounting"):
        from apps.web.accounting import accounting_counts
        c = accounting_counts()
        extra = {"acc_badge": c["students"] + c["spends"] + c["requests"] + c["refunds"] + c["transfers"] + c["bank_payments"],
                 "mygov_red": c["mygov_red"]}
    return {
        **extra,
        "can": can,
        "demo_mode": DemoDataset.objects.exists(),
        "side_balances": [{"name": a.branch.name, "balance": a.balance} for a in accounts] if show_balances else [],
    }
