"""Excel shablonlari: admin sozlamalaridan yuklab olinadi, to'ldirilib qayta yuklanadi."""

from io import BytesIO

from openpyxl import Workbook

TEMPLATES = {
    "students": ["Familiya", "Ism", "Otasining ismi", "JSHSHIR", "Telefon", "Filial", "Guruh raqami",
                 "Shartnoma raqami", "Shartnoma narxi", "Chegirma", "Shu kungacha to'langan", "Shartnoma sanasi (YYYY-MM-DD)",
                 "Pasport", "Tug'ilgan sana (YYYY-MM-DD)"],
    "groups": ["Filial", "Guruh raqami", "Toifa", "Boshlanish sanasi (YYYY-MM-DD)", "Narx", "Ustoz"],
    "cash_balances": ["Filial", "Kassa turi (branch_income/branch_expense/central_cash/central_bank)", "Qoldiq", "Bank hisobi (nomi yoki raqami)"],
    "supplier_debts": ["Xizmatchi nomi", "Xizmat turi", "Telefon", "STIR", "Qarz summasi", "Sana (YYYY-MM-DD)"],
}

# Keyin qo'shilgan oxirgi ustunlar soni: ularsiz to'ldirilgan eski shablon ham qabul qilinadi.
OPTIONAL_TAIL = {"students": 2, "cash_balances": 1}


def build_template(kind: str) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = kind
    ws.append(TEMPLATES[kind])
    for col in ws.columns:
        ws.column_dimensions[col[0].column_letter].width = max(14, len(str(col[0].value)) + 2)
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()
