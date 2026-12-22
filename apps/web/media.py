"""Yuklangan fayllar (chek, shartnoma, MyGov PDF): faqat tizimga kirgan va huquqi bor xodimga beriladi."""

import mimetypes

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, SuspiciousFileOperation
from django.core.files.storage import default_storage
from django.http import FileResponse, Http404

from apps.finance.models import Expense, PaymentAttachment
from apps.imports.models import ImportJob
from apps.students.models import Enrollment, MyGovUpload

# Brauzerda ochiladiganlar; qolgani (masalan .html, .svg) faqat yuklab olinadi.
INLINE = {"application/pdf", "image/jpeg", "image/png", "image/gif", "image/webp"}


def _allowed(user, path) -> bool:
    """Fayl qaysi yozuvga tegishli bo'lsa, o'sha yozuvni ko'ra oladigan xodimga ruxsat. Yozuvi yo'q fayl berilmaydi."""
    def branch_ok(branch_id, *caps):
        return any(user.can(c) for c in caps) and (user.sees_all_branches or (user.branch_id is not None and user.branch_id == branch_id))

    # Guruhdan o'tkazilganda bitta shartnoma fayli ikkala yozuvda turadi: birortasiga ruxsat bo'lsa yetarli.
    contracts = list(Enrollment.objects.filter(contract_file=path).select_related("group"))
    if contracts:
        return any(branch_ok(e.group.branch_id, "payments", "reports", "accounting") for e in contracts)
    a = PaymentAttachment.objects.filter(file=path).select_related("payment__enrollment__group").first()
    if a:
        return branch_ok(a.payment.enrollment.group.branch_id, "payments", "reports", "accounting", "central_cash")
    x = Expense.objects.filter(receipt=path).select_related("account").first()
    if x:
        return branch_ok(x.account.branch_id, "branch_cash", "central_cash", "approve", "reports", "accounting")
    if MyGovUpload.objects.filter(file=path).exists():
        return user.can("accounting")
    if ImportJob.objects.filter(file=path).exists():
        return user.can("import_data")
    raise Http404


@login_required
def media_file(request, path):
    if not _allowed(request.user, path):
        raise PermissionDenied
    try:
        f = default_storage.open(path, "rb")
    except (FileNotFoundError, IsADirectoryError, SuspiciousFileOperation):
        raise Http404
    ctype = mimetypes.guess_type(path)[0] or "application/octet-stream"
    resp = FileResponse(f, content_type=ctype, as_attachment=ctype not in INLINE, filename=path.rsplit("/", 1)[-1])
    resp["X-Content-Type-Options"] = "nosniff"
    resp["Cache-Control"] = "private, no-store"
    return resp
