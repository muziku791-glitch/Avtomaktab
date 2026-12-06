from apps.finance.models import CashAccount


def sidebar(request):
    user = getattr(request, "user", None)
    if not user or not user.is_authenticated:
        return {}
    accounts = CashAccount.objects.filter(kind=CashAccount.Kind.BRANCH_INCOME).select_related("branch").order_by("branch__name")
    if not user.sees_all_branches:
        accounts = accounts.filter(branch=user.branch)
    return {"side_balances": [{"name": a.branch.name, "balance": a.balance} for a in accounts]}
