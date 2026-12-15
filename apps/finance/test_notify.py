from datetime import date

from django.test import TestCase, override_settings

from apps.accounts.models import Branch, Role, User
from apps.students.models import Category, Enrollment, Group, Student

from . import notify
from . import services as s
from .management.commands.daily_report import build_report
from .models import PaymentMethod


@override_settings(TELEGRAM_BOT_TOKEN="")
class NotifyTests(TestCase):
    def setUp(self):
        notify.OUTBOX.clear()
        self.central = Branch.objects.create(name="Markaziy", is_central=True)
        self.b1 = Branch.objects.create(name="Filial 1")
        mk = lambda u, role, br, tg: User.objects.create_user(u, password="x", role=role, branch=br, telegram_id=tg)  # noqa: E731
        self.director = mk("dir", Role.default("director"), self.central, 1)
        self.cc = mk("cc", Role.default("central_cashier"), self.central, 2)
        self.k1 = mk("k1", Role.default("branch_cashier"), self.b1, 3)
        self.buh = mk("buh", Role.default("accountant"), self.central, 4)
        g = Group.objects.create(number="101", branch=self.b1, category=Category.objects.create(code="B"), start_date=date(2026, 12, 10), price=4_000_000)
        self.e = Enrollment.objects.create(student=Student.objects.create(last_name="A", first_name="B"), group=g, price=4_000_000, date=date(2026, 12, 6), created_by=self.k1)

    def sent_to(self, chat):
        return [m for m in notify.OUTBOX if m["chat_id"] == chat]

    def test_flow_notifications(self):
        with self.captureOnCommitCallbacks(execute=True):
            s.receive_payment(enrollment=self.e, amount=2_000_000, method=PaymentMethod.CASH, user=self.k1)
            t = s.send_to_central(branch=self.b1, amount=2_000_000, user=self.k1)
        msg = self.sent_to(2)[-1]
        self.assertIn("Qabul qildim", str(msg["reply_markup"]))
        self.assertIn(f"trf:{t.pk}:ok", str(msg["reply_markup"]))

        with self.captureOnCommitCallbacks(execute=True):
            s.accept_transfer(transfer=t, user=self.cc, received_amount=1_900_000)
        self.assertIn("kamomad", self.sent_to(4)[-1]["text"])

        with self.captureOnCommitCallbacks(execute=True):
            req = s.request_expense(branch=self.b1, amount=300_000, purpose="Yoqilg'i", user=self.k1)
        self.assertIn(f"exp:{req.pk}:ok", str(self.sent_to(4)[-1]["reply_markup"]))

        with self.captureOnCommitCallbacks(execute=True):
            s.decide_expense(request=req, user=self.buh, approve=True)
            t2 = s.fund_expense(request=req, user=self.cc)
        self.assertIn(f"trf:{t2.pk}:ok", str(self.sent_to(3)[-1]["reply_markup"]))

        acc = s.get_account(self.b1, "branch_expense")
        with self.captureOnCommitCallbacks(execute=True):
            s.accept_transfer(transfer=t2, user=self.k1)
            x = s.record_expense(account=acc, amount=100_000, user=self.k1, date=date.today())
        self.assertIn(f"spd:{x.pk}:ok", str(self.sent_to(4)[-1]["reply_markup"]))
        with self.captureOnCommitCallbacks(execute=True):
            s.decide_spend(expense=x, user=self.buh, approve=True)
        self.assertIn("TASDIQLANDI", self.sent_to(3)[-1]["text"])

    def test_bank_payment_and_refund_notifications(self):
        with self.captureOnCommitCallbacks(execute=True):
            p = s.receive_payment(enrollment=self.e, amount=1_000_000, method=PaymentMethod.CARD, user=self.k1)
        self.assertIn(f"pay:{p.pk}:ok", str(self.sent_to(2)[-1]["reply_markup"]))
        with self.captureOnCommitCallbacks(execute=True):
            s.receive_payment(enrollment=self.e, amount=500_000, method=PaymentMethod.CASH, user=self.k1)
            r = s.request_refund(enrollment=self.e, amount=300_000, reason="Ketdi", user=self.k1)
        self.assertIn(f"ref:{r.pk}:ok", str(self.sent_to(4)[-1]["reply_markup"]))

    def test_nothing_sent_if_transaction_fails(self):
        with self.captureOnCommitCallbacks(execute=False) as callbacks:
            try:
                s.send_to_central(branch=self.b1, amount=1, user=self.k1)
            except Exception:
                pass
        self.assertEqual(callbacks, [])

    def test_daily_report_lists_undelivered_cash(self):
        s.receive_payment(enrollment=self.e, amount=2_000_000, method=PaymentMethod.CASH, user=self.k1)
        text = build_report(today=date(2027, 1, 30))
        self.assertIn("topshirilmagan", text)
        self.assertIn("Filial 1", text)
