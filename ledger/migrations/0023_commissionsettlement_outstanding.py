"""پورسانت‌های قدیمی/برج: مبلغ دریافت‌شده و عنوان، تا طلب پرداخت‌نشده معلوم شود."""

import re
from decimal import Decimal

from django.db import migrations, models

PERSIAN_DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")


def forwards(apps, schema_editor):
    CommissionSettlement = apps.get_model("ledger", "CommissionSettlement")
    for row in CommissionSettlement.objects.all():
        note = row.note or ""
        match = re.search(r"(?:کمیسیون|پورسانت)\s*برج\s*([0-9۰-۹]+)", note)
        if match:
            number = match.group(1).translate(PERSIAN_DIGITS)
            row.title = f"پورسانت برج {number}"
        elif not row.title:
            row.title = "پورسانت قدیمی"
        # این مبالغ پیش‌تر «دریافتی» فرض می‌شدند؛ حالا دریافت‌شده صفر است تا
        # تا وقتی کاربر تسویه را ثبت نکند، به‌عنوان طلب پرداخت‌نشده بمانند.
        row.amount_paid = Decimal("0.00")
        row.save(update_fields=["title", "amount_paid"])


class Migration(migrations.Migration):
    dependencies = [("ledger", "0022_dual_mode_friday_commission")]

    operations = [
        migrations.AddField(
            model_name="commissionsettlement",
            name="title",
            field=models.CharField(blank=True, max_length=120, verbose_name="عنوان"),
        ),
        migrations.AddField(
            model_name="commissionsettlement",
            name="amount_paid",
            field=models.DecimalField(
                decimal_places=2,
                default=Decimal("0.00"),
                max_digits=18,
                verbose_name="دریافت‌شده",
            ),
        ),
        migrations.RunPython(forwards, migrations.RunPython.noop),
    ]
