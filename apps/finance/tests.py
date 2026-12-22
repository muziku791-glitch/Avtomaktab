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
        self.buh = mk("buh", Role.default("accountant"), self.central)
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
        # Tasdiqlanguncha pul savdo kassasi qoldig'ida turadi, lekin band.
        acc = s.get_account(self.b1, CashAccount.Kind.BRANCH_INCOME)
        self.assertEqual(self.bal(self.b1, CashAccount.Kind.BRANCH_INCOME), D(2_000_000))
        self.assertEqual(s.available_balance(acc), 0)
        with self.assertRaises(ValidationError):
            s.send_to_central(branch=self.b1, amount=1, user=self.cashier1)
        self.assertEqual(self.bal(self.central, CashAccount.Kind.CENTRAL_CASH), 0)
        self.assertEqual(t.status, CashTransfer.Status.IN_TRANSIT)
        s.accept_transfer(transfer=t, user=self.ccashier)
        self.assertEqual(self.bal(self.b1, CashAccount.Kind.BRANCH_INCOME), 0)
        self.assertEqual(self.bal(self.central, CashAccount.Kind.CENTRAL_CASH), D(2_000_000))

    def test_cannot_hand_over_more_than_balance_or_other_branch(self):
        with self.assertRaises(ValidationError):
            s.send_to_central(branch=self.b1, amount=1, user=self.cashier1)
        with self.assertRaises(PermissionDenied):
            s.send_to_central(branch=self.b1, amount=1, user=self.cashier2)

    def test_expense_request_needs_accountant_approval_then_branch_accepts(self):
        s.receive_payment(enrollment=self.enr, amount=2_000_000, method=PaymentMethod.CASH, user=self.cashier1)
        s.accept_transfer(transfer=s.send_to_central(branch=self.b1, amount=2_000_000, user=self.cashier1), user=self.ccashier)
        req = s.request_expense(branch=self.b1, amount=500_000, purpose="Yoqilg'i", user=self.cashier1)
        with self.assertRaises(ValidationError):
            s.fund_expense(request=req, user=self.ccashier)
        with self.assertRaises(PermissionDenied):
            s.decide_expense(request=req, user=self.ccashier, approve=True)
        with self.assertRaises(PermissionDenied):
            s.decide_expense(request=req, user=self.director, approve=True)
        s.decide_expense(request=req, user=self.buh, approve=True)
        t = s.fund_expense(request=req, user=self.ccashier)
        with self.assertRaises(PermissionDenied):
            s.accept_transfer(transfer=t, user=self.cashier2)
        s.accept_transfer(transfer=t, user=self.cashier1)
        self.assertEqual(self.bal(self.b1, CashAccount.Kind.BRANCH_EXPENSE), D(500_000))
        self.assertEqual(self.bal(self.central, CashAccount.Kind.CENTRAL_CASH), D(1_500_000))
        x = s.record_expense(account=s.get_account(self.b1, CashAccount.Kind.BRANCH_EXPENSE), amount=300_000, user=self.cashier1, date=date.today())
        # Pul faqat buxgalter tasdig'idan keyin yechiladi.
        self.assertEqual(self.bal(self.b1, CashAccount.Kind.BRANCH_EXPENSE), D(500_000))
        s.decide_spend(expense=x, user=self.buh, approve=True)
        self.assertEqual(self.bal(self.b1, CashAccount.Kind.BRANCH_EXPENSE), D(200_000))

    def test_group_transfer_carries_paid_amount(self):
        s.receive_payment(enrollment=self.enr, amount=2_000_000, method=PaymentMethod.CASH, user=self.cashier1)
        new = s.transfer_to_group(enrollment=self.enr, new_group=self.g102, user=self.cashier1)
        self.enr.refresh_from_db()
        self.assertEqual(self.enr.debt, 0)
        self.assertEqual(new.debt, D(2_500_000))
        self.assertEqual(self.bal(self.b1, CashAccount.Kind.BRANCH_INCOME), D(2_000_000))

    def test_refund_requires_accountant_and_comes_from_central(self):
        s.receive_payment(enrollment=self.enr, amount=2_000_000, method=PaymentMethod.CASH, user=self.cashier1)
        s.accept_transfer(transfer=s.send_to_central(branch=self.b1, amount=2_000_000, user=self.cashier1), user=self.ccashier)
        r = s.request_refund(enrollment=self.enr, amount=1_500_000, reason="O'qishni tashladi", user=self.cashier1)
        cash = s.get_account(self.central, CashAccount.Kind.CENTRAL_CASH)
        with self.assertRaises(ValidationError):
            s.pay_refund(refund=r, account=cash, user=self.ccashier)
        s.decide_refund(refund=r, user=self.buh, approve=True, approved_amount=1_200_000)
        s.pay_refund(refund=r, account=cash, user=self.ccashier)
        self.assertEqual(self.bal(self.central, CashAccount.Kind.CENTRAL_CASH), D(800_000))
        self.enr.refresh_from_db()
        self.assertEqual(self.enr.status, Enrollment.Status.CANCELLED)


class NewRulesTests(TestCase):
    """2026-12-14 talablari: buxgalter tasdig'i, inkassatsiya, oylik xarajat puli, qaytarish, tashqi maktablar."""

    def setUp(self):
        self.central = Branch.objects.create(name="Markaziy", is_central=True)
        self.b1 = Branch.objects.create(name="Filial 1")
        mk = lambda u, role, br: User.objects.create_user(u, password="x", role=role, branch=br)  # noqa: E731
        self.director = mk("dir", Role.default("director"), self.central)
        self.buh = mk("buh", Role.default("accountant"), self.central)
        self.cc = mk("cc", Role.default("central_cashier"), self.central)
        self.m1 = mk("m1", Role.default("branch_manager"), self.b1)
        cat = Category.objects.create(code="B")
        g = Group.objects.create(number="101", branch=self.b1, category=cat, start_date=date(2026, 12, 10), price=4_000_000)
        self.st = Student.objects.create(last_name="Aliyev", first_name="Vali")
        self.enr = Enrollment.objects.create(student=self.st, group=g, price=4_000_000, date=date(2026, 12, 6), created_by=self.m1)
        s.receive_payment(enrollment=self.enr, amount=3_000_000, method=PaymentMethod.CASH, user=self.m1)

    def bal(self, branch, kind):
        return D(s.get_account(branch, kind).balance)

    def test_debt_drops_immediately_on_cash_payment(self):
        self.assertEqual(self.enr.debt, D(1_000_000))

    def test_collection_to_chosen_bank_waits_for_accountant(self):
        bank2 = CashAccount.objects.create(branch=self.central, kind=CashAccount.Kind.CENTRAL_BANK, name="Ikkinchi", account_number="2020")
        s.get_account(self.central, CashAccount.Kind.CENTRAL_BANK)  # asosiy hisob ham bor
        t = s.send_to_bank(branch=self.b1, amount=2_000_000, bank_account=bank2, user=self.m1)
        self.assertEqual(t.kind, CashTransfer.Kind.COLLECTION)
        self.assertEqual(self.bal(self.b1, CashAccount.Kind.BRANCH_INCOME), D(3_000_000))
        with self.assertRaises(PermissionDenied):
            s.accept_transfer(transfer=t, user=self.cc)
        s.accept_transfer(transfer=t, user=self.buh)
        self.assertEqual(self.bal(self.b1, CashAccount.Kind.BRANCH_INCOME), D(1_000_000))
        self.assertEqual(D(bank2.balance), D(2_000_000))

    def test_handover_can_be_confirmed_by_accountant(self):
        t = s.send_to_central(branch=self.b1, amount=1_000_000, user=self.m1)
        s.accept_transfer(transfer=t, user=self.buh)
        self.assertEqual(self.bal(self.central, CashAccount.Kind.CENTRAL_CASH), D(1_000_000))

    def test_monthly_deposit_spend_with_approval_and_return_leftover(self):
        s.accept_transfer(transfer=s.send_to_central(branch=self.b1, amount=3_000_000, user=self.m1), user=self.cc)
        dep = s.send_deposit(branch=self.b1, amount=1_000_000, user=self.cc)
        self.assertEqual(self.bal(self.b1, CashAccount.Kind.BRANCH_EXPENSE), 0)
        s.accept_transfer(transfer=dep, user=self.m1)
        acc = s.get_account(self.b1, CashAccount.Kind.BRANCH_EXPENSE)
        x = s.record_expense(account=acc, amount=700_000, user=self.m1, date=date.today())
        # Tasdiq kutayotgan xarajat "band": ortiqcha yozib yoki qaytarib bo'lmaydi.
        with self.assertRaises(ValidationError):
            s.record_expense(account=acc, amount=400_000, user=self.m1, date=date.today())
        with self.assertRaises(ValidationError):
            s.return_leftover(branch=self.b1, amount=400_000, user=self.m1)
        with self.assertRaises(PermissionDenied):
            s.decide_spend(expense=x, user=self.director, approve=True)
        with self.assertRaises(PermissionDenied):
            s.decide_spend(expense=x, user=self.m1, approve=True)
        s.decide_spend(expense=x, user=self.buh, approve=True)
        self.assertEqual(self.bal(self.b1, CashAccount.Kind.BRANCH_EXPENSE), D(300_000))
        ret = s.return_leftover(branch=self.b1, amount=300_000, user=self.m1)
        s.accept_transfer(transfer=ret, user=self.cc)
        self.assertEqual(self.bal(self.b1, CashAccount.Kind.BRANCH_EXPENSE), 0)
        self.assertEqual(self.bal(self.central, CashAccount.Kind.CENTRAL_CASH), D(2_300_000))

    def test_rejected_expense_does_not_touch_money(self):
        s.accept_transfer(transfer=s.send_to_central(branch=self.b1, amount=3_000_000, user=self.m1), user=self.cc)
        s.accept_transfer(transfer=s.send_deposit(branch=self.b1, amount=500_000, user=self.cc), user=self.m1)
        x = s.record_expense(account=s.get_account(self.b1, CashAccount.Kind.BRANCH_EXPENSE), amount=500_000, user=self.m1, date=date.today())
        s.decide_spend(expense=x, user=self.buh, approve=False, comment="Chek yo'q")
        self.assertEqual(self.bal(self.b1, CashAccount.Kind.BRANCH_EXPENSE), D(500_000))

    def test_enrollment_review(self):
        from apps.students.models import Enrollment as E
        self.assertEqual(self.enr.review_status, E.Review.PENDING)
        self.assertFalse(self.enr.checks_ok)
        with self.assertRaises(PermissionDenied):
            s.review_enrollment(enrollment=self.enr, user=self.m1, decision="approved")
        with self.assertRaises(ValidationError):
            s.review_enrollment(enrollment=self.enr, user=self.buh, decision="held")
        s.review_enrollment(enrollment=self.enr, user=self.buh, decision="held", comment="Pasport nusxasi yo'q")
        self.enr.refresh_from_db()
        self.assertEqual(self.enr.review_status, E.Review.HELD)
        s.resubmit_enrollment(enrollment=self.enr, user=self.m1)
        self.enr.refresh_from_db()
        self.assertEqual(self.enr.review_status, E.Review.PENDING)

    def test_external_school_debt_and_payment(self):
        from apps.students.models import ExternalSchool, ExternalStudent
        school = ExternalSchool.objects.create(name="Hamkor avtomaktab")
        for i in range(2):
            ExternalStudent.objects.create(school=school, last_name=f"F{i}", first_name="I", pinfl=f"1234567890123{i}",
                                           price=school.price_per_student, date=date.today(), created_by=self.buh)
        self.assertEqual(school.debt, D(3_000_000))
        bank = s.get_account(self.central, CashAccount.Kind.CENTRAL_BANK)
        with self.assertRaises(PermissionDenied):
            s.receive_school_payment(school=school, amount=1_000_000, account=bank, user=self.cc)
        s.receive_school_payment(school=school, amount=1_000_000, account=bank, user=self.buh)
        self.assertEqual(school.debt, D(2_000_000))
        self.assertEqual(D(bank.balance), D(1_000_000))


class MoneySafetyTests(TestCase):
    """2026-12-22: topilgan xatolar qaytmasligi uchun."""

    setUp = NewRulesTests.setUp
    bal = NewRulesTests.bal

    def test_rejected_and_legacy_transfers_keep_balance_right(self):
        t = s.send_to_central(branch=self.b1, amount=1_000_000, user=self.m1)
        s.reject_transfer(transfer=t, user=self.buh)
        self.assertEqual(self.bal(self.b1, CashAccount.Kind.BRANCH_INCOME), D(3_000_000))
        # Eski qoida bilan yuborilgan (darhol yechilgan) o'tkazma ikki marta yechilmaydi.
        for approve, left in ((False, 3_000_000), (True, 2_000_000)):
            t = s.send_to_central(branch=self.b1, amount=1_000_000, user=self.m1)
            s._post(t.from_account, D(-1_000_000), t, self.m1)
            (s.accept_transfer if approve else s.reject_transfer)(transfer=t, user=self.buh)
            self.assertEqual(self.bal(self.b1, CashAccount.Kind.BRANCH_INCOME), D(left))

    def test_migration_restores_money_already_in_transit(self):
        import importlib

        from django.apps import apps
        t = s.send_to_central(branch=self.b1, amount=1_000_000, user=self.m1)
        s._post(t.from_account, D(-1_000_000), t, self.m1)
        mod = importlib.import_module("apps.finance.migrations.0004_yuborilgan_savdo_puli_qoldiqda")
        mod.restore_in_transit(apps, None)
        mod.restore_in_transit(apps, None)
        self.assertEqual(self.bal(self.b1, CashAccount.Kind.BRANCH_INCOME), D(3_000_000))
        s.accept_transfer(transfer=t, user=self.buh)
        self.assertEqual(self.bal(self.b1, CashAccount.Kind.BRANCH_INCOME), D(2_000_000))

    def test_refund_cannot_be_paid_twice(self):
        from .models import Refund
        s.accept_transfer(transfer=s.send_to_central(branch=self.b1, amount=3_000_000, user=self.m1), user=self.cc)
        cash = s.get_account(self.central, CashAccount.Kind.CENTRAL_CASH)
        s._post(cash, D(9_000_000), self.enr, self.cc)
        r1 = s.request_refund(enrollment=self.enr, amount=3_000_000, reason="x", user=self.m1)
        with self.assertRaises(ValidationError):
            s.request_refund(enrollment=self.enr, amount=1, reason="x", user=self.m1)
        # Eskidan qolgan ikkinchi so'rov.
        r2 = Refund.objects.create(enrollment=self.enr, requested_amount=3_000_000, reason="y", requested_by=self.m1)
        s.decide_refund(refund=r1, user=self.buh, approve=True)
        with self.assertRaises(ValidationError):
            s.decide_refund(refund=r2, user=self.buh, approve=True)
        Refund.objects.filter(pk=r2.pk).update(status="approved", approved_amount=3_000_000)
        s.pay_refund(refund=r1, account=cash, user=self.cc)
        with self.assertRaises(ValidationError):
            s.pay_refund(refund=r2, account=cash, user=self.cc)
        self.assertEqual(D(cash.balance), D(9_000_000))

    def test_refund_approved_amount_cannot_exceed_paid(self):
        r = s.request_refund(enrollment=self.enr, amount=1_000_000, reason="x", user=self.m1)
        with self.assertRaises(ValidationError):
            s.decide_refund(refund=r, user=self.buh, approve=True, approved_amount=5_000_000)

    def test_pending_bank_payment_follows_student_to_new_group(self):
        g2 = Group.objects.create(number="102", branch=self.b1, category=self.enr.group.category, start_date=date(2027, 1, 10), price=4_000_000)
        p = s.receive_payment(enrollment=self.enr, amount=500_000, method=PaymentMethod.CARD, user=self.m1)
        new = s.transfer_to_group(enrollment=self.enr, new_group=g2, user=self.m1)
        self.assertEqual(new.debt, D(1_000_000))
        s.confirm_bank_payment(payment=p, user=self.buh)
        self.assertEqual(new.debt, D(500_000))

    def test_daily_report_counts_only_approved_expense(self):
        from .management.commands.daily_report import build_report
        acc = s.get_account(self.b1, CashAccount.Kind.BRANCH_EXPENSE)
        s._post(acc, D(900_000), self.enr, self.m1)
        no = s.record_expense(account=acc, amount=300_000, user=self.m1, date=date.today())
        s.decide_spend(expense=no, user=self.buh, approve=False)
        yes = s.record_expense(account=acc, amount=200_000, user=self.m1, date=date.today())
        s.decide_spend(expense=yes, user=self.buh, approve=True)
        self.assertIn("Bugungi xarajat: 200 000 so'm", build_report())

    def test_central_cash_to_bank_and_back(self):
        cash = s.get_account(self.central, CashAccount.Kind.CENTRAL_CASH)
        bank = s.get_account(self.central, CashAccount.Kind.CENTRAL_BANK)
        s._post(cash, D(1_000_000), self.enr, self.cc)
        with self.assertRaises(PermissionDenied):
            s.central_to_bank(amount=1, bank_account=bank, user=self.m1)
        t = s.central_to_bank(amount=700_000, bank_account=bank, user=self.cc)
        self.assertEqual(D(cash.balance), D(1_000_000))
        with self.assertRaises(ValidationError):  # band pul filialga yuborilmaydi
            s.send_deposit(branch=self.b1, amount=400_000, user=self.cc)
        with self.assertRaises(PermissionDenied):
            s.accept_transfer(transfer=t, user=self.cc)
        s.accept_transfer(transfer=t, user=self.buh)
        self.assertEqual((D(cash.balance), D(bank.balance)), (D(300_000), D(700_000)))
        with self.assertRaises(PermissionDenied):
            s.bank_to_central(amount=1, bank_account=bank, user=self.cc)
        w = s.bank_to_central(amount=500_000, bank_account=bank, user=self.buh)
        with self.assertRaises(PermissionDenied):
            s.accept_transfer(transfer=w, user=self.buh)
        s.reject_transfer(transfer=w, user=self.cc)
        self.assertEqual((D(cash.balance), D(bank.balance)), (D(300_000), D(700_000)))

    def test_period_summary(self):
        from .reports import period_summary
        today = date.today()
        cash = s.get_account(self.central, CashAccount.Kind.CENTRAL_CASH)
        s.accept_transfer(transfer=s.send_to_central(branch=self.b1, amount=2_000_000, user=self.m1), user=self.cc)
        x = s.record_expense(account=cash, amount=400_000, user=self.cc, date=today)
        s.decide_spend(expense=x, user=self.buh, approve=True)
        r = s.request_refund(enrollment=self.enr, amount=500_000, reason="x", user=self.m1)
        s.pay_refund(refund=s.decide_refund(refund=r, user=self.buh, approve=True), account=cash, user=self.cc)
        from django.utils import timezone
        d = timezone.localdate()
        t = period_summary(d, d)
        rows = {x["branch"]: x for x in t["rows"]}
        self.assertEqual((rows[self.b1]["income"], rows[self.central]["expense"], t["total"]["profit"]), (2_500_000, 400_000, 2_100_000))

    def test_group_transfer_keeps_review_and_documents(self):
        g2 = Group.objects.create(number="102", branch=self.b1, category=self.enr.group.category, start_date=date(2027, 1, 10), price=1)
        self.enr.contract_number = "15"
        self.enr.save()
        s.review_enrollment(enrollment=self.enr, user=self.buh, decision="approved")
        new = s.transfer_to_group(enrollment=self.enr, new_group=g2, user=self.m1)
        self.assertEqual((new.review_status, new.contract_number, new.reviewed_by), ("approved", "15", self.buh))

    def test_director_with_superuser_flag_gets_no_approval_messages(self):
        from . import notify
        User.objects.filter(pk=self.director.pk).update(is_superuser=True, telegram_id=77)
        User.objects.filter(pk=self.buh.pk).update(telegram_id=88)
        self.assertEqual(notify._recipients("approve"), [88])
