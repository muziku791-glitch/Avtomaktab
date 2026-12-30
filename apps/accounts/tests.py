import os
from unittest import mock

from django.core.management import call_command
from django.test import TestCase

from apps.accounts.models import User


class EnsureAdminTests(TestCase):
    def test_creates_and_updates_director(self):
        with mock.patch.dict(os.environ, {"DJANGO_SUPERUSER_USERNAME": "rahbar", "DJANGO_SUPERUSER_PASSWORD": "parol-12345"}):
            call_command("ensure_admin")
            u = User.objects.get(username="rahbar")
            self.assertEqual(u.role.code, "director")
            self.assertTrue(u.can("settings"))
        with mock.patch.dict(os.environ, {"DJANGO_SUPERUSER_USERNAME": "rahbar", "DJANGO_SUPERUSER_PASSWORD": "yangi-parol-9"}):
            call_command("ensure_admin")
        u.refresh_from_db()
        self.assertTrue(u.check_password("yangi-parol-9"))

    def test_noop_without_variables(self):
        with mock.patch.dict(os.environ, {"DJANGO_SUPERUSER_USERNAME": "", "DJANGO_SUPERUSER_PASSWORD": ""}):
            call_command("ensure_admin")
        self.assertFalse(User.objects.exists())


class DemoDataTests(TestCase):
    def setUp(self):
        from apps.accounts.models import Branch, Role

        central = Branch.objects.create(name="Markaziy ofis", is_central=True)
        self.boss = User.objects.create_user("rahbar", password="x" * 10, role=Role.default("director"), branch=central, is_superuser=True)

    def test_load_then_clear_keeps_real_director(self):
        from apps.accounts import demo
        from apps.accounts.models import Branch
        from apps.finance import notify
        from apps.finance.models import CashAccount, CashTransfer, LedgerEntry, Payment
        from apps.students.models import Enrollment, Student

        self.boss.telegram_id = 555
        self.boss.save()
        notify.OUTBOX.clear()
        with self.captureOnCommitCallbacks(execute=True):
            info = demo.load()
        self.assertFalse(notify.OUTBOX, "test yuklashda Telegram xabari ketmasligi kerak")
        self.assertGreater(info["o'quvchilar"], 150)
        self.assertNotIn("direktor", info["loginlar"])  # haqiqiy direktor bor
        self.assertTrue(Payment.objects.filter(status=Payment.Status.PENDING).exists())
        self.assertTrue(CashTransfer.objects.filter(status=CashTransfer.Status.IN_TRANSIT).exists())
        self.assertTrue(any(e.debt > 0 for e in Enrollment.objects.all()[:50]))
        for acc in CashAccount.objects.all():
            self.assertGreaterEqual(acc.balance, 0, acc)
        with self.assertRaises(demo.DemoError):
            demo.load()

        call_command("demo_data", "--clear")
        self.assertEqual(Student.objects.count(), 0)
        self.assertEqual(LedgerEntry.objects.count(), 0)
        self.assertEqual(list(Branch.objects.values_list("is_central", flat=True)), [True])
        self.assertEqual(list(User.objects.values_list("username", flat=True)), ["rahbar"])
        self.assertFalse(demo.is_loaded())
        with self.assertRaises(demo.DemoError):
            demo.clear()  # haqiqiy bazani o'chirib bo'lmaydi

    def test_small_set_fills_charts_and_clears(self):
        from django.utils import timezone
        from apps.accounts import demo
        from apps.finance.reports import expense_types, monthly_flow, supplier_aging
        from apps.students.models import Student
        info = demo.load(small=True)
        self.assertEqual((info["filiallar"], info["guruhlar"], info["o'quvchilar"]), (2, 6, 32))
        today = timezone.localdate()
        flow = monthly_flow(today)
        self.assertGreaterEqual(sum(1 for m in flow if m["income"] > 0 and m["expense"] > 0), 4)
        self.assertTrue(supplier_aging(today)["buckets"])
        demo.clear()
        self.assertFalse(demo.is_loaded() or Student.objects.exists())
        self.assertEqual(expense_types(today.replace(day=1), today), [])

    def test_refuses_when_real_data_exists(self):
        from apps.accounts import demo
        from apps.accounts.models import Branch

        Branch.objects.create(name="Haqiqiy filial")
        with self.assertRaises(demo.DemoError):
            demo.load()

    def test_settings_page_load_and_clear(self):
        from apps.accounts import demo

        self.client.force_login(self.boss)
        self.assertContains(self.client.get("/sozlamalar/"), "/sozlamalar/test-malumotlari/")
        self.client.post("/sozlamalar/test-malumotlari/", {"action": "load"})
        self.assertTrue(demo.is_loaded())
        self.assertContains(self.client.get("/"), "Test rejimi")
        self.client.post("/sozlamalar/test-malumotlari/", {"action": "clear", "confirm": "yo'q"})
        self.assertTrue(demo.is_loaded())
        self.client.post("/sozlamalar/test-malumotlari/", {"action": "clear", "confirm": "O'CHIRISH"})
        self.assertFalse(demo.is_loaded())
        self.assertNotContains(self.client.get("/"), "Test rejimi")
