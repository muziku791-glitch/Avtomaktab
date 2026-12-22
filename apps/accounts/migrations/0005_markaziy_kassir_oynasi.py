from django.db import migrations


def cashier_sees_own_cash(apps, schema_editor):
    """Talab (2026-12-22): markaziy kassir alohida xodim, o'z oynasida ishlaydi; hisobot va foyda direktor va buxgalterda."""
    apps.get_model("accounts", "Role").objects.filter(code="central_cashier").update(can_reports=False)


class Migration(migrations.Migration):
    dependencies = [("accounts", "0004_bosh_buxgalter")]
    operations = [migrations.RunPython(cashier_sees_own_cash, migrations.RunPython.noop)]
