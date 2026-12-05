"""حالت کاری دوگانه، قاعدهٔ پورسانت جمعه و اسنپ‌شات هر فاکتور."""

from decimal import Decimal

from django.db import migrations, models


def forwards(apps, schema_editor):
    from ledger.jalali import to_jalali_date

    AppSettings = apps.get_model("ledger", "AppSettings")
    Sale = apps.get_model("ledger", "Sale")

    for row in AppSettings.objects.all():
        normal = Decimal(str(row.commission_normal or 0))
        own = Decimal(str(row.commission_self or 0))
        if row.commission_mode == "sum":
            # نرخ روز جمعه در حالت «جمع» برابر پایه + درصد خودم بود؛ همین عدد را
            # به شکل صریح در commission_self نگه می‌داریم تا پورسانت‌ها عوض نشوند.
            own = normal + own
        row.commission_mode = "replace"
        row.commission_self = own
        row.operating_mode = "seller"
        row.save(update_fields=["commission_mode", "commission_self", "operating_mode"])

    for sale in Sale.objects.all():
        jdate = to_jalali_date(sale.sale_datetime)
        if jdate is not None:
            sale.invoice_number = f"{jdate.year}-{sale.pk:05d}"
            friday = jdate.weekday() == 6
        else:
            sale.invoice_number = f"{sale.pk:05d}"
            friday = False
        if not sale.seller_is_self:
            sale.commission_reason = "فروش همکار"
        elif friday:
            sale.commission_reason = "فروش خودم در روز جمعه"
        else:
            sale.commission_reason = "فروش خودم در روز عادی"
        sale.operating_mode = "seller"
        sale.save(
            update_fields=[
                "invoice_number",
                "commission_reason",
                "operating_mode",
            ]
        )


class Migration(migrations.Migration):
    dependencies = [("ledger", "0021_commission_mode_labels")]

    operations = [
        migrations.AddField(
            model_name="appsettings",
            name="operating_mode",
            field=models.CharField(
                choices=[
                    ("owner", "مالک فروشگاه (تمام درآمد فروش برای من)"),
                    ("seller", "فروشندهٔ پورسانتی (فقط پورسانت درآمد من است)"),
                ],
                default="seller",
                help_text="در حالت فروشنده، مبلغ فروش درآمد شخصی شما نیست و فقط پورسانت طلب شماست.",
                max_length=10,
                verbose_name="حالت کاری (Operating Mode)",
            ),
        ),
        migrations.AddField(
            model_name="sale",
            name="invoice_number",
            field=models.CharField(
                blank=True, db_index=True, max_length=40, verbose_name="شماره فاکتور"
            ),
        ),
        migrations.AddField(
            model_name="sale",
            name="commission_reason",
            field=models.CharField(
                blank=True, max_length=60, verbose_name="قانون اعمال‌شده"
            ),
        ),
        migrations.AddField(
            model_name="sale",
            name="operating_mode",
            field=models.CharField(
                choices=[
                    ("owner", "مالک فروشگاه (تمام درآمد فروش برای من)"),
                    ("seller", "فروشندهٔ پورسانتی (فقط پورسانت درآمد من است)"),
                ],
                default="seller",
                max_length=10,
                verbose_name="حالت کاری هنگام ثبت",
            ),
        ),
        migrations.AlterField(
            model_name="appsettings",
            name="commission_mode",
            field=models.CharField(
                choices=[
                    ("replace", "جایگزین (نرخ فروش خودم در جمعه = همین درصد)"),
                    ("sum", "جمع (پایه + درصد اضافهٔ خودم) — فقط برای سازگاری با سوابق قدیمی"),
                ],
                default="replace",
                max_length=12,
            ),
        ),
        migrations.RunPython(forwards, migrations.RunPython.noop),
    ]
