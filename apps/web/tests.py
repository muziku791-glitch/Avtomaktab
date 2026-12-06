from datetime import date
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import Branch, Role, User
from apps.finance.models import CashAccount, CashTransfer, ExpenseRequest
from apps.finance.services import get_account
from apps.students.models import Category, Enrollment, Group


class WebFlowTests(TestCase):
    """Brauzerdagi asosiy yo'l: qabul → to'lov → topshirish → qabul qildim → xarajat."""

    def setUp(self):
        self.central = Branch.objects.create(name="Markaziy", is_central=True)
        self.b1 = Branch.objects.create(name="Filial 1")
        self.b2 = Branch.objects.create(name="Filial 2")
        mk = lambda u, role, br: User.objects.create_user(u, password="parol123", role=role, branch=br)  # noqa: E731
        self.director = mk("dir", Role.default("director"), self.central)
        self.cc = mk("cc", Role.default("central_cashier"), self.central)
        self.k1 = mk("k1", Role.default("branch_cashier"), self.b1)
        self.k2 = mk("k2", Role.default("branch_cashier"), self.b2)
        cat = Category.objects.create(code="B")
        self.g101 = Group.objects.create(number="101", branch=self.b1, category=cat, start_date=date(2026, 12, 10), price=4_000_000)

    def login(self, user):
        self.client.force_login(user)

    def test_pages_render_for_every_role(self):
        matrix = {
            self.director: ("dashboard", "students", "cash", "expenses", "settings", "timesheet", "imports"),
            self.cc: ("dashboard", "students", "enroll", "cash", "expenses"),
            self.k1: ("students", "enroll", "cash", "expenses"),
        }
        for u, names in matrix.items():
            self.login(u)
            for name in names:
                self.assertEqual(self.client.get(reverse(name)).status_code, 200, (u, name))
        self.login(self.k1)
        for name in ("settings", "timesheet", "imports"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 403, name)
        self.assertRedirects(self.client.get(reverse("dashboard")), reverse("students"))

    def test_login_required(self):
        r = self.client.get(reverse("dashboard"))
        self.assertEqual(r.status_code, 302)
        self.assertIn(reverse("login"), r["Location"])

    def test_full_money_flow_through_web(self):
        self.login(self.k1)
        r = self.client.post(reverse("enroll"), {
            "last_name": "Aliyev", "first_name": "Vali", "group": self.g101.pk,
            "first_payment": "2000000", "method": "cash", "discount": "0",
        })
        e = Enrollment.objects.get(student__last_name="Aliyev")
        self.assertRedirects(r, reverse("enrollment", args=[e.pk]))
        self.assertEqual(e.debt, Decimal(2_000_000))
        self.assertEqual(get_account(self.b1, CashAccount.Kind.BRANCH_INCOME).balance, Decimal(2_000_000))

        self.client.post(reverse("cash"), {"amount": "2000000", "courier": "Akmal"})
        t = CashTransfer.objects.get()
        self.assertEqual(t.status, CashTransfer.Status.IN_TRANSIT)

        self.login(self.cc)
        self.client.post(reverse("transfer-action", args=[t.pk]), {"action": "accept"})
        self.assertEqual(get_account(self.central, CashAccount.Kind.CENTRAL_CASH).balance, Decimal(2_000_000))

        self.login(self.k1)
        self.client.post(reverse("expenses"), {"action": "request", "req-amount": "300000", "req-purpose": "Yoqilg'i"})
        req = ExpenseRequest.objects.get()
        self.login(self.director)
        self.client.post(reverse("expense-action", args=[req.pk]), {"action": "approve"})
        self.login(self.cc)
        self.client.post(reverse("expense-action", args=[req.pk]), {"action": "fund"})
        req.refresh_from_db()
        self.assertEqual(req.status, ExpenseRequest.Status.FUNDED)

    def test_card_payment_needs_attachment(self):
        self.login(self.k1)
        r = self.client.post(reverse("enroll"), {
            "last_name": "Karimov", "first_name": "Ali", "group": self.g101.pk,
            "first_payment": "1000000", "method": "terminal", "discount": "0",
        })
        self.assertEqual(r.status_code, 200)
        self.assertFalse(Enrollment.objects.exists())

    def test_other_branch_cannot_open_enrollment(self):
        self.login(self.k1)
        self.client.post(reverse("enroll"), {"last_name": "A", "first_name": "B", "group": self.g101.pk, "method": "cash", "discount": "0"})
        e = Enrollment.objects.get()
        self.login(self.k2)
        self.assertEqual(self.client.get(reverse("enrollment", args=[e.pk])).status_code, 403)

    def test_branch_cashier_cannot_approve_expense(self):
        req = ExpenseRequest.objects.create(branch=self.b1, amount=100, purpose="x", requested_by=self.k1)
        self.login(self.k1)
        self.client.post(reverse("expense-action", args=[req.pk]), {"action": "approve"})
        req.refresh_from_db()
        self.assertEqual(req.status, ExpenseRequest.Status.PENDING)

    def test_next_redirect_is_not_open(self):
        req = ExpenseRequest.objects.create(branch=self.b1, amount=100, purpose="x", requested_by=self.k1)
        self.login(self.director)
        r = self.client.post(reverse("expense-action", args=[req.pk]), {"action": "approve", "next": "https://evil.example/"})
        self.assertEqual(r["Location"], reverse("expenses"))


class SettingsTests(TestCase):
    def setUp(self):
        self.central = Branch.objects.create(name="Markaziy", is_central=True)
        self.b1 = Branch.objects.create(name="Filial 1")
        self.director = User.objects.create_user("dir", password="parol123", role=Role.default("director"), branch=self.central)
        self.client.force_login(self.director)

    def test_admin_url_goes_to_in_app_settings(self):
        self.assertRedirects(self.client.get("/admin/"), reverse("settings"), fetch_redirect_response=False)
        self.assertRedirects(self.client.get("/admin/accounts/user/"), reverse("settings"), fetch_redirect_response=False)

    def test_every_section_lists_and_opens_form(self):
        from apps.web.settings_views import SECTIONS
        for slug in SECTIONS:
            self.assertEqual(self.client.get(reverse("settings-section", args=[slug])).status_code, 200, slug)
            self.assertEqual(self.client.get(reverse("settings-add", args=[slug])).status_code, 200, slug)

    def test_new_role_and_user_get_exact_rights(self):
        r = self.client.post(reverse("settings-add", args=["rollar"]), {"name": "Filial administratori", "can_payments": "on"})
        self.assertRedirects(r, reverse("settings-section", args=["rollar"]))
        role = Role.objects.get(name="Filial administratori")
        r = self.client.post(reverse("settings-add", args=["foydalanuvchilar"]), {
            "username": "admin1", "last_name": "Karimova", "first_name": "Nilufar", "phone": "+998901112233",
            "role": role.pk, "branch": self.b1.pk, "is_active": "on", "password": "kuchliparol1",
        })
        self.assertRedirects(r, reverse("settings-section", args=["foydalanuvchilar"]))
        u = User.objects.get(username="admin1")
        self.assertTrue(u.check_password("kuchliparol1"))
        self.assertTrue(u.can("payments"))
        self.assertFalse(u.can("branch_cash"))
        self.client.force_login(u)
        self.assertEqual(self.client.get(reverse("enroll")).status_code, 200)
        self.assertEqual(self.client.get(reverse("cash")).status_code, 403)

    def test_password_kept_when_blank_on_edit(self):
        u = User.objects.create_user("k", password="eskiparol1", role=Role.default("branch_cashier"), branch=self.b1)
        self.client.post(reverse("settings-edit", args=["foydalanuvchilar", u.pk]), {
            "username": "k", "role": u.role_id, "branch": self.b1.pk, "is_active": "on", "password": ""})
        u.refresh_from_db()
        self.assertTrue(u.check_password("eskiparol1"))

    def test_cannot_lock_yourself_out(self):
        r = self.client.post(reverse("settings-edit", args=["foydalanuvchilar", self.director.pk]), {
            "username": "dir", "role": Role.default("branch_cashier").pk, "branch": self.central.pk, "password": ""})
        self.assertEqual(r.status_code, 200)
        self.director.refresh_from_db()
        self.assertTrue(self.director.is_active)
        self.assertEqual(self.director.role.code, "director")

    def test_role_with_users_cannot_be_deleted(self):
        role = Role.default("director")
        self.client.post(reverse("settings-delete", args=["rollar", role.pk]))
        self.assertTrue(Role.objects.filter(pk=role.pk).exists())

    def test_timesheet_edit_and_payroll(self):
        from apps.staff.models import Employee, Payroll, Timesheet
        emp = Employee.objects.create(full_name="Ustoz A", branch=self.b1, hired_on=date(2026, 12, 1), rate=3_000_000)
        r = self.client.post(reverse("timesheet") + "?oy=2026-12", {"employee": emp.pk, "date": "2026-12-03", "status": "sick"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Timesheet.objects.get(employee=emp, date=date(2026, 12, 3)).status, "sick")
        self.client.post(reverse("timesheet") + "?oy=2026-12", {"action": "payroll"})
        self.assertTrue(Payroll.objects.filter(employee=emp).exists())


class FirstRunTests(TestCase):
    def test_first_visit_creates_director_and_logs_in(self):
        self.assertRedirects(self.client.get(reverse("login")), reverse("first-run"))
        r = self.client.post(reverse("first-run"), {"last_name": "Aliyev", "first_name": "Rahbar", "username": "rahbar",
                                                     "password": "juda-kuchli-1", "central_name": "Markaziy ofis"})
        self.assertRedirects(r, reverse("settings"))
        u = User.objects.get(username="rahbar")
        self.assertTrue(u.can("settings") and u.can("approve"))
        self.assertTrue(Branch.objects.get(is_central=True))
        # ikkinchi marta ochilmaydi
        self.client.logout()
        self.assertEqual(self.client.get(reverse("first-run")).status_code, 302)
        self.assertEqual(self.client.get(reverse("login")).status_code, 200)
