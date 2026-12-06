"""Sinab ko'rish uchun namunaviy ma'lumot: 4 filial, guruhlar, o'quvchilar, to'lovlar.

python manage.py demo_data   (faqat bo'sh bazada; barcha foydalanuvchilar paroli: demo12345)
"""

from datetime import date, timedelta

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.accounts.models import Branch, Role, User
from apps.finance import services
from apps.finance.models import ExpenseCategory, PaymentMethod, Supplier, SupplierBill
from apps.students.models import Category, Enrollment, Group, Student


class Command(BaseCommand):
    help = "Bo'sh bazaga namunaviy ma'lumot qo'shadi"

    @transaction.atomic
    def handle(self, *args, **opts):
        if Branch.objects.exists():
            raise CommandError("Baza bo'sh emas.")
        central = Branch.objects.create(name="Markaziy ofis", is_central=True)
        branches = [Branch.objects.create(name=f"Filial {i}") for i in range(1, 5)]
        pw = "demo12345"
        director = User.objects.create_user("direktor", password=pw, role=Role.default("director"), branch=central, first_name="Bosh", last_name="Direktor", is_staff=True, is_superuser=True)
        cc = User.objects.create_user("markaz", password=pw, role=Role.default("central_cashier"), branch=central, first_name="Markaziy", last_name="Kassir")
        cashiers = [User.objects.create_user(f"kassir{i}", password=pw, role=Role.default("branch_cashier"), branch=b, first_name="Kassir", last_name=str(i)) for i, b in enumerate(branches, 1)]
        cats = {c: Category.objects.create(code=c, default_price=p) for c, p in [("A", 2_500_000), ("B", 4_000_000), ("BC", 5_500_000), ("C", 6_000_000)]}
        for name in ["Yoqilg'i", "Ehtiyot qismlar", "Mashina ta'miri", "Kommunal to'lovlar"]:
            ExpenseCategory.objects.create(name=name)
        names = [("Aliyev", "Vali"), ("Karimov", "Anvar"), ("Rahimova", "Dilnoza"), ("Tursunov", "Bekzod"), ("Yusupova", "Madina"), ("Ergashev", "Jasur")]
        start = date(2026, 12, 10)
        n = 0
        for i, (b, cashier) in enumerate(zip(branches, cashiers)):
            for j, code in enumerate(["B", "BC" if i % 2 else "A"]):
                g = Group.objects.create(number=str(101 + i * 2 + j), branch=b, category=cats[code], start_date=start + timedelta(days=7 * j), price=cats[code].default_price)
                for k in range(3):
                    last, first = names[n % len(names)]
                    n += 1
                    st = Student.objects.create(last_name=last, first_name=first, phone=f"+99890{n:07d}")
                    e = Enrollment.objects.create(student=st, group=g, price=g.price, date=start - timedelta(days=5), created_by=cashier)
                    services.receive_payment(enrollment=e, amount=g.price * (k + 1) / 4, method=PaymentMethod.CASH, user=cashier)
            if i < 2:
                t = services.send_to_central(branch=b, amount=3_000_000, user=cashier, courier="Haydovchi")
                if i == 0:
                    services.accept_transfer(transfer=t, user=cc)
        services.receive_payment(enrollment=Enrollment.objects.first(), amount=1_000_000, method=PaymentMethod.TERMINAL, user=cashiers[0])
        services.request_expense(branch=branches[1], amount=800_000, purpose="Yoqilg'i, 2 ta mashina", user=cashiers[1])
        for name, service, debt in [("Yoqilg'i shoxobchasi", "Yoqilg'i", 4_200_000), ("Avto ehtiyot qismlar", "Ehtiyot qismlar", 1_750_000), ("Usta servis", "Mashina ta'miri", 2_300_000)]:
            s = Supplier.objects.create(name=name, service=service)
            SupplierBill.objects.create(supplier=s, amount=debt, date=start - timedelta(days=20))
        self.stdout.write(self.style.SUCCESS(f"Tayyor. Loginlar: direktor, markaz, kassir1..kassir4 · parol: {pw}"))
