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
        self.director = mk("dir", Role.DIRECTOR, self.central)
        self.cc = mk("cc", Role.CENTRAL_CASHIER, self.central)
        self.k1 = mk("k1", Role.BRANCH_CASHIER, self.b1)
        self.k2 = mk("k2", Role.BRANCH_CASHIER, self.b2)
        cat = Category.objects.create(code="B")
        self.g101 = Group.objects.create(number="101", branch=self.b1, category=cat, start_date=date(2026, 12, 10), price=4_000_000)

    def login(self, user):
        self.client.force_login(user)

    def test_pages_render_for_every_role(self):
        for u in (self.director, self.cc, self.k1):
            self.login(u)
            for name in ("dashboard", "students", "enroll", "cash", "expenses"):
                self.assertEqual(self.client.get(reverse(name)).status_code, 200, (u, name))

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
