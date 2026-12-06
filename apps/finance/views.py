from rest_framework.decorators import api_view
from rest_framework.response import Response

from .reports import dashboard, group_debts


def _branch_scope(user):
    return None if user.sees_all_branches else user.branch


@api_view(["GET"])
def dashboard_view(request):
    return Response(dashboard(_branch_scope(request.user)))


@api_view(["GET"])
def group_debts_view(request):
    return Response(group_debts(_branch_scope(request.user)))
