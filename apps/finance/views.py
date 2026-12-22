from django.core.exceptions import PermissionDenied
from rest_framework.decorators import api_view
from rest_framework.response import Response

from .reports import dashboard, group_debts


def _branch_scope(user):
    # Hisobotlar faqat "reports" huquqi borlarga; bitta filialga biriktirilgan xodim faqat o'z filialini ko'radi.
    if not user.can("reports") or not (user.sees_all_branches or user.branch_id):
        raise PermissionDenied
    return None if user.sees_all_branches else user.branch


@api_view(["GET"])
def dashboard_view(request):
    return Response(dashboard(_branch_scope(request.user)))


@api_view(["GET"])
def group_debts_view(request):
    return Response(group_debts(_branch_scope(request.user)))
