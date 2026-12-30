import base64
import hashlib
import json
from datetime import date
from decimal import Decimal
from unittest import mock
from urllib.parse import parse_qs, urlencode, urlparse

from django.test import Client, TestCase, override_settings
from django.urls import reverse

from apps.accounts.models import Branch, DemoDataset, Role, User
from apps.finance.models import CashAccount, Expense, LedgerEntry, Payment
from apps.finance.services import get_account
from apps.students.models import Category, Enrollment, Group, Student

from .models import AuthCode, CallLog, Connection
from .oauth import REDIRECTS
from .tools import TOOLS

VERIFIER = "v" * 50
CHALLENGE = base64.urlsafe_b64encode(hashlib.sha256(VERIFIER.encode()).digest()).rstrip(b"=").decode()
PINFL, PASSPORT = "31234567890123", "AB1234567"


@override_settings(CLAUDE_ULANISH=True)
class ConnectorTests(TestCase):
    def setUp(self):
        self.central = Branch.objects.create(name="Markaziy", is_central=True)
        self.b1 = Branch.objects.create(name="Chilonzor")
        # Birinchi sozlashda yaratilgan bosh hisob: rolsiz superuser hamma ishni qila oladi.
        self.boss = User.objects.create_superuser("boss", password="x")
        self.buh = User.objects.create_user("buh", password="x", role=Role.default("accountant"), branch=self.central)
        self.kassir = User.objects.create_user("k1", password="x", role=Role.default("branch_cashier"), branch=self.b1)
        self.cat = Category.objects.create(code="B", default_price=4_000_000)
        self.g = Group.objects.create(number="101", branch=self.b1, category=self.cat, start_date=date(2026, 12, 1), price=4_000_000)

    def ask(self, **over):
        q = {"response_type": "code", "client_id": "claude", "redirect_uri": REDIRECTS[0], "state": "s1", "code_challenge": CHALLENGE,
             "code_challenge_method": "S256", "resource": "http://testserver/claude/mcp", **over}
        return reverse("claude-authorize") + "?" + urlencode(q)

    def code(self, user):
        c = Client()
        c.force_login(user)
        r = c.post(self.ask(), {"decision": "allow"})
        return parse_qs(urlparse(r["Location"]).query)["code"][0]

    def exchange(self, code, **over):
        return Client().post(reverse("claude-token"), {"grant_type": "authorization_code", "code": code, "redirect_uri": REDIRECTS[0],
                                                       "code_verifier": VERIFIER, "client_id": "claude", **over})

    def connect(self, user):
        return self.exchange(self.code(user)).json()

    def rpc(self, token, method, params=None, **headers):
        # CSRF tekshiruvi yoqilgan mijoz: Claude CSRF token yubormaydi.
        return Client(enforce_csrf_checks=True).post(
            reverse("claude-mcp"), json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}),
            content_type="application/json", headers={"Authorization": f"Bearer {token}", **headers})

    def call(self, token, name, **args):
        r = self.rpc(token, "tools/call", {"name": name, "arguments": args}).json()["result"]
        body = r["content"][0]["text"]
        return (body if r["isError"] else json.loads(body)), r["isError"]

    # --- ruxsat ---

    def test_everything_closed_without_variable(self):
        token = self.connect(self.boss)["access_token"]
        with override_settings(CLAUDE_ULANISH=False):
            self.assertEqual(self.rpc(token, "tools/list").status_code, 404)
            for name in ("claude-authorize", "claude-resource", "claude-server"):
                self.assertEqual(self.client.get(reverse(name)).status_code, 404, name)
            for name in ("claude-token", "claude-register"):
                self.assertEqual(self.client.post(reverse(name)).status_code, 404, name)

    def test_discovery_and_challenge(self):
        r = self.client.post(reverse("claude-mcp"), "{}", content_type="application/json")
        self.assertEqual(r.status_code, 401)
        self.assertIn('resource_metadata="http://testserver/.well-known/oauth-protected-resource/claude/mcp"', r["WWW-Authenticate"])
        self.assertEqual(self.client.get(reverse("claude-resource")).json()["resource"], "http://testserver/claude/mcp")
        self.assertEqual(self.client.get(reverse("claude-server")).json()["code_challenge_methods_supported"], ["S256"])

    def test_register_accepts_only_claude(self):
        post = lambda uris: Client(enforce_csrf_checks=True).post(reverse("claude-register"), json.dumps({"redirect_uris": uris}), content_type="application/json")  # noqa: E731
        self.assertEqual(post([REDIRECTS[0]]).status_code, 201)
        self.assertEqual(post(["https://yomon.example/cb"]).status_code, 400)
        self.assertEqual(post([REDIRECTS[0], "https://yomon.example/cb"]).status_code, 400)

    def test_authorize_needs_login_role_and_click(self):
        r = self.client.get(self.ask())
        self.assertEqual(r.status_code, 302)
        self.assertIn(reverse("login"), r["Location"])
        self.client.force_login(self.kassir)
        self.assertEqual(self.client.get(self.ask()).status_code, 403)
        self.assertEqual(self.client.post(self.ask(), {"decision": "allow"}).status_code, 403)
        self.client.force_login(self.boss)
        self.assertContains(self.client.get(self.ask()), "Ruxsat berish")
        self.assertEqual(self.client.get(self.ask(redirect_uri="https://yomon.example/cb")).status_code, 400)
        self.assertIn("error=invalid_request", self.client.get(self.ask(code_challenge_method="plain"))["Location"])
        self.assertIn("error=access_denied", self.client.post(self.ask(), {"decision": "deny"})["Location"])
        self.assertEqual(AuthCode.objects.count(), 0)
        strict = Client(enforce_csrf_checks=True)
        strict.force_login(self.boss)
        self.assertEqual(strict.post(self.ask(), {"decision": "allow"}).status_code, 403)

    def test_demo_login_cannot_connect(self):
        DemoDataset.objects.create(usernames=["buh"])
        self.client.force_login(self.buh)
        self.assertEqual(self.client.get(self.ask()).status_code, 403)

    def test_code_single_use_and_pkce(self):
        code = self.code(self.boss)
        self.assertEqual(self.exchange(code, code_verifier="x" * 50).status_code, 400)
        self.assertEqual(self.exchange(code).status_code, 400)
        code = self.code(self.boss)
        self.assertEqual(self.exchange(code).status_code, 200)
        self.assertEqual(self.exchange(code).status_code, 400)

    def test_refresh_rotates_and_disconnect_works(self):
        first = self.connect(self.boss)
        renew = lambda t: Client().post(reverse("claude-token"), {"grant_type": "refresh_token", "refresh_token": t})  # noqa: E731
        second = renew(first["refresh_token"]).json()
        self.assertEqual(renew(first["refresh_token"]).json()["error"], "invalid_grant")
        self.assertEqual(self.rpc(first["access_token"], "ping").status_code, 401)
        self.assertEqual(self.rpc(second["access_token"], "ping").status_code, 200)
        self.assertFalse(Connection.objects.filter(access_hash=second["access_token"]).exists())
        self.client.force_login(self.boss)
        self.assertContains(self.client.get(reverse("claude-status")), "http://testserver/claude/mcp")
        self.client.post(reverse("claude-status"), {"pk": Connection.objects.get().pk})
        self.assertEqual(self.rpc(second["access_token"], "ping").status_code, 401)

    def test_blocked_user_loses_access(self):
        token = self.connect(self.buh)["access_token"]
        User.objects.filter(pk=self.buh.pk).update(is_active=False)
        self.assertEqual(self.rpc(token, "ping").status_code, 401)

    def test_status_page_permissions(self):
        self.client.force_login(self.kassir)
        self.assertEqual(self.client.get(reverse("claude-status")).status_code, 403)
        self.connect(self.boss)
        self.client.force_login(self.buh)
        self.client.post(reverse("claude-status"), {"pk": Connection.objects.get().pk})
        self.assertEqual(Connection.objects.count(), 1)

    # --- amallar ---

    def test_protocol(self):
        t = self.connect(self.boss)["access_token"]
        r = self.rpc(t, "initialize", {"protocolVersion": "2025-06-18"}).json()["result"]
        self.assertEqual(r["protocolVersion"], "2025-06-18")
        self.assertEqual(len(self.rpc(t, "tools/list").json()["result"]["tools"]), len(TOOLS))
        self.assertEqual(self.rpc(t, "yoq").json()["error"]["code"], -32601)
        self.assertEqual(self.rpc(t, "ping", Origin="https://yomon.example").status_code, 403)
        note = Client().post(reverse("claude-mcp"), '{"jsonrpc":"2.0","method":"notifications/initialized"}', content_type="application/json",
                             headers={"Authorization": f"Bearer {t}"})
        self.assertEqual(note.status_code, 202)
        self.assertEqual(Client().get(reverse("claude-mcp"), headers={"Authorization": f"Bearer {t}"}).status_code, 405)

    def test_role_limits_tools(self):
        t = self.connect(self.buh)["access_token"]
        names = {x["name"] for x in self.rpc(t, "tools/list").json()["result"]["tools"]}
        for name, item in TOOLS.items():
            self.assertEqual(name in names, any(self.buh.can(c) for c in item["caps"]), name)
        blocked = next(n for n in TOOLS if n not in names)
        self.assertIn("error", self.rpc(t, "tools/call", {"name": blocked, "arguments": {}}).json())

    def test_setup_from_zero(self):
        t = self.connect(self.boss)["access_token"]
        steps = [
            ("filial_saqlash", {"nomi": "Yunusobod", "telefon": "+998"}), ("toifa_saqlash", {"kod": "bc", "narx": 5_000_000, "oy": 4}),
            ("ustoz_saqlash", {"fish": "Karimov Ali", "filial": "yunusobod", "ishga_kirgan": "2026-12-01", "stavka": 3_000_000}),
            ("guruh_saqlash", {"filial": "Yunusobod", "raqam": "7", "toifa": "BC", "boshlanish": "2026-12-20", "ustoz": "Karimov Ali"}),
            ("bank_hisobi_saqlash", {"nomi": "Asosiy", "bank": "NBU"}), ("xarajat_turi_qoshish", {"nomi": "Ijara"}),
            ("xizmatchi_saqlash", {"nomi": "Suvoqova", "telefon": "1"}), ("qarz_yozish", {"xizmatchi": "Suvoqova", "summa": 300_000}),
            ("boshlangich_qoldiq", {"kassa": "markaziy", "summa": 1_000_000}), ("boshlangich_qoldiq", {"kassa": "bank", "bank": "Asosiy", "summa": 2_000_000}),
        ]
        for name, args in steps:
            body, err = self.call(t, name, **args)
            self.assertFalse(err, (name, body))
        g = Group.objects.get(number="7")
        self.assertEqual((g.price, g.teacher.full_name), (5_000_000, "Karimov Ali"))
        self.call(t, "guruh_saqlash", filial="Yunusobod", raqam="7", narx=4_500_000)
        g.refresh_from_db()
        self.assertEqual((g.price, g.category.code, g.teacher.full_name), (4_500_000, "BC", "Karimov Ali"))
        self.assertEqual(get_account(self.central, CashAccount.Kind.CENTRAL_CASH).balance, 1_000_000)
        for name in ("umumiy_holat", "hisobot", "guruhlar", "oquvchilar", "kassa_harakati", "xarajatlar", "royxatlar"):
            body, err = self.call(t, name)
            self.assertFalse(err, (name, body))
        self.assertEqual(CallLog.objects.filter(ok=True).count(), len(steps) + 1)

    def test_old_students_all_or_nothing_and_no_secrets_back(self):
        t = self.connect(self.boss)["access_token"]
        good = {"familiya": "Aliyev", "ism": "Vali", "tolagan": 1_000_000, "jshshir": PINFL, "pasport": PASSPORT}
        body, err = self.call(t, "eski_oquvchilar_qoshish", filial="Chilonzor", guruh="101", oquvchilar=[good, {"familiya": "Xato", "ism": "Bor", "tolagan": 9_000_000}])
        self.assertTrue(err)
        self.assertIn("2-qator", body)
        self.assertEqual(Student.objects.count(), 0)
        body, err = self.call(t, "eski_oquvchilar_qoshish", filial="Chilonzor", guruh="101", oquvchilar=[good])
        self.assertFalse(err, body)
        e = Enrollment.objects.get()
        self.assertEqual((e.debt, e.student.pinfl, e.is_opening), (3_000_000, PINFL, True))
        raw = json.dumps(self.call(t, "oquvchilar", qidiruv="Aliyev"))
        self.assertIn('"jshshir_bor": true', raw)
        for secret in (PINFL, PASSPORT):
            self.assertNotIn(secret, raw)
            self.assertFalse(CallLog.objects.filter(summary__contains=secret).exists())

    def test_payment_goes_to_branch_cash_once(self):
        t = self.connect(self.boss)["access_token"]
        new, err = self.call(t, "yangi_oquvchi", filial="Chilonzor", guruh="101", familiya="Olimov", ism="Sardor")
        self.assertFalse(err, new)
        pay = {"oquvchi_id": new["id"], "summa": 1_500_000, "turi": "cash"}
        body, err = self.call(t, "tolov_yozish", **pay)
        self.assertFalse(err, body)
        self.assertEqual(body["qolgan_qarz"], 2_500_000)
        self.assertTrue(self.call(t, "tolov_yozish", **pay)[1])
        self.assertFalse(self.call(t, "tolov_yozish", **pay, takror=True)[1])
        self.assertEqual(get_account(self.b1, CashAccount.Kind.BRANCH_INCOME).balance, 3_000_000)
        self.assertEqual(LedgerEntry.objects.filter(created_by=self.boss).count(), 2)
        # Markaziy ofisga biriktirilgan login ham: pul o'quvchining filialiga, faqat aytilsa markazga tushadi.
        User.objects.filter(pk=self.boss.pk).update(branch=self.central)
        self.assertFalse(self.call(t, "tolov_yozish", oquvchi_id=new["id"], summa=100_000, turi="cash")[1])
        self.assertFalse(self.call(t, "tolov_yozish", oquvchi_id=new["id"], summa=200_000, turi="cash", joy="markaz")[1])
        self.assertEqual(get_account(self.b1, CashAccount.Kind.BRANCH_INCOME).balance, 3_100_000)
        self.assertEqual(get_account(self.central, CashAccount.Kind.CENTRAL_CASH).balance, 200_000)

    def test_expense_waits_for_accountant(self):
        t = self.connect(self.boss)["access_token"]
        self.call(t, "boshlangich_qoldiq", kassa="markaziy", summa=500_000)
        self.assertTrue(self.call(t, "xarajat_yozish", kassa="markaziy", summa=600_000, izoh="ijara")[1])
        args = {"kassa": "markaziy", "summa": 200_000, "izoh": "ijara"}
        body, err = self.call(t, "xarajat_yozish", **args)
        self.assertFalse(err, body)
        self.assertEqual(Expense.objects.get().status, Expense.Status.PENDING)
        self.assertEqual(get_account(self.central, CashAccount.Kind.CENTRAL_CASH).balance, 500_000)
        self.assertTrue(self.call(t, "xarajat_yozish", **args)[1])

    def test_demo_only_into_empty_database(self):
        t = self.connect(self.boss)["access_token"]
        self.assertTrue(self.call(t, "test_malumot_yuklash")[1])
        self.assertFalse(DemoDataset.objects.exists())

    def test_bad_arguments_write_nothing(self):
        t = self.connect(self.boss)["access_token"]
        for name, args in [
            ("toifa_saqlash", {"kod": "C", "narx": -1}), ("toifa_saqlash", {"kod": "C", "narx": "NaN"}), ("toifa_saqlash", {"kod": "C", "narx": True}),
            ("toifa_saqlash", {"kod": "C", "boshqa": 1}), ("toifa_saqlash", {}), ("guruh_saqlash", {"filial": "Yo'q", "raqam": "1"}),
            ("guruh_saqlash", {"filial": "Chilonzor", "raqam": "9", "toifa": "B", "boshlanish": "20.12.2026"}),
            ("guruh_saqlash", {"filial": "Chilonzor", "raqam": "101", "holat": "boshqa"}), ("tolov_yozish", {"oquvchi_id": 999, "summa": 1, "turi": "cash"}),
            ("oquvchilar", {"sahifa": "a"}), ("boshlangich_qoldiq", {"kassa": "seyf", "summa": 1}),
        ]:
            body, err = self.call(t, name, **args)
            self.assertTrue(err, (name, args, body))
        self.assertEqual((Category.objects.count(), Group.objects.count(), Payment.objects.count()), (1, 1, 0))

    def test_unexpected_error_rolls_back_and_hides_details(self):
        t = self.connect(self.boss)["access_token"]

        def boom(user, a):
            Category.objects.create(code="Z", default_price=Decimal(1))
            raise RuntimeError("ichki sir")

        with mock.patch.dict(TOOLS["toifa_saqlash"], {"fn": boom}), self.assertLogs("apps.ulanish.mcp", "ERROR"):
            body, err = self.call(t, "toifa_saqlash", kod="Z")
        self.assertTrue(err)
        self.assertNotIn("sir", body)
        self.assertFalse(Category.objects.filter(code="Z").exists())
