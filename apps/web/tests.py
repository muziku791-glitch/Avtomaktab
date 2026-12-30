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
        self.buh = mk("buh", Role.default("accountant"), self.central)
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
            self.cc: ("central-home", "students", "enroll", "cash", "expenses"),
            self.k1: ("branch-home", "students", "enroll", "cash", "cashbook", "expenses"),
            self.buh: ("accounting", "review-queue", "mygov", "receivables", "cashbook", "dashboard", "students", "cash", "expenses"),
        }
        for u, names in matrix.items():
            self.login(u)
            for name in names:
                self.assertEqual(self.client.get(reverse(name)).status_code, 200, (u, name))
        self.login(self.k1)
        for name in ("settings", "timesheet", "imports", "accounting", "mygov", "review-queue"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 403, name)
        self.assertRedirects(self.client.get(reverse("dashboard")), reverse("branch-home"))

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
        self.assertRedirects(r, f"{reverse('enrollment', args=[e.pk])}?chek={e.payments.get().pk}")
        self.assertEqual(e.debt, Decimal(2_000_000))
        self.assertEqual(get_account(self.b1, CashAccount.Kind.BRANCH_INCOME).balance, Decimal(2_000_000))

        self.client.post(reverse("cash"), {"action": "send", "snd-destination": "central", "snd-amount": "2000000", "snd-courier": "Akmal"})
        t = CashTransfer.objects.get()
        self.assertEqual(t.status, CashTransfer.Status.IN_TRANSIT)

        self.login(self.cc)
        self.client.post(reverse("transfer-action", args=[t.pk]), {"action": "accept"})
        self.assertEqual(get_account(self.central, CashAccount.Kind.CENTRAL_CASH).balance, Decimal(2_000_000))

        self.login(self.k1)
        self.client.post(reverse("expenses"), {"action": "request", "req-amount": "300000", "req-purpose": "Yoqilg'i"})
        req = ExpenseRequest.objects.get()
        self.login(self.buh)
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
        self.login(self.buh)
        r = self.client.post(reverse("expense-action", args=[req.pk]), {"action": "approve", "next": "https://evil.example/"})
        self.assertEqual(r["Location"], reverse("expenses"))


    def test_manager_list_has_no_debts_and_accountant_review(self):
        self.login(self.k1)
        self.client.post(reverse("enroll"), {"last_name": "Aliyev", "first_name": "Vali", "group": self.g101.pk,
                                             "first_payment": "1000000", "method": "cash", "discount": "0"})
        e = Enrollment.objects.get()
        page = self.client.get(reverse("students")).content.decode()
        self.assertIn("Aliyev", page)
        self.assertNotIn("Qarz</th>", page)
        self.login(self.buh)
        self.assertIn("Qarz</th>", self.client.get(reverse("students")).content.decode())
        self.assertContains(self.client.get(reverse("review-queue")), "Aliyev")
        self.client.post(reverse("review-action", args=[e.pk]), {"decision": "rejected", "comment": "JSHSHIR yo'q"})
        e.refresh_from_db()
        self.assertEqual(e.review_status, "rejected")
        self.login(self.k1)
        self.assertContains(self.client.get(reverse("branch-home")), "JSHSHIR yo&#x27;q")
        self.client.post(reverse("enrollment", args=[e.pk]), {"action": "docs", "doc-last_name": "Aliyev", "doc-first_name": "Vali",
                                                              "doc-pinfl": "12345678901234", "doc-passport": "AA1234567",
                                                              "doc-birth_date": "2000-01-01", "doc-contract_number": "15"})
        e.refresh_from_db()
        self.assertEqual(e.review_status, "pending")
        self.assertEqual(e.student.pinfl, "12345678901234")

    def test_cashbook_filters_and_exports(self):
        self.login(self.k1)
        self.client.post(reverse("enroll"), {"last_name": "Aliyev", "first_name": "Vali", "group": self.g101.pk,
                                             "first_payment": "1500000", "method": "cash", "discount": "0"})
        r = self.client.get(reverse("cashbook"))
        self.assertContains(r, "Aliyev")
        self.assertEqual(r.context["book"].total_in, Decimal(1_500_000))
        x = self.client.get(reverse("cashbook") + "?format=xlsx")
        self.assertEqual(x["Content-Type"], "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        p = self.client.get(reverse("cashbook") + "?format=pdf")
        self.assertTrue(p.content.startswith(b"%PDF"))
        other = get_account(self.b2, CashAccount.Kind.BRANCH_INCOME)
        r = self.client.get(reverse("cashbook") + f"?account={other.pk}")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.context["form"].errors)  # boshqa filial kassasi tanlanmaydi

    def test_collection_and_deposit_through_web(self):
        bank = CashAccount.objects.create(branch=self.central, kind=CashAccount.Kind.CENTRAL_BANK, name="Asosiy", account_number="2020 8000")
        self.login(self.k1)
        self.client.post(reverse("enroll"), {"last_name": "A", "first_name": "B", "group": self.g101.pk,
                                             "first_payment": "2000000", "method": "cash", "discount": "0"})
        self.client.post(reverse("cash"), {"action": "send", "snd-destination": f"bank:{bank.pk}", "snd-amount": "1500000"})
        t = CashTransfer.objects.get(kind=CashTransfer.Kind.COLLECTION)
        self.login(self.buh)
        self.client.post(reverse("transfer-action", args=[t.pk]), {"action": "accept"})
        self.assertEqual(bank.balance, Decimal(1_500_000))
        self.login(self.k1)
        self.client.post(reverse("cash"), {"action": "send", "snd-destination": "central", "snd-amount": "500000"})
        self.login(self.cc)
        self.client.post(reverse("transfer-action", args=[CashTransfer.objects.get(kind="handover").pk]), {"action": "accept"})
        self.client.post(reverse("cash"), {"action": "deposit", "dep-branch": self.b1.pk, "dep-amount": "400000", "dep-comment": "Dekabr"})
        dep = CashTransfer.objects.get(kind=CashTransfer.Kind.DEPOSIT)
        self.login(self.k1)
        self.client.post(reverse("transfer-action", args=[dep.pk]), {"action": "accept", "next": reverse("branch-home")})
        self.assertEqual(get_account(self.b1, CashAccount.Kind.BRANCH_EXPENSE).balance, Decimal(400_000))

    def test_uploaded_files_only_for_allowed_staff(self):
        import tempfile

        from django.core.files.uploadedfile import SimpleUploadedFile
        with tempfile.TemporaryDirectory() as d, self.settings(MEDIA_ROOT=d, DEBUG=False):
            self.login(self.k1)
            for name in ("s.pdf", "s.html"):
                self.client.post(reverse("enroll"), {
                    "last_name": name, "first_name": "B", "group": self.g101.pk, "method": "cash", "discount": "0",
                    "contract_file": SimpleUploadedFile(name, b"%PDF-1")})
            url = Enrollment.objects.get(student__last_name="s.pdf").contract_file.url
            html = Enrollment.objects.get(student__last_name="s.html").contract_file.url
            for user, code in ((self.k1, 200), (self.buh, 200), (self.k2, 403)):
                self.login(user)
                r = self.client.get(url)
                self.assertEqual(r.status_code, code, user)
                if code == 200:
                    self.assertEqual(b"".join(r.streaming_content), b"%PDF-1")
            self.login(self.buh)
            r = self.client.get(html)
            self.assertIn("attachment", r["Content-Disposition"])
            b"".join(r.streaming_content)
            self.assertEqual(self.client.get("/media/../config/settings.py").status_code, 404)
            self.client.logout()
            self.assertEqual(self.client.get(url).status_code, 302)

    def test_api_closed_for_branch_staff(self):
        for path in ("/api/dashboard/", "/api/group-debts/"):
            self.login(self.k1)
            self.assertEqual(self.client.get(path).status_code, 403)
            self.login(self.director)
            self.assertEqual(self.client.get(path).status_code, 200)

    def test_central_cashier_has_own_window_and_sees_only_own_cash(self):
        get_account(self.b1, CashAccount.Kind.BRANCH_INCOME)
        self.login(self.cc)
        self.assertRedirects(self.client.get(reverse("dashboard")), reverse("central-home"))
        self.assertEqual([a.kind for a in self.client.get(reverse("cash")).context["accounts"]], ["central_cash"])
        self.assertEqual(self.client.get(reverse("receivables")).status_code, 403)

    def test_bank_moves_and_bank_expense_through_web(self):
        from apps.finance.models import Expense
        from apps.finance.services import _post
        cash = get_account(self.central, CashAccount.Kind.CENTRAL_CASH)
        bank = CashAccount.objects.create(branch=self.central, kind=CashAccount.Kind.CENTRAL_BANK, name="Asosiy")
        _post(cash, Decimal(1_000_000), self.g101, self.cc)
        self.login(self.cc)
        self.client.post(reverse("cash"), {"action": "to_bank", "tob-bank": bank.pk, "tob-amount": "800000"})
        t = CashTransfer.objects.get()
        self.assertContains(self.client.get(reverse("central-home")), "Buxgalter bankda tekshirmoqda")
        self.login(self.buh)
        self.assertContains(self.client.get(reverse("accounting")), "Bankka tushdi")
        self.client.post(reverse("transfer-action", args=[t.pk]), {"action": "accept"})
        self.assertEqual((cash.balance, bank.balance), (200_000, 800_000))
        self.client.post(reverse("expenses"), {"action": "spend", "exp-account": bank.pk, "exp-for_branch": self.b1.pk,
                                               "exp-amount": "300000", "exp-comment": "Ijara"})
        x = Expense.objects.get()
        self.assertEqual((x.account, x.for_branch), (bank, self.b1))
        self.assertContains(self.client.get(reverse("expenses")), "Bank: Asosiy (Filial 1 uchun)")
        self.client.post(reverse("spend-action", args=[x.pk]), {"action": "approve"})
        self.assertEqual(bank.balance, 500_000)
        self.client.post(reverse("cash"), {"action": "from_bank", "frb-bank": bank.pk, "frb-amount": "100000"})
        w = CashTransfer.objects.get(kind="bank_withdraw")
        self.login(self.cc)
        # Markaziy kassir bank hisobidan xarajat yoza olmaydi.
        self.client.post(reverse("expenses"), {"action": "spend", "exp-account": bank.pk, "exp-amount": "1000"})
        self.assertEqual(Expense.objects.count(), 1)
        self.client.post(reverse("transfer-action", args=[w.pk]), {"action": "accept", "next": reverse("central-home")})
        self.assertEqual((cash.balance, bank.balance), (300_000, 400_000))
        self.assertContains(self.client.get(reverse("cashbook")), "Asosiy → Markaziy kassa")

        self.login(self.director)
        r = self.client.get(reverse("dashboard"))
        rows = {x["branch"]: x for x in r.context["month"]["rows"]}
        self.assertEqual(rows[self.b1]["expense"], 300_000)
        self.assertEqual(r.context["today"]["profit"], -300_000)  # kassa ↔ bank o'tkazmasi foydaga kirmaydi
        self.assertNotContains(r, 'value="approve"')
        self.assertEqual(self.client.get(reverse("dashboard") + "?oy=2020-01").context["month"]["total"]["expense"], 0)
        self.assertEqual(self.client.get(reverse("dashboard") + "?oy=xato").status_code, 200)

    def test_sent_money_is_shown_on_branch_page(self):
        self.login(self.k1)
        self.client.post(reverse("enroll"), {"last_name": "A", "first_name": "B", "group": self.g101.pk,
                                             "first_payment": "2000000", "method": "cash", "discount": "0"})
        self.client.post(reverse("cash"), {"action": "send", "snd-destination": "central", "snd-amount": "500000"})
        r = self.client.get(reverse("branch-home"))
        self.assertEqual((r.context["income"].balance, r.context["income_sent"], r.context["income_free"]), (2_000_000, 500_000, 1_500_000))
        self.assertContains(r, "Yuborish mumkin")
        self.assertContains(self.client.get(reverse("cash")), "Yuborilgan, tasdiq kutmoqda")

    OLD = {"last_name": "Eskiyev", "first_name": "Ali", "price": "4000000", "paid": "2500000", "date": "2026-11-01"}

    def test_old_student_does_not_touch_cash_or_profit(self):
        from apps.finance.reports import period_summary
        self.login(self.buh)
        r = self.client.post(reverse("old-student"), {**self.OLD, "group": self.g101.pk})
        self.assertRedirects(r, f"{reverse('old-student')}?guruh={self.g101.pk}")
        e = Enrollment.objects.get()
        self.assertEqual((e.paid, e.debt, e.review_status, e.is_opening), (2_500_000, 1_500_000, "approved", True))
        self.assertEqual(get_account(self.b1, CashAccount.Kind.BRANCH_INCOME).balance, 0)
        total = period_summary(date(2026, 11, 1), date(2027, 12, 31))["total"]
        self.assertEqual((total["income"], total["new_students"]), (0, 0))
        self.assertContains(self.client.get(reverse("enrollment", args=[e.pk])), "Dasturgacha to")
        # Ikkinchi marta bosilsa takror yozilmaydi.
        self.client.post(reverse("old-student"), {**self.OLD, "group": self.g101.pk})
        self.assertEqual(Enrollment.objects.count(), 1)
        self.client.post(reverse("old-student"), {**self.OLD, "last_name": "Ortiq", "paid": "5000000", "group": self.g101.pk})
        self.assertEqual(Enrollment.objects.count(), 1)

    def test_branch_old_student_goes_to_accountant_and_can_be_removed(self):
        g2 = Group.objects.create(number="201", branch=self.b2, category=self.g101.category, start_date=date(2026, 12, 10), price=1)
        self.login(self.k1)
        self.client.post(reverse("old-student"), {**self.OLD, "group": g2.pk})
        self.assertEqual(Enrollment.objects.count(), 0)
        self.client.post(reverse("old-student"), {**self.OLD, "group": self.g101.pk})
        e = Enrollment.objects.get()
        self.assertEqual(e.review_status, "pending")
        self.login(self.k2)
        self.assertEqual(self.client.post(reverse("enrollment", args=[e.pk]), {"action": "delete_old"}).status_code, 403)
        self.login(self.buh)
        self.assertContains(self.client.get(reverse("review-queue")), "Eski o")
        self.login(self.k1)
        self.client.post(reverse("enrollment", args=[e.pk]), {"action": "pay", "pay-amount": "100000", "pay-method": "cash"})
        self.client.post(reverse("enrollment", args=[e.pk]), {"action": "delete_old"})
        self.assertEqual(Enrollment.objects.count(), 1)  # to'lovi borni o'chirib bo'lmaydi
        self.client.post(reverse("old-student"), {**self.OLD, "last_name": "Xato", "group": self.g101.pk})
        x = Enrollment.objects.get(student__last_name="Xato")
        self.client.post(reverse("enrollment", args=[x.pk]), {"action": "delete_old"})
        self.assertFalse(Enrollment.objects.filter(pk=x.pk).exists())

    def test_opening_balance_once_then_locked(self):
        from apps.finance.services import _post
        self.login(self.k1)
        self.assertEqual(self.client.get(reverse("opening-balances")).status_code, 403)
        self.login(self.buh)
        self.assertContains(self.client.get(reverse("opening-balances")), "Filial 1")
        acc = get_account(self.b1, CashAccount.Kind.BRANCH_INCOME)
        save = lambda v: self.client.post(reverse("opening-balances"), {"account": acc.pk, "amount": v})  # noqa: E731
        save("1 500 000")
        self.assertEqual(acc.balance, 1_500_000)
        save("1200000")
        self.assertEqual(acc.balance, 1_200_000)
        for bad in ("abc", "-5", "NaN", ""):
            save(bad)
        self.assertEqual(acc.balance, 1_200_000)
        _post(acc, Decimal(100_000), self.g101, self.k1)
        save("9000000")
        self.assertEqual(acc.balance, 1_300_000)
        self.login(self.director)
        self.assertEqual(self.client.get(reverse("dashboard")).context["today"]["income"], 0)

    def test_receipt(self):
        self.login(self.k1)
        r = self.client.post(reverse("enroll"), {"last_name": "Aliyev", "first_name": "Vali", "group": self.g101.pk,
                                                 "first_payment": "1250000", "method": "cash", "discount": "0"}, follow=True)
        self.assertContains(r, "Chekni chop etish")
        e = Enrollment.objects.get()
        p = e.payments.get()
        r = self.client.get(reverse("receipt", args=[p.pk]))
        self.assertContains(r, "Bir million ikki yuz ellik ming so&#x27;m")
        self.assertContains(r, "2\xa0750\xa0000")
        self.login(self.k2)
        self.assertEqual(self.client.get(reverse("receipt", args=[p.pk])).status_code, 403)
        p.status = "rejected"
        p.save()
        self.login(self.k1)
        self.assertRedirects(self.client.get(reverse("receipt", args=[p.pk])), reverse("enrollment", args=[e.pk]))

    def test_pay_search_finds_full_name_only_in_own_branch(self):
        self.login(self.k1)
        self.client.post(reverse("enroll"), {"last_name": "Aliyev", "first_name": "Vali", "group": self.g101.pk, "method": "cash", "discount": "0"})
        url = reverse("pay-search")
        self.assertEqual(self.client.get(url).status_code, 200)
        for q, n in (("vali aliyev", 1), ("Aliyev Vali", 1), ("101", 1), ("karim", 0)):
            self.assertEqual(len(self.client.get(url, {"q": q}).context["rows"]), n, q)
            self.assertEqual(len(self.client.get(reverse("students"), {"q": q}).context["rows"]), n, q)
        self.login(self.k2)
        self.assertEqual(len(self.client.get(url, {"q": "aliyev"}).context["rows"]), 0)

    def test_notices_follow_role(self):
        def texts(user):
            self.login(user)
            return {n["text"]: n["count"] for n in self.client.get(reverse("students")).context["notices"]}
        self.assertEqual(texts(self.k1), {})
        self.client.post(reverse("enroll"), {"last_name": "A", "first_name": "B", "group": self.g101.pk, "first_payment": "2000000",
                                             "method": "cash", "discount": "0"})
        self.client.post(reverse("cash"), {"action": "send", "snd-destination": "central", "snd-amount": "500000"})
        self.assertEqual(texts(self.cc), {"Kelgan pulni qabul qilish": 1})
        self.assertEqual(texts(self.buh), {"Yangi o'quvchilarni tekshirish": 1, "Kelgan pulni tasdiqlash": 1})
        self.assertEqual(texts(self.director), {})
        self.login(self.buh)
        self.client.post(reverse("review-action", args=[Enrollment.objects.get().pk]), {"decision": "held", "comment": "Pasport yo'q"})
        self.assertEqual(texts(self.k1), {"Buxgalter qaytargan o'quvchilar": 1})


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
        # Direktor sozlaydi va ko'radi, lekin tasdiqlamaydi.
        self.assertTrue(u.can("settings") and u.can("reports"))
        self.assertFalse(u.can("approve") or u.can("central_cash"))
        self.assertTrue(Branch.objects.get(is_central=True))
        # ikkinchi marta ochilmaydi
        self.client.logout()
        self.assertEqual(self.client.get(reverse("first-run")).status_code, 302)
        self.assertEqual(self.client.get(reverse("login")).status_code, 200)


class AccountantHomeTests(TestCase):
    """Bosh buxgalter bosh sahifasi: diagrammalar va bitta tasdiqlash ro'yxati."""

    login = WebFlowTests.login

    def setUp(self):
        WebFlowTests.setUp(self)
        from apps.finance.services import _post
        self.cash = get_account(self.central, CashAccount.Kind.CENTRAL_CASH)
        self.fund = lambda n: _post(self.cash, Decimal(n), self.g101, self.buh)

    def page(self):
        self.login(self.buh)
        r = self.client.get(reverse("accounting"))
        self.assertEqual(r.status_code, 200)
        return r

    def test_empty_database(self):
        r = self.page()
        self.assertContains(r, "Hali pul harakati yo'q")
        self.assertContains(r, "tasdiq kutayotgan ish yo'q")

    def test_supplier_aging_uses_oldest_bill_first(self):
        from datetime import timedelta
        from django.utils import timezone
        from apps.finance.models import Expense, Supplier, SupplierBill
        from apps.finance.reports import supplier_aging
        today = timezone.localdate()
        s, over = Supplier.objects.create(name="Elektr"), Supplier.objects.create(name="Internet")
        for amount, due in ((100, -3), (200, 7), (300, 8), (50, None)):
            SupplierBill.objects.create(supplier=s, amount=amount, date=today, due_date=None if due is None else today + timedelta(days=due))
        SupplierBill.objects.create(supplier=over, amount=10, date=today)
        for sup, amount in ((s, 130), (over, 25)):
            Expense.objects.create(account=self.cash, supplier=sup, amount=amount, date=today, created_by=self.buh, status="approved")
        a = supplier_aging(today)
        self.assertEqual({b["key"]: (b["sum"], b["count"]) for b in a["buckets"]}, {"week": (170, 1), "later": (300, 1), "none": (50, 1)})
        self.assertEqual(a["advance"], 15)
        self.assertEqual(sum(b["sum"] for b in a["buckets"]) - a["advance"], s.debt + over.debt)
        self.assertEqual(self.page().context["suppliers_debt"], s.debt + over.debt)

    def test_charts_match_director_numbers(self):
        from django.utils import timezone
        from apps.finance.models import Expense, ExpenseCategory
        from apps.finance.reports import period_summary
        from apps.finance.services import decide_spend, receive_payment, record_expense
        from apps.students.models import Student
        self.fund(5_000_000)
        today = timezone.localdate()
        for i in range(7):
            x = record_expense(account=self.cash, amount=Decimal(100_000 * (i + 1)), user=self.cc, date=today,
                               category=ExpenseCategory.objects.create(name=f"Tur {i}"), comment="x")
            if i:
                decide_spend(expense=x, user=self.buh, approve=True)
        e = Enrollment.objects.create(student=Student.objects.create(last_name="A", first_name="B"), group=self.g101, price=4_000_000, date=today, created_by=self.k1)
        receive_payment(enrollment=e, amount=1_500_000, method="cash", user=self.k1)
        c = self.page().context
        total = period_summary(today.replace(day=1), today)["total"]
        self.assertEqual((c["flow"][-1]["income"], c["flow"][-1]["expense"]), (total["income"], total["expense"]))
        self.assertEqual((total["income"], total["expense"]), (1_500_000, 2_700_000))
        self.assertEqual((c["types_total"], len(c["types"]), c["types"][-1]["name"]), (2_700_000, 5, "Boshqalar"))
        self.assertEqual(c["money_total"], sum(a.balance for a in CashAccount.objects.all()))
        self.assertEqual(c["students_debt"], sum(r["sum"] for r in c["branch_debts"]))
        self.assertEqual(Expense.objects.filter(status="pending").count(), 1)

    def test_every_waiting_task_is_listed_and_works(self):
        from apps.finance.models import Expense, Payment
        from apps.finance.services import receive_payment, record_expense, request_expense, request_refund, send_deposit, send_to_central
        from apps.students.models import Student
        CashAccount.objects.create(branch=self.central, kind=CashAccount.Kind.CENTRAL_BANK, name="Asosiy")
        self.fund(5_000_000)
        e = Enrollment.objects.create(student=Student.objects.create(last_name="Aliyev", first_name="Vali"), group=self.g101, price=4_000_000,
                                      date=date(2026, 12, 1), created_by=self.k1)
        receive_payment(enrollment=e, amount=1_000_000, method="cash", user=self.k1)
        card = receive_payment(enrollment=e, amount=700_000, method="card", user=self.k1)
        request_refund(enrollment=e, amount=100_000, reason="ketdi", user=self.k1)
        t = send_to_central(branch=self.b1, amount=600_000, user=self.k1)
        request_expense(branch=self.b1, amount=50_000, purpose="Qog'oz", user=self.k1)
        x = record_expense(account=self.cash, amount=Decimal(90_000), user=self.cc, date=date(2026, 12, 2), comment="Yoqilg'i")
        send_deposit(branch=self.b2, amount=40_000, user=self.cc)
        r = self.page()
        c = r.context
        self.assertEqual((c["waiting"], len(c["tasks"]) + len(c["more_tasks"])), (6, 6))
        self.assertEqual(c["tasks"][0]["obj"], e)
        self.assertContains(r, "Filial qabul qilishi kerak")
        self.assertContains(r, "Yana 1 ta ishni")
        for task in c["tasks"] + c["more_tasks"]:
            if not task.get("review"):
                self.assertRedirects(self.client.post(task["url"], {"action": task["yes"], "next": reverse("accounting")}), reverse("accounting"))
        for obj, status in ((card, Payment.Status.CONFIRMED), (x, Expense.Status.APPROVED), (t, CashTransfer.Status.ACCEPTED)):
            obj.refresh_from_db()
            self.assertEqual(obj.status, status)
        self.assertEqual(self.page().context["waiting"], 1)
