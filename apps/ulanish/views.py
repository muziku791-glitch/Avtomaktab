"""Sozlamalar → Claude ulanishi: holat, manzil, berilgan ruxsatlar va jurnal."""

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect, render

from .models import CallLog, Connection
from .oauth import may_connect, mcp_url


@login_required
def status(request):
    user = request.user
    if not (user.can("settings") or user.can("accounting")):
        raise PermissionDenied
    mine = Connection.objects.select_related("user") if user.can("settings") else Connection.objects.filter(user=user).select_related("user")
    if request.method == "POST":
        n, _ = mine.filter(pk=request.POST.get("pk") if str(request.POST.get("pk", "")).isdigit() else 0).delete()
        messages.success(request, "Ulanish uzildi." if n else "Ulanish topilmadi.")
        return redirect("claude-status")
    logs = CallLog.objects.select_related("user") if user.can("settings") else CallLog.objects.filter(user=user).select_related("user")
    return render(request, "ulanish/status.html", {"on": settings.CLAUDE_ULANISH, "url": mcp_url(request), "rows": mine,
                                                    "logs": logs[:50], "may": may_connect(user)})
