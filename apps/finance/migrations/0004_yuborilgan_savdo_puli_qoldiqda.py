from django.db import migrations
from django.db.models import Sum


def restore_in_transit(apps, schema_editor):
    """Eski qoida: savdo puli yuborilganda darhol yechilardi. Yangi qoida: qabul qilinguncha qoldiqda turadi.

    Hozir yo'lda turgan o'tkazmalar uchun yechilgan summa teskari yozuv bilan qaytariladi (jurnal o'chirilmaydi).
    """
    CashTransfer = apps.get_model("finance", "CashTransfer")
    LedgerEntry = apps.get_model("finance", "LedgerEntry")
    for t in CashTransfer.objects.filter(status="in_transit", kind__in=["handover", "collection"]):
        net = LedgerEntry.objects.filter(account_id=t.from_account_id, doc_type="cashtransfer", doc_id=t.pk).aggregate(s=Sum("amount"))["s"] or 0
        if net < 0:
            LedgerEntry.objects.create(account_id=t.from_account_id, amount=-net, doc_type="cashtransfer", doc_id=t.pk,
                                       comment="Tasdiqlanguncha savdo kassasida turadi", created_by_id=t.sent_by_id)


class Migration(migrations.Migration):
    dependencies = [("finance", "0003_kassa_nomlari")]
    operations = [migrations.RunPython(restore_in_transit, migrations.RunPython.noop)]
