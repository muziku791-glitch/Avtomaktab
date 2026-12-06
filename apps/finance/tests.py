from datetime import date
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase

from apps.accounts.models import Branch, Role, User
from apps.students.models import Category, Enrollment, Group, Student

from . import services as s
from .models import CashAccount, CashTransfer, Payment, PaymentMethod

D = Decimal


class MoneyFlowTests(TestCase):
    def setUp(self):
        self.central = Branch.objects.create(name="Markaziy", is_central=True)
        self.b1 = Branch.objects.create(name="Filial 1")
        self.b2 = Branch.objects.create(name="Filial 2")
        mk = lambda u, role, br: User.objects.create_user(u, password="x", role=role, branch=br)  # noqa: E731
        self.director = mk("dir", Role.default("director"), self.central)
        self.ccashier = mk("cc", Role.default("central_cashier"), self.central)
        self.cashier1 = mk("k1", Role.default("branch_cashier"), self.b1)
        self.cashier2 = mk("k2", Role.default("branch_cashier"), self.b2)
        cat = Category.objects.create(code="B", default_price=4_000_000)
        self.g101 = Group.objects.create(number="101", branch=self.b1, category=cat, start_date=date(2026, 12, 10), price=4_000_000)
        self.g102 = Group.objects.create(number="102", branch=self.b1, category=cat, start_date=date(2027, 1, 10), price=4_500_000)
        st = Student.objects.create(last_name="Aliyev", first_name="Vali")
        self.enr = Enrollment.objects.create(student=st, group=self.g101, price=4_000_000, date=date(2026, 12, 6), created_by=self.cashier1)

    def bal(self, branch, kind):
        return D(s.get_account(branch, kind).balance)

    def test_cash_payment_goes_to_branch_cash_and_reduces_debt(self):
        s.receive_payment(enrollment=self.enr, amount=2_000_000, method=PaymentMethod.CASH, user=self.cashier1)
        self.assertEqual(self.bal(self.b1, CashAccount.Kind.BRANCH_INCOME), D(2_000_000))
        self.assertEqual(self.enr.debt, D(2_000_000))

    def test_card_payment_waits_for_central_confirmation(self):
        p = s.receive_payment(enrollment=self.enr, amount=1_000_000, method=PaymentMethod.TERMINAL, user=self.cashier1)
        self.assertEqual(p.status, Payment.Status.PENDING)
        self.assertEqual(self.enr.debt, D(4_000_000))
        self.assertEqual(self.bal(self.b1, CashAccount.Kind.BRANCH_INCOME), 0)
        with self.assertRaises(PermissionDenied):
            s.confirm_bank_payment(payment=p, user=self.cashier1)
        s.confirm_bank_payment(payment=p, user=self.ccashier)
        self.assertEqual(self.enr.debt, D(3_000_000))
        self.assertEqual(self.bal(self.central, CashAccount.Kind.CENTRAL_BANK), D(1_000_000))

    def test_branch_cannot_spend_income_cash(self):
        s.receive_payment(enrollment=self.enr, amount=2_000_000, method=PaymentMethod.CASH, user=self.cashier1)
        acc = s.get_account(self.b1, CashAccount.Kind.BRANCH_INCOME)
        with self.assertRaises(ValidationError):
            s.record_expense(account=acc, amount=100, user=self.cashier1, date=date.today())

    def test_handover_is_in_transit_until_central_accepts(self):
        s.receive_payment(enrollment=self.enr, amount=2_000_000, method=PaymentMethod.CASH, user=self.cashier1)
        t = s.send_to_central(branch=self.b1, amount=2_000_000, user=self.cashier1)
        self.assertEqual(self.bal(self.b1, CashAccount.Kind.BRANCH_INCOME), 0)
        self.assertEqual(self.bal(self.central, CashAccount.Kind.CENTRAL_CASH), 0)
        self.assertEqual(t.status, CashTransfer.Status.IN_TRANSIT)
        s.accept_transfer(transfer=t, user=self.ccashier)
        self.assertEqual(self.bal(self.central, CashAccount.Kind.CENTRAL_CASH), D(2_000_000))

    def test_cannot_hand_over_more_than_balance_or_other_branch(self):
        with self.assertRaises(ValidationError):
            s.send_to_central(branch=self.b1, amount=1, user=self.cashier1)
        with self.assertRaises(PermissionDenied):
            s.send_to_central(branch=self.b1, amount=1, user=self.cashier2)

    def test_expense_needs_director_approval_then_branch_accepts(self):
        s.receive_payment(enrollment=self.enr, amount=2_000_000, method=PaymentMethod.CASH, user=self.cashier1)
        s.accept_transfer(transfer=s.send_to_central(branch=self.b1, amount=2_000_000, user=self.cashier1), user=self.ccashier)
        req = s.request_expense(branch=self.b1, amount=500_000, purpose="Yoqilg'i", user=self.cashier1)
        with self.assertRaises(ValidationError):
            s.fund_expense(request=req, user=self.ccashier)
        with self.assertRaises(PermissionDenied):
            s.decide_expense(request=req, user=self.ccashier, approve=True)
        s.decide_expense(request=req, user=self.director, approve=True)
        t = s.fund_expense(request=req, user=self.ccashier)
        with self.assertRaises(PermissionDenied):
            s.accept_transfer(transfer=t, user=self.cashier2)
        s.accept_transfer(transfer=t, user=self.cashier1)
        self.assertEqual(self.bal(self.b1, CashAccount.Kind.BRANCH_EXPENSE), D(500_000))
        self.assertEqual(self.bal(self.central, CashAccount.Kind.CENTRAL_CASH), D(1_500_000))
        s.record_expense(account=s.get_account(self.b1, CashAccount.Kind.BRANCH_EXPENSE), amount=300_000, user=self.cashier1, date=date.today())
        self.assertEqual(self.bal(self.b1, CashAccount.Kind.BRANCH_EXPENSE), D(200_000))

    def test_group_transfer_carries_paid_amount(self):
        s.receive_payment(enrollment=self.enr, amount=2_000_000, method=PaymentMethod.CASH, user=self.cashier1)
        new = s.transfer_to_group(enrollment=self.enr, new_group=self.g102, user=self.cashier1)
        self.enr.refresh_from_db()
        self.assertEqual(self.enr.debt, 0)
        self.assertEqual(new.debt, D(2_500_000))
        self.assertEqual(self.bal(self.b1, CashAccount.Kind.BRANCH_INCOME), D(2_000_000))

    def test_refund_requires_director_and_comes_from_central(self):
        s.receive_payment(enrollment=self.enr, amount=2_000_000, method=PaymentMethod.CASH, user=self.cashier1)
        s.accept_transfer(transfer=s.send_to_central(branch=self.b1, amount=2_000_000, user=self.cashier1), user=self.ccashier)
        r = s.request_refund(enrollment=self.enr, amount=1_500_000, reason="O'qishni tashladi", user=self.cashier1)
        cash = s.get_account(self.central, CashAccount.Kind.CENTRAL_CASH)
        with self.assertRaises(ValidationError):
            s.pay_refund(refund=r, account=cash, user=self.ccashier)
        s.decide_refund(refund=r, user=self.director, approve=True, approved_amount=1_200_000)
        s.pay_refund(refund=r, account=cash, user=self.ccashier)
        self.assertEqual(self.bal(self.central, CashAccount.Kind.CENTRAL_CASH), D(800_000))
        self.enr.refresh_from_db()
        self.assertEqual(self.enr.status, Enrollment.Status.CANCELLED)
