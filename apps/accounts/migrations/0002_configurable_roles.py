import django.db.models.deletion
from django.db import migrations, models

DEFAULT_ROLES = {
    "director": ("Bosh direktor", ["all_branches", "reports", "approve", "staff", "import_data", "settings"]),
    "central_cashier": ("Markaziy kassir", ["all_branches", "reports", "central_cash", "payments"]),
    "accountant": ("Buxgalter", ["all_branches", "reports", "staff", "import_data"]),
    "branch_manager": ("Filial menejeri", ["payments", "branch_cash"]),
    "branch_cashier": ("Filial kassiri", ["payments", "branch_cash"]),
    "teacher": ("Ustoz / instruktor", []),
}


def create_roles(apps, schema_editor):
    Role = apps.get_model("accounts", "Role")
    User = apps.get_model("accounts", "User")
    by_code = {}
    for code, (name, caps) in DEFAULT_ROLES.items():
        by_code[code] = Role.objects.create(code=code, name=name, **{f"can_{c}": True for c in caps})
    for user in User.objects.all():
        # createsuperuser bilan yaratilgan hisob odatda rahbarniki: uni direktor qilamiz.
        user.role = by_code["director"] if user.is_superuser else by_code.get(user.role_code)
        user.save(update_fields=["role"])


class Migration(migrations.Migration):
    dependencies = [("accounts", "0001_initial")]

    operations = [
        migrations.CreateModel(
            name="Role",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=80, unique=True, verbose_name="Nomi")),
                ("code", models.SlugField(blank=True, editable=False, max_length=40, null=True, unique=True, verbose_name="Tizim kodi")),
                ("can_all_branches", models.BooleanField(default=False, verbose_name="Barcha filiallarni ko'radi")),
                ("can_reports", models.BooleanField(default=False, verbose_name="Rahbar paneli va hisobotlarni ko'radi")),
                ("can_approve", models.BooleanField(default=False, verbose_name="Xarajat va pul qaytarishni tasdiqlaydi")),
                ("can_central_cash", models.BooleanField(default=False, verbose_name="Markaziy kassa: pul qabul qilish, bank to'lovlarini tasdiqlash, xarajat puli berish")),
                ("can_payments", models.BooleanField(default=False, verbose_name="O'quvchi qabul qilish va to'lov olish")),
                ("can_branch_cash", models.BooleanField(default=False, verbose_name="Filial kassasi: markazga topshirish, xarajat so'rash va sarfni yozish")),
                ("can_staff", models.BooleanField(default=False, verbose_name="Ustozlar va tabel")),
                ("can_import_data", models.BooleanField(default=False, verbose_name="Excel'dan ma'lumot yuklash")),
                ("can_settings", models.BooleanField(default=False, verbose_name="Sozlamalar: foydalanuvchilar, rollar, filiallar, guruhlar")),
            ],
            options={"verbose_name": "Rol", "verbose_name_plural": "Rollar", "ordering": ["id"]},
        ),
        migrations.RenameField("user", "role", "role_code"),
        migrations.AddField(
            model_name="user",
            name="role",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="users", to="accounts.role", verbose_name="Rol"),
        ),
        migrations.RunPython(create_roles, migrations.RunPython.noop),
        migrations.RemoveField("user", "role_code"),
    ]
