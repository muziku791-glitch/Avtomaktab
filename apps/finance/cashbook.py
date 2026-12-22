"""Kassa daftari: tanlangan kassa(lar) bo'yicha sana oralig'idagi kirim-chiqim, boshlang'ich va yakuniy qoldiq.

Excel, PDF va chop etish uchun bir xil ma'lumotdan foydalaniladi.
"""

import io
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.db.models import Sum
from django.utils import timezone

from .models import CashAccount, CashTransfer, Expense, ExternalSchoolPayment, LedgerEntry, Payment, Refund


@dataclass
class Book:
    accounts: list
    date_from: date
    date_to: date
    category: object = None
    opening: Decimal = Decimal(0)
    rows: list = field(default_factory=list)
    total_in: Decimal = Decimal(0)
    total_out: Decimal = Decimal(0)

    @property
    def closing(self):
        return self.opening + self.total_in - self.total_out

    @property
    def title(self):
        names = ", ".join(f"{a.branch} — {a.get_kind_display()}" if a.kind != CashAccount.Kind.CENTRAL_BANK else str(a)
                          for a in self.accounts)
        return f"Kassa daftari: {names}"

    @property
    def period(self):
        return f"{self.date_from:%d.%m.%Y} — {self.date_to:%d.%m.%Y}"


def _bounds(d_from, d_to):
    tz = timezone.get_current_timezone()
    return (timezone.make_aware(datetime.combine(d_from, time.min), tz),
            timezone.make_aware(datetime.combine(d_to + timedelta(days=1), time.min), tz))


def _describe(entries):
    """Har bir yozuv uchun tushunarli izoh: kimdan, nima uchun."""
    ids = {}
    for e in entries:
        ids.setdefault(e.doc_type, set()).add(e.doc_id)
    payments = {p.pk: p for p in Payment.objects.filter(pk__in=ids.get("payment", ())).select_related("enrollment__student", "enrollment__group")}
    expenses = {x.pk: x for x in Expense.objects.filter(pk__in=ids.get("expense", ())).select_related("category", "supplier")}
    transfers = {t.pk: t for t in CashTransfer.objects.filter(pk__in=ids.get("cashtransfer", ())).select_related("from_account__branch", "to_account__branch")}
    refunds = {r.pk: r for r in Refund.objects.filter(pk__in=ids.get("refund", ())).select_related("enrollment__student")}
    schools = {s.pk: s for s in ExternalSchoolPayment.objects.filter(pk__in=ids.get("externalschoolpayment", ())).select_related("school")}
    out = {}
    for e in entries:
        kind, text = "", e.comment
        if e.doc_type == "payment" and e.doc_id in payments:
            p = payments[e.doc_id]
            kind, text = "O'quvchi to'lovi", f"{p.enrollment.student}, {p.enrollment.group.number}-guruh ({p.get_method_display()})"
        elif e.doc_type == "expense" and e.doc_id in expenses:
            x = expenses[e.doc_id]
            kind = x.category.name if x.category else "Xarajat"
            text = " · ".join(v for v in (x.comment, x.supplier.name if x.supplier else "") if v) or "Xarajat"
        elif e.doc_type == "cashtransfer" and e.doc_id in transfers:
            t = transfers[e.doc_id]
            dest = t.to_account if t.to_account.kind == CashAccount.Kind.CENTRAL_BANK else t.to_account.branch
            text = f"{t.from_account.branch} → {dest}" + (f". {t.comment}" if t.comment else "")
            if e.amount > 0 and e.account_id == t.from_account_id:
                text += " (rad etildi, pul qaytdi)" if t.status == CashTransfer.Status.REJECTED else " (tasdiqlanguncha kassada)"
            kind = t.get_kind_display()
        elif e.doc_type == "refund" and e.doc_id in refunds:
            kind, text = "Pul qaytarish", str(refunds[e.doc_id].enrollment.student)
        elif e.doc_type == "externalschoolpayment" and e.doc_id in schools:
            kind, text = "Tashqi avtomaktab", str(schools[e.doc_id].school)
        out[e.pk] = (kind, text)
    return out


def build(accounts, date_from, date_to, category=None) -> Book:
    book = Book(accounts=list(accounts), date_from=date_from, date_to=date_to, category=category)
    start, end = _bounds(date_from, date_to)
    base = LedgerEntry.objects.filter(account__in=book.accounts)
    if category is not None:
        exp_ids = Expense.objects.filter(account__in=book.accounts, category=category).values_list("pk", flat=True)
        base = base.filter(doc_type="expense", doc_id__in=list(exp_ids))
    book.opening = Decimal(base.filter(created_at__lt=start).aggregate(s=Sum("amount"))["s"] or 0)
    entries = list(base.filter(created_at__gte=start, created_at__lt=end).select_related("account__branch", "created_by").order_by("created_at", "id"))
    desc = _describe(entries)
    balance = book.opening
    for e in entries:
        balance += e.amount
        kind, text = desc[e.pk]
        book.rows.append({
            "at": timezone.localtime(e.created_at), "account": e.account, "kind": kind, "text": text,
            "income": e.amount if e.amount > 0 else None, "expense": -e.amount if e.amount < 0 else None,
            "balance": balance, "user": e.created_by,
        })
        if e.amount > 0:
            book.total_in += e.amount
        else:
            book.total_out -= e.amount
    return book


def _m(v):
    return "" if v is None else f"{int(v):,}".replace(",", " ")


def to_xlsx(book: Book) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font

    wb = Workbook()
    ws = wb.active
    ws.title = "Kassa daftari"
    ws.append([book.title])
    ws.append([f"Davr: {book.period}" + (f" · Xarajat turi: {book.category}" if book.category else "")])
    ws.append([])
    ws.append(["Sana", "Kassa", "Turi", "Izoh", "Kirim", "Chiqim", "Qoldiq", "Kim yozdi"])
    ws.append(["", "", "", "Boshlang'ich qoldiq", None, None, float(book.opening), ""])
    for r in book.rows:
        ws.append([r["at"].strftime("%d.%m.%Y %H:%M"), str(r["account"]), r["kind"], r["text"],
                   float(r["income"]) if r["income"] else None, float(r["expense"]) if r["expense"] else None,
                   float(r["balance"]), str(r["user"])])
    ws.append(["", "", "", "Jami / yakuniy qoldiq", float(book.total_in), float(book.total_out), float(book.closing), ""])
    for cell in ws[1] + ws[4] + ws[ws.max_row]:
        cell.font = Font(bold=True)
    for row in ws.iter_rows(min_row=5, min_col=5, max_col=7):
        for cell in row:
            cell.number_format = "# ##0"
            cell.alignment = Alignment(horizontal="right")
    for col, width in zip("ABCDEFGH", (17, 30, 24, 48, 14, 14, 15, 20)):
        ws.column_dimensions[col].width = width
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _pdf_text(text: str) -> str:
    # Vera shriftida o'zbekcha ʻ ʼ belgilar yo'q: oddiy apostrofga almashtiramiz.
    return str(text).translate(str.maketrans({"ʻ": "'", "ʼ": "'", "‘": "'", "’": "'", "—": "-", "→": "->"}))


def to_pdf(book: Book) -> bytes:
    import os

    import reportlab
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    fonts = os.path.join(os.path.dirname(reportlab.__file__), "fonts")
    if "Vera" not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont("Vera", os.path.join(fonts, "Vera.ttf")))
        pdfmetrics.registerFont(TTFont("VeraBd", os.path.join(fonts, "VeraBd.ttf")))
    small = ParagraphStyle("s", fontName="Vera", fontSize=7.5, leading=9)
    head = ParagraphStyle("h", fontName="VeraBd", fontSize=13, leading=16)
    sub = ParagraphStyle("p", fontName="Vera", fontSize=9, leading=12)

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=12 * mm, rightMargin=12 * mm, topMargin=12 * mm, bottomMargin=12 * mm,
                            title="Kassa daftari")
    data = [["Sana", "Kassa", "Turi", "Izoh", "Kirim", "Chiqim", "Qoldiq"],
            ["", "", "", "Boshlang'ich qoldiq", "", "", _m(book.opening)]]
    for r in book.rows:
        data.append([r["at"].strftime("%d.%m.%Y %H:%M"), Paragraph(_pdf_text(r["account"]), small), Paragraph(_pdf_text(r["kind"]), small),
                     Paragraph(_pdf_text(r["text"]), small), _m(r["income"]), _m(r["expense"]), _m(r["balance"])])
    data.append(["", "", "", "Jami / yakuniy qoldiq", _m(book.total_in), _m(book.total_out), _m(book.closing)])
    table = Table(data, colWidths=[30 * mm, 44 * mm, 35 * mm, 93 * mm, 25 * mm, 25 * mm, 25 * mm], repeatRows=1)
    table.setStyle(TableStyle([
        ("FONT", (0, 0), (-1, -1), "Vera", 8),
        ("FONT", (0, 0), (-1, 0), "VeraBd", 8), ("FONT", (0, -1), (-1, -1), "VeraBd", 8),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#13294b")), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("ALIGN", (4, 0), (-1, -1), "RIGHT"), ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#c9d1dc")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -2), [colors.white, colors.HexColor("#f4f6f9")]),
    ]))
    story = [Paragraph(_pdf_text(book.title), head),
             Paragraph(_pdf_text(f"Davr: {book.period}" + (f" · Xarajat turi: {book.category}" if book.category else "")), sub),
             Spacer(1, 6 * mm), table]
    doc.build(story)
    return buf.getvalue()
