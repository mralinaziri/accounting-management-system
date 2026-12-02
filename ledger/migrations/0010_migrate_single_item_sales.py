from decimal import Decimal

from django.db import migrations


def forwards(apps, schema_editor):
    Sale = apps.get_model("ledger", "Sale")
    SaleItem = apps.get_model("ledger", "SaleItem")
    for sale in Sale.objects.all().iterator():
        if SaleItem.objects.filter(sale_id=sale.pk).exists():
            continue
        SaleItem.objects.create(
            sale_id=sale.pk,
            position=1,
            product_id=sale.product_id,
            product_name=(sale.product_name or "کالای فروش").strip(),
            model=(sale.model or "").strip(),
            quantity=Decimal("1"),
            unit_price=sale.total_amount,
            discount_amount=Decimal("0"),
            notes="",
        )


class Migration(migrations.Migration):
    dependencies = [
        ("ledger", "0009_sale_invoice_discount_saleitem"),
    ]

    operations = [
        # Existing single-item sales become one row with the exact same amount.
        # No amount, installment, payment, or commission field is rewritten here.
        migrations.RunPython(forwards, migrations.RunPython.noop),
    ]
