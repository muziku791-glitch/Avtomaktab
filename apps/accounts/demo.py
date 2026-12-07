"""Test (namunaviy) ma'lumotlar: yuklash va to'liq tozalash.

Yuklash: 4 filial, ustozlar, guruhlar (101 B va h.k.), ~190 o'quvchi, oxirgi ~2,5 oylik to'lovlar,
markazga topshirishlar, xarajat so'rovlari, xizmatchilarga qarzlar, tabel va maosh.
Barcha amallar haqiqiy pul qoidalari (apps.finance.services) orqali o'tadi, keyin sanalari orqaga suriladi.

Tozalash: barcha ish ma'lumotlarini (o'quvchi, guruh, kassa, xarajat, ustoz, filial...) va test loginlarini
o'chiradi. Haqiqiy direktor hisobi, rollar va markaziy ofis qoladi. Faqat test ma'lumoti yuklangan
bo'lsa ishlaydi (DemoDataset yozuvi), shuning uchun haqiqiy bazani bu bilan o'chirib bo'lmaydi.
"""

import random
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from apps.accounts.models import Branch, DemoDataset, Role, User

PASSWORD = "demo12345"

BRANCHES = [
    ("Chilonzor filiali", "Toshkent, Chilonzor tumani, Bunyodkor ko'chasi 12", "+998 71 200 11 01"),
    ("Yunusobod filiali", "Toshkent, Yunusobod tumani, Amir Temur ko'chasi 108", "+998 71 200 11 02"),
    ("Sergeli filiali", "Toshkent, Sergeli tumani, Yangi Sergeli ko'chasi 5", "+998 71 200 11 03"),
    ("Olmazor filiali", "Toshkent, Olmazor tumani, Qorasaroy ko'chasi 41", "+998 71 200 11 04"),
]
CATEGORIES = [("A", 2_500_000, 2), ("B", 4_200_000, 3), ("BC", 5_800_000, 4), ("C", 6_200_000, 4), ("D", 7_500_000, 5)]
# Har filial uchun guruhlar: (raqam oxiri, toifa, necha kun oldin boshlangan, holat)
GROUP_PLAN = [
    (1, "B", 95, "finished"),
    (2, "B", 50, "studying"),
    (3, "BC", 30, "studying"),
    (4, "B", -10, "open"),
]
EXTRA_GROUPS = {0: (5, "A", 40, "studying"), 2: (5, "C", 45, "studying"), 3: (5, "D", 25, "studying")}

MALE = ["Jasur", "Bekzod", "Sardor", "Otabek", "Javohir", "Shohruh", "Doniyor", "Akmal", "Sherzod", "Ulug'bek",
        "Rustam", "Anvar", "Bobur", "Islom", "Jahongir", "Farrux", "Elyor", "Sanjar", "Abbos", "Diyorbek",
        "Asadbek", "Mirjalol", "Behruz", "Temur", "Nodir", "Azizbek", "Shoxjahon", "Lazizbek", "Ravshan", "Muhammadali"]
FEMALE = ["Dilnoza", "Madina", "Nilufar", "Gulnora", "Shahnoza", "Malika", "Zarina", "Kamola", "Sevara", "Nigora",
          "Feruza", "Mohira", "Dildora", "Munisa", "Sabina", "Gulasal", "Maftuna", "Nodira", "Barno", "Laylo"]
LAST = ["Aliyev", "Karimov", "Rahimov", "Tursunov", "Yusupov", "Ergashev", "Abdullayev", "Normatov", "Qodirov",
        "Saidov", "Xolmatov", "Ismoilov", "Mahmudov", "Rasulov", "Nazarov", "Sobirov", "Jo'rayev", "Hamidov",
        "Usmonov", "Mirzayev", "Toshpo'latov", "Fayzullayev", "Bozorov", "Haydarov", "Sultonov", "Raximberdiyev"]
FATHERS = ["Anvar", "Baxtiyor", "Karim", "Rustam", "Shavkat", "Alisher", "Farhod", "Ilhom", "Murod", "Odil",
           "Qahramon", "Ravshan", "Sobir", "Tohir", "Umid", "Zafar"]
TEACHERS = [
    "Qodirov Bahodir Ilhomovich", "Saidov Murod Akramovich", "Nazarov Sherzod Toirovich",
    "Ergashev Olim Raximovich", "Xolmatov Dilshod Anvarovich", "Rasulov Abdug'ani Salimovich",
    "Usmonov Farhod Botirovich", "Bozorov Shuhrat Hamidovich", "Mirzayev Akbar Valijonovich",
    "Haydarov Jamshid Erkinovich", "Sultonov Rustam Karimovich", "Hamidov Ziyod Nurmatovich",
]
SUPPLIERS = [
    ("Mustang Oil yoqilg'i shoxobchasi", "Yoqilg'i", "Yoqilg'i", "305112233"),
    ("Avto Detal Servis MChJ", "Ehtiyot qismlar", "Ehtiyot qismlar", "306445566"),
    ("Usta Rahim avtoservis", "Mashina ta'miri", "Mashina ta'miri", "307778899"),
    ("Toshkent shahar elektr tarmoqlari", "Kommunal", "Kommunal to'lovlar", "200933311"),
    ("Ijara: Chilonzor bino egasi", "Ijara", "Ijara", "308001122"),
]
EXPENSE_CATEGORIES = ["Ish haqi", "Soliqlar", "Yoqilg'i", "Ehtiyot qismlar", "Mashina ta'miri", "Kommunal to'lovlar", "Ijara", "Kanselyariya", "Boshqa"]
EXPENSE_IDEAS = [
    ("Yoqilg'i", "Yoqilg'i: o'quv mashinalari uchun", (600_000, 1_500_000)),
    ("Ehtiyot qismlar", "Tormoz kolodkalari va moy almashtirish", (400_000, 1_200_000)),
    ("Mashina ta'miri", "Nexia: debrizka va xodovoy ta'miri", (800_000, 2_500_000)),
    ("Kommunal to'lovlar", "Elektr va gaz to'lovi", (300_000, 900_000)),
    ("Kanselyariya", "Qog'oz, kartrij, shartnoma blankalari", (150_000, 400_000)),
]


class DemoError(Exception):
    pass


def is_loaded() -> bool:
    return DemoDataset.objects.exists()


def has_business_data() -> bool:
    from apps.finance.models import LedgerEntry
    from apps.students.models import Group, Student

    return (
        Branch.objects.filter(is_central=False).exists()
        or Group.objects.exists()
        or Student.objects.exists()
        or LedgerEntry.objects.exists()
    )


def can_load() -> bool:
    return not is_loaded() and not has_business_data()


# --- yuklash ---------------------------------------------------------------------

def load(seed: int = 7) -> dict:
    """Bo'sh bazaga test ma'lumotlarini yuklaydi. Telegram xabarlari yuborilmaydi."""
    if is_loaded():
        raise DemoError("Test ma'lumotlari allaqachon yuklangan.")
    if has_business_data():
        raise DemoError("Bazada allaqachon ish ma'lumotlari bor (filial, guruh yoki o'quvchi). Test ma'lumotlari faqat bo'sh bazaga yuklanadi.")
    from apps.finance import notify

    with notify.muted():
        return _Loader(seed).run()


class _Loader:
    def __init__(self, seed):
        self.rnd = random.Random(seed)
        self.today = timezone.localdate()
        self.usernames = []

    # yordamchilar
    def dt(self, day, hour=None):
        hour = self.rnd.randint(9, 18) if hour is None else hour
        when = timezone.make_aware(datetime.combine(day, time(hour, self.rnd.randint(0, 59))))
        now = timezone.now()
        return min(when, now - timedelta(minutes=self.rnd.randint(5, 90)))

    def money(self, lo, hi, step=50_000):
        return Decimal(self.rnd.randrange(lo // step, hi // step + 1) * step)

    def backdate(self, since_id, when, obj=None, **fields):
        from apps.finance.models import LedgerEntry

        LedgerEntry.objects.filter(id__gt=since_id).update(created_at=when)
        if obj is not None and fields:
            type(obj).objects.filter(pk=obj.pk).update(**{f: when for f in fields})

    def last_entry_id(self):
        from apps.finance.models import LedgerEntry

        return LedgerEntry.objects.order_by("-id").values_list("id", flat=True).first() or 0

    def user(self, username, role_code, branch, first, last, phone="", **extra):
        if User.objects.filter(username=username).exists():
            raise DemoError(f"'{username}' logini bazada allaqachon bor. Uni o'zgartiring yoki o'chiring, keyin qayta urinib ko'ring.")
        u = User.objects.create_user(username, password=PASSWORD, role=Role.default(role_code), branch=branch,
                                     first_name=first, last_name=last, phone=phone, **extra)
        self.usernames.append(username)
        return u

    @transaction.atomic
    def run(self) -> dict:
        from apps.finance.models import ExpenseCategory

        for code in ("director", "central_cashier", "accountant", "branch_manager", "branch_cashier", "teacher"):
            Role.default(code)
        self.central = Branch.objects.filter(is_central=True).first() or Branch.objects.create(
            name="Markaziy ofis", is_central=True, address="Toshkent, Mirobod tumani, Shahrisabz ko'chasi 3", phone="+998 71 200 11 00")
        self.branches = [Branch.objects.create(name=n, address=a, phone=p) for n, a, p in BRANCHES]

        self.director = User.objects.filter(is_active=True, role__can_approve=True).first() or User.objects.filter(is_active=True, is_superuser=True).first()
        if self.director is None:
            self.director = self.user("direktor", "director", self.central, "Bosh", "Direktor", "+998 90 100 00 01", is_staff=True, is_superuser=True)
        self.cc = self.user("markaz", "central_cashier", self.central, "Nodira", "Karimova", "+998 90 100 00 02")
        self.user("buxgalter", "accountant", self.central, "Gulnora", "Saidova", "+998 90 100 00 03")
        self.cashiers = [
            self.user(f"kassir{i}", "branch_cashier", b, first, last, f"+998 90 100 00 1{i}")
            for i, (b, (first, last)) in enumerate(zip(self.branches, [("Malika", "Yusupova"), ("Shahnoza", "Rahimova"), ("Zarina", "Ergasheva"), ("Kamola", "Tursunova")]), 1)
        ]
        self.user("menejer1", "branch_manager", self.branches[0], "Akmal", "Normatov", "+998 90 100 00 21")

        self.cats = {c: self._category(c, p, m) for c, p, m in CATEGORIES}
        self.exp_cats = {n: ExpenseCategory.objects.get_or_create(name=n)[0] for n in EXPENSE_CATEGORIES}
        self._teachers()
        self._groups()
        self._students()
        self._simulate_money()
        self._finish_paid()
        self._suppliers()
        self._refunds_and_transfers()
        self._timesheet()
        DemoDataset.objects.create(usernames=self.usernames)
        return self.summary()

    def _category(self, code, price, months):
        from apps.students.models import Category

        return Category.objects.create(code=code, default_price=price, duration_months=months)

    def _teachers(self):
        from apps.staff.models import Employee

        self.teachers = {b.id: [] for b in self.branches}
        for i, name in enumerate(TEACHERS):
            b = self.branches[i % len(self.branches)]
            emp = Employee.objects.create(
                full_name=name, position="Ustoz (amaliy haydash)" if i % 3 else "Ustoz (nazariya)", branch=b,
                hired_on=self.today - timedelta(days=self.rnd.randint(200, 900)),
                pay_type=Employee.PayType.MONTHLY if i % 4 else Employee.PayType.DAILY,
                rate=self.money(4_000_000, 6_500_000, 100_000) if i % 4 else Decimal(220_000),
            )
            self.teachers[b.id].append(emp)

    def _groups(self):
        from apps.students.models import Group

        self.groups = []
        for bi, b in enumerate(self.branches):
            plan = list(GROUP_PLAN) + ([EXTRA_GROUPS[bi]] if bi in EXTRA_GROUPS else [])
            for k, code, ago, status in plan:
                cat = self.cats[code]
                start = self.today - timedelta(days=ago)
                end = start + timedelta(days=30 * cat.duration_months)
                if status == "finished":
                    end = self.today - timedelta(days=5)
                g = Group.objects.create(
                    number=f"{bi + 1}0{k}", branch=b, category=cat, start_date=start, end_date=end,
                    price=cat.default_price, teacher=self.teachers[b.id][(k - 1) % len(self.teachers[b.id])], status=status,
                )
                self.groups.append(g)

    def _students(self):
        from apps.students.models import Enrollment, Student

        self.enrollments = []
        used = set()
        n = 0
        for g in self.groups:
            size = {"finished": 12, "studying": self.rnd.randint(11, 15), "open": self.rnd.randint(6, 9)}[g.status]
            for _ in range(size):
                female = self.rnd.random() < 0.3
                while True:
                    last = self.rnd.choice(LAST)
                    first = self.rnd.choice(FEMALE if female else MALE)
                    if (last, first) not in used:
                        used.add((last, first))
                        break
                n += 1
                father = self.rnd.choice(FATHERS)
                st = Student.objects.create(
                    last_name=last + ("a" if female else ""), first_name=first,
                    middle_name=father + ("ovna" if female else "ovich"),
                    phone=f"+998 {self.rnd.choice([90, 91, 93, 94, 97, 99, 33, 88])} {self.rnd.randint(100, 999)} {self.rnd.randint(10, 99)} {self.rnd.randint(10, 99)}",
                    birth_date=self.today - timedelta(days=self.rnd.randint(18 * 365, 45 * 365)),
                    passport=f"A{self.rnd.choice('ABCDE')}{self.rnd.randint(1000000, 9999999)}",
                    pinfl=str(self.rnd.randint(3 * 10**13, 6 * 10**13 - 1)),
                    address=f"Toshkent, {g.branch.name.split()[0]} tumani",
                )
                # Qabul guruh boshlanishidan 0..20 kun oldin; ochiq guruhga oxirgi 3 hafta ichida
                lead = self.rnd.randint(0, 20)
                enr_date = min(g.start_date - timedelta(days=lead), self.today - timedelta(days=self.rnd.randint(0, 3)))
                discount = Decimal(self.rnd.choice([0, 0, 0, 0, 200_000, 300_000]))
                e = Enrollment.objects.create(
                    student=st, group=g, price=g.price, discount=discount, date=enr_date,
                    contract_number=f"{g.number}-{n:04d}", created_by=self.cashier_for(g.branch),
                )
                Student.objects.filter(pk=st.pk).update(created_at=self.dt(enr_date))
                self.enrollments.append(e)

    def cashier_for(self, branch):
        return self.cashiers[self.branches.index(branch)]

    def _payment_plan(self, e):
        """O'quvchi to'lovlari: (sana, summa, usul). Ba'zilari to'liq to'lagan, ko'pchilik qisman, ba'zilari qarzdor."""
        from apps.finance.models import PaymentMethod

        g = e.group
        due = e.total_due
        if g.status == "finished":
            share = self.rnd.choice([1, 1, 1, 1, 1, 1, 0.75, 0.5])
        elif g.status == "open":
            share = self.rnd.choice([0, 0.25, 0.25, 0.5, 0.5, 1])
        else:
            share = self.rnd.choice([0.25, 0.5, 0.5, 0.75, 0.75, 1, 1])
        total = (due * Decimal(share) / 50_000).quantize(Decimal(1)) * 50_000
        if total <= 0:
            return []
        parts = 1 if total <= 1_200_000 else self.rnd.randint(2, 4)
        plan, left = [], total
        day = e.date
        for i in range(parts):
            amount = left if i == parts - 1 else (total / parts / 50_000).quantize(Decimal(1)) * 50_000
            if day > self.today:
                break
            method = PaymentMethod.CASH if self.rnd.random() < 0.75 else self.rnd.choice([PaymentMethod.TERMINAL, PaymentMethod.CARD, PaymentMethod.BANK_TRANSFER])
            plan.append((day, amount, method))
            left -= amount
            day = day + timedelta(days=self.rnd.randint(18, 35))
        return plan

    def _simulate_money(self):
        """Kunma-kun: to'lovlar, shanba kuni markazga topshirish, xarajat so'rovlari."""
        from apps.finance import services
        from apps.finance.models import CashAccount, Payment, PaymentMethod

        events = {}
        for e in self.enrollments:
            for day, amount, method in self._payment_plan(e):
                events.setdefault(day, []).append((e, amount, method))
        start = min(events) if events else self.today
        expense_days = {self.today - timedelta(days=d) for d in (52, 41, 33, 24, 17, 10, 6, 3, 1)}
        self.pending_bank = []
        day = start
        while day <= self.today:
            for e, amount, method in events.get(day, []):
                cashier = self.cashier_for(e.group.branch)
                since = self.last_entry_id()
                when = self.dt(day)
                p = services.receive_payment(enrollment=e, amount=amount, method=method, user=cashier,
                                             receipt_number=str(self.rnd.randint(100000, 999999)) if method != PaymentMethod.CASH else "")
                self.backdate(since, when, p, created_at=True, confirmed_at=True)
                if method != PaymentMethod.CASH:
                    # Markaz bank ko'chirmasini 1-2 kunda tasdiqlaydi; oxirgi kunlardagilar kutib turadi
                    if (self.today - day).days >= 2:
                        since = self.last_entry_id()
                        services.confirm_bank_payment(payment=p, user=self.cc, approve=self.rnd.random() > 0.04)
                        conf = self.dt(day + timedelta(days=1), 11)
                        Payment.objects.filter(pk=p.pk).update(confirmed_at=conf)
                        self.backdate(since, conf)
                    else:
                        Payment.objects.filter(pk=p.pk).update(confirmed_at=None)
            if day.weekday() == 5:  # shanba: filiallar markazga topshiradi
                for bi, b in enumerate(self.branches):
                    acc = services.get_account(b, CashAccount.Kind.BRANCH_INCOME)
                    amount = (Decimal(acc.balance) * Decimal("0.9") / 100_000).quantize(Decimal(1), rounding="ROUND_FLOOR") * 100_000
                    if amount <= 0:
                        continue
                    last_week = (self.today - day).days < 7
                    since = self.last_entry_id()
                    t = services.send_to_central(branch=b, amount=amount, user=self.cashiers[bi],
                                                 courier=self.rnd.choice(["Filial menejeri", "Kassirning o'zi", "Haydovchi Sardor"]))
                    self.backdate(since, self.dt(day, 17), t, sent_at=True)
                    if last_week and bi in (1, 3):
                        continue  # yo'lda qoladi: markaz hali "Qabul qildim" bosmagan
                    since = self.last_entry_id()
                    shortage = Decimal(50_000) if (bi == 2 and not last_week and day.day < 8) else None
                    services.accept_transfer(transfer=t, user=self.cc, received_amount=(amount - shortage) if shortage else None)
                    self.backdate(since, self.dt(day + timedelta(days=2), 10), t, accepted_at=True)
            if day in expense_days:
                self._expense_round(day)
            if day != start and day.day in (5, 20, 15):
                self._central_expense(day)
            day += timedelta(days=1)

    def _finish_paid(self):
        """Tugagan guruhda to'liq to'laganlar "Tugatdi" holatiga o'tadi; qarzdorlar faol qoladi."""
        from apps.students.models import Enrollment

        done = [e.pk for e in self.enrollments if e.group.status == "finished" and e.debt <= 0]
        Enrollment.objects.filter(pk__in=done).update(status=Enrollment.Status.FINISHED)

    def _expense_round(self, day):
        """Har bir xarajat: filial so'raydi -> direktor tasdiqlaydi -> markaz pul beradi -> filial qabul qiladi -> sarf yoziladi."""
        from apps.finance import services
        from apps.finance.models import CashAccount, ExpenseRequest

        age = (self.today - day).days
        bi = self.rnd.randrange(len(self.branches))
        b, cashier = self.branches[bi], self.cashiers[bi]
        cat, purpose, (lo, hi) = self.rnd.choice(EXPENSE_IDEAS)
        amount = self.money(lo, hi)
        since = self.last_entry_id()
        req = services.request_expense(branch=b, amount=amount, purpose=purpose, user=cashier, category=self.exp_cats[cat])
        self.backdate(since, self.dt(day, 10), req, requested_at=True)
        if age <= 1:
            return  # direktor hali ko'rmagan
        approve = self.rnd.random() > 0.15
        services.decide_expense(request=req, user=self.director, approve=approve,
                                comment="" if approve else "Hozircha kerak emas, keyingi oyga qoldiring")
        ExpenseRequest.objects.filter(pk=req.pk).update(decided_at=self.dt(day, 15))
        if not approve or age <= 3:
            return  # tasdiqlangan, lekin markaz hali pul bermagan
        central_cash = services.get_account(self.central, CashAccount.Kind.CENTRAL_CASH)
        if Decimal(central_cash.balance) < amount:
            return
        since = self.last_entry_id()
        t = services.fund_expense(request=req, user=self.cc)
        self.backdate(since, self.dt(day + timedelta(days=1), 11), t, sent_at=True)
        if age <= 6:
            return  # pul yo'lda
        since = self.last_entry_id()
        services.accept_transfer(transfer=t, user=cashier)
        self.backdate(since, self.dt(day + timedelta(days=1), 16), t, accepted_at=True)
        acc = services.get_account(b, CashAccount.Kind.BRANCH_EXPENSE)
        spent = amount if self.rnd.random() < 0.7 else amount - 100_000
        since = self.last_entry_id()
        services.record_expense(account=acc, amount=spent, user=cashier, date=day + timedelta(days=2),
                                category=self.exp_cats[cat], comment=purpose)
        self.backdate(since, self.dt(day + timedelta(days=2)))

    def _central_expense(self, day):
        """Markazning o'z xarajatlari: 5-sanada oylik, 20-sanada avans (naqd kassadan), 15-sanada soliq (bankdan)."""
        from apps.finance import services
        from apps.finance.models import CashAccount
        from apps.staff.models import Employee

        if day.day == 15:
            acc, cat = services.get_account(self.central, CashAccount.Kind.CENTRAL_BANK), "Soliqlar"
            amount, comment = self.money(6_000_000, 11_000_000, 100_000), f"Soliq va ijtimoiy to'lovlar ({day:%m.%Y})"
        else:
            fund = sum((e.rate if e.pay_type == Employee.PayType.MONTHLY else e.rate * 26) for e in Employee.objects.all())
            share = Decimal("0.6") if day.day == 5 else Decimal("0.4")
            month = (day.replace(day=1) - timedelta(days=1)) if day.day == 5 else day
            acc, cat = services.get_account(self.central, CashAccount.Kind.CENTRAL_CASH), "Ish haqi"
            amount = (fund * share / 100_000).quantize(Decimal(1)) * 100_000
            comment = f"Ustozlar {'oyligi' if day.day == 5 else 'avansi'} ({month:%m.%Y})"
        if Decimal(acc.balance) < amount:
            return
        since = self.last_entry_id()
        services.record_expense(account=acc, amount=amount, user=self.cc, date=day, category=self.exp_cats[cat], comment=comment)
        self.backdate(since, self.dt(day, 12))

    def _suppliers(self):
        """Tashqi xizmatchilar: hisob-fakturalar va markazdan qisman to'lovlar -> qolgani qarz."""
        from apps.finance import services
        from apps.finance.models import CashAccount, Supplier, SupplierBill

        bank = services.get_account(self.central, CashAccount.Kind.CENTRAL_BANK)
        cash = services.get_account(self.central, CashAccount.Kind.CENTRAL_CASH)
        for i, (name, service, cat, tin) in enumerate(SUPPLIERS):
            s = Supplier.objects.create(name=name, service=service, tin=tin, phone=f"+998 71 23{i} 45 6{i}")
            for k in range(3):
                d = self.today - timedelta(days=60 - k * 25 - i)
                SupplierBill.objects.create(
                    supplier=s, branch=self.branches[(i + k) % len(self.branches)], amount=self.money(1_200_000, 4_800_000, 100_000),
                    date=d, due_date=d + timedelta(days=30), comment=f"Hisob-faktura №{100 + i * 10 + k}",
                )
            billed = sum(b.amount for b in s.bills.all())
            pay = (billed * Decimal(self.rnd.choice([0.3, 0.5, 0.6, 0.8])) / 100_000).quantize(Decimal(1)) * 100_000
            for acc in (bank, cash):
                if pay > 0 and Decimal(acc.balance) >= pay:
                    since = self.last_entry_id()
                    services.record_expense(account=acc, amount=pay, user=self.cc, date=self.today - timedelta(days=12 + i),
                                            category=self.exp_cats[cat], supplier=s, comment=f"{name}: qisman to'lov")
                    self.backdate(since, self.dt(self.today - timedelta(days=12 + i)))
                    break

    def _refunds_and_transfers(self):
        """Pul qaytarish (biri to'langan, biri direktor tasdig'ida) va guruhga o'tkazish."""
        from apps.finance import services
        from apps.finance.models import CashAccount, Refund
        from apps.students.models import Enrollment, GroupTransfer

        studying = [e for e in self.enrollments if e.group.status == "studying" and e.paid > 0]
        self.rnd.shuffle(studying)
        if len(studying) < 3:
            return
        e1, e2, e3 = studying[:3]
        r = services.request_refund(enrollment=e1, amount=min(e1.paid, Decimal(500_000)), reason="Oilaviy sabab: boshqa shaharga ko'chdi", user=self.cashier_for(e1.group.branch))
        r = services.decide_refund(refund=r, user=self.director, approve=True)
        for acc in (services.get_account(self.central, CashAccount.Kind.CENTRAL_CASH), services.get_account(self.central, CashAccount.Kind.CENTRAL_BANK)):
            if Decimal(acc.balance) >= r.approved_amount:
                since = self.last_entry_id()
                services.pay_refund(refund=r, account=acc, user=self.cc)
                self.backdate(since, self.dt(self.today - timedelta(days=8)))
                break
        Refund.objects.filter(pk=r.pk).update(created_at=self.dt(self.today - timedelta(days=10)))
        r2 = services.request_refund(enrollment=e2, amount=min(e2.paid, Decimal(300_000)), reason="Sog'lig'i sababli o'qishni to'xtatdi", user=self.cashier_for(e2.group.branch))
        Refund.objects.filter(pk=r2.pk).update(created_at=self.dt(self.today - timedelta(days=1)))
        target = next((g for g in self.groups if g.branch_id == e3.group.branch_id and g.status == "open"), None)
        if target:
            new = services.transfer_to_group(enrollment=e3, new_group=target, user=self.cashier_for(e3.group.branch), date=self.today - timedelta(days=4))
            Enrollment.objects.filter(pk=new.pk).update(contract_number=(e3.contract_number or "") + "-o'tk")
            GroupTransfer.objects.filter(to_enrollment=new).update(date=self.today - timedelta(days=4))

    def _timesheet(self):
        """Ustozlar uchun oxirgi ~2 oylik tabel (bir nechta kasal/kelmagan kun bilan) va maosh hisobi."""
        from apps.staff.models import Employee, Payroll, Timesheet
        from apps.staff.services import calculate_payroll, fill_timesheet

        first = (self.today.replace(day=1) - timedelta(days=1)).replace(day=1)
        d = first
        while d <= self.today:
            fill_timesheet(d)
            d += timedelta(days=1)
        rows = list(Timesheet.objects.filter(status=Timesheet.Status.WORKED))
        for row in self.rnd.sample(rows, min(len(rows), 14)):
            row.status = self.rnd.choice([Timesheet.Status.SICK, Timesheet.Status.ABSENT])
            row.hours = 0
            row.auto = False
            row.save()
        for emp in Employee.objects.all():
            prev = calculate_payroll(emp, first.year, first.month)
            Payroll.objects.filter(pk=prev.pk).update(advance=(prev.accrued * Decimal("0.4")).quantize(Decimal(1000)), paid=(prev.accrued * Decimal("0.6")).quantize(Decimal(1000)))
            cur = calculate_payroll(emp, self.today.year, self.today.month)
            Payroll.objects.filter(pk=cur.pk).update(advance=(cur.accrued * Decimal("0.3")).quantize(Decimal(1000)))

    def summary(self) -> dict:
        from apps.finance.models import Payment
        from apps.staff.models import Employee
        from apps.students.models import Enrollment, Group

        return {
            "filiallar": len(self.branches),
            "guruhlar": Group.objects.count(),
            "o'quvchilar": Enrollment.objects.count(),
            "ustozlar": Employee.objects.count(),
            "to'lovlar": Payment.objects.count(),
            "loginlar": self.usernames,
        }


# --- tozalash --------------------------------------------------------------------

@transaction.atomic
def clear() -> dict:
    """Test rejimidagi bazani bo'shatadi: barcha ish ma'lumotlari va test loginlari o'chadi.

    Qoladi: test bo'lmagan foydalanuvchilar (haqiqiy direktor), rollar, markaziy ofis.
    """
    marker = DemoDataset.objects.first()
    if marker is None:
        raise DemoError("Test ma'lumotlari yuklanmagan. Bu tugma haqiqiy bazani o'chirmaydi.")
    from apps.finance.models import (
        CashAccount, CashTransfer, Expense, ExpenseCategory, ExpenseRequest, LedgerEntry,
        Payment, PaymentAttachment, Refund, Supplier, SupplierBill,
    )
    from apps.imports.models import ImportJob
    from apps.staff.models import CalendarException, Employee, Payroll, Timesheet, WeeklySchedule
    from apps.students.models import Category, Enrollment, Group, GroupTransfer, Student

    counts = {"o'quvchilar": Student.objects.count(), "to'lovlar": Payment.objects.count(), "guruhlar": Group.objects.count()}
    # Bog'lanish tartibida: avval bolalar, keyin ota yozuvlar.
    for model in (
        LedgerEntry, PaymentAttachment, Payment, Refund, GroupTransfer, Expense, CashTransfer, ExpenseRequest,
        SupplierBill, Supplier, ExpenseCategory, Timesheet, Payroll, ImportJob,
    ):
        model.objects.all().delete()
    Enrollment.objects.all().delete()
    Student.objects.all().delete()
    Group.objects.all().delete()
    Category.objects.all().delete()
    Employee.objects.all().delete()
    CashAccount.objects.all().delete()
    CalendarException.objects.all().delete()
    WeeklySchedule.objects.filter(branch__is_central=False).delete()

    demo_users = User.objects.filter(username__in=marker.usernames)
    counts["test loginlari"] = demo_users.count()
    demo_users.delete()
    central = Branch.objects.filter(is_central=True).first()
    User.objects.exclude(branch=None).exclude(branch__is_central=True).update(branch=central)
    counts["filiallar"] = Branch.objects.filter(is_central=False).count()
    Branch.objects.filter(is_central=False).delete()
    marker.delete()
    DemoDataset.objects.all().delete()
    return counts
