from datetime import date
from decimal import Decimal
from io import BytesIO

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from openpyxl import Workbook, load_workbook

from apps.accounts.models import Branch, Role, User
from apps.finance.models import CashAccount, Supplier
from apps.students.models import Enrollment, Group

from .importer import run_import
from .models import ImportJob
from .templates_xlsx import TEMPLATES, build_template


def xlsx(kind, rows):
    wb = Workbook()
    ws = wb.active
    ws.append(TEMPLATES[kind])
    for r in rows:
        ws.append(r)
    buf = BytesIO()
    wb.save(buf)
    return SimpleUploadedFile(f"{kind}.xlsx", buf.getvalue())


class ImportTests(TestCase):
    def setUp(self):
        self.central = Branch.objects.create(name="Markaziy", is_central=True)
        self.b1 = Branch.objects.create(name="Filial 1")
        self.admin = User.objects.create_user("acc", password="x", role=Role.default("accountant"), branch=self.central)

    def job(self, kind, rows):
        return run_import(ImportJob.objects.create(kind=kind, file=xlsx(kind, rows), created_by=self.admin))

    def test_template_has_headers(self):
        wb = load_workbook(BytesIO(build_template("students")))
        self.assertEqual([c.value for c in next(wb.active.iter_rows(max_row=1))], TEMPLATES["students"])

    def test_groups_then_students_with_opening_debt(self):
        j = self.job("groups", [["Filial 1", 101, "B", "2026-12-10", 4000000, None]])
        self.assertEqual(j.status, ImportJob.Status.DONE, j.errors)
        j = self.job("students", [["Aliyev", "Vali", "", "", "+998901234567", "Filial 1", "101", "S-1", 4000000, 0, 2000000, "06.12.2026"]])
        self.assertEqual(j.status, ImportJob.Status.DONE, j.errors)
        e = Enrollment.objects.get()
        self.assertEqual(e.debt, Decimal(2_000_000))
        self.assertEqual(e.date, date(2026, 12, 6))

    def test_imported_students_skip_review_and_get_documents(self):
        self.job("groups", [["Filial 1", 101, "B", "2026-12-10", 4000000, None]])
        row = ["Aliyev", "Vali", "", 31234567890123, "", "Filial 1", "101", "S-1", 4000000, 0, 2000000, "06.12.2026", "AA1234567", "01.02.2000"]
        j = self.job("students", [row])
        self.assertEqual(j.status, ImportJob.Status.DONE, j.errors)
        e = Enrollment.objects.get()
        self.assertEqual(e.review_status, "approved")
        self.assertEqual((e.student.pinfl, e.student.passport, e.student.birth_date), ("31234567890123", "AA1234567", date(2000, 2, 1)))
        self.assertEqual(self.job("students", [row[:3] + ["123"] + row[4:]]).status, ImportJob.Status.FAILED)

    def test_old_student_template_still_accepted(self):
        self.job("groups", [["Filial 1", 101, "B", "2026-12-10", 4000000, None]])
        wb = Workbook()
        wb.active.append(TEMPLATES["students"][:12])
        wb.active.append(["Aliyev", "Vali", "", "", "", "Filial 1", "101", "S-1", 4000000, 0, 0, ""])
        buf = BytesIO()
        wb.save(buf)
        j = run_import(ImportJob.objects.create(kind="students", file=SimpleUploadedFile("x.xlsx", buf.getvalue()), created_by=self.admin))
        self.assertEqual(j.status, ImportJob.Status.DONE, j.errors)

    def test_bank_balances_with_several_accounts(self):
        a, b = (CashAccount.objects.create(branch=self.central, kind="central_bank", name=n, account_number=x) for n, x in (("Asosiy", "2020 1"), ("Ikkinchi", "2020 2")))
        self.assertEqual(self.job("cash_balances", [["Markaziy", "central_bank", 5]]).status, ImportJob.Status.FAILED)
        j = self.job("cash_balances", [["Markaziy", "central_bank", 5, "asosiy"], ["Markaziy", "central_bank", 7, "20202"]])
        self.assertEqual(j.status, ImportJob.Status.DONE, j.errors)
        self.assertEqual((a.balance, b.balance), (5, 7))

    def test_any_error_writes_nothing(self):
        Group.objects.create(number="101", branch=self.b1, category_id=None or self._cat(), start_date=date(2026, 12, 10), price=1)
        j = self.job("students", [
            ["Aliyev", "Vali", "", "", "", "Filial 1", "101", "", 100, 0, 0, ""],
            ["Karimov", "", "", "", "", "Filial 9", "999", "", "abc", 0, 0, ""],
        ])
        self.assertEqual(j.status, ImportJob.Status.FAILED)
        self.assertEqual(Enrollment.objects.count(), 0)
        self.assertTrue(any("3-qator" in e for e in j.errors))

    def _cat(self):
        from apps.students.models import Category
        return Category.objects.create(code="B").pk

    def test_cash_balances_and_supplier_debts(self):
        j = self.job("cash_balances", [["Filial 1", "branch_income", 1500000], ["Markaziy", "Markaziy kassa", 7000000]])
        self.assertEqual(j.status, ImportJob.Status.DONE, j.errors)
        self.assertEqual(CashAccount.objects.get(branch=self.b1, kind="branch_income").balance, Decimal(1_500_000))
        again = self.job("cash_balances", [["Filial 1", "branch_income", 1]])
        self.assertEqual(again.status, ImportJob.Status.FAILED)
        j = self.job("supplier_debts", [["Yoqilg'i shoxobchasi", "Yoqilg'i", "", "", 4200000, "2026-11-20"]])
        self.assertEqual(j.status, ImportJob.Status.DONE, j.errors)
        self.assertEqual(Supplier.objects.get().debt, Decimal(4_200_000))

    def test_wrong_headers_rejected(self):
        wb = Workbook()
        wb.active.append(["boshqa", "ustun"])
        buf = BytesIO()
        wb.save(buf)
        j = run_import(ImportJob.objects.create(kind="groups", file=SimpleUploadedFile("x.xlsx", buf.getvalue()), created_by=self.admin))
        self.assertEqual(j.status, ImportJob.Status.FAILED)

    def test_web_page_permissions(self):
        cashier = User.objects.create_user("k", password="x", role=Role.default("branch_cashier"), branch=self.b1)
        self.client.force_login(cashier)
        self.assertEqual(self.client.get(reverse("imports")).status_code, 403)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse("imports")).status_code, 200)
        r = self.client.get(reverse("import-template", args=["groups"]))
        self.assertEqual(r.status_code, 200)
        r = self.client.post(reverse("imports"), {"kind": "groups", "file": xlsx("groups", [["Filial 1", 101, "B", "2026-12-10", 4000000, None]])})
        self.assertEqual(Group.objects.count(), 1)
