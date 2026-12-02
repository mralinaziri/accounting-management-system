"""داده‌های فاز ۱: پر کردن کلید یکسان‌شده نام و تنظیم قاعده پورسانت ۳٪.

قاعده‌ای که کاربر تأیید کرد: ۱٪ روی فروش هر کس و ۳٪ کل وقتی خودم می‌فروشم.
"""

from django.db import migrations

from ledger.textnorm import name_key


def forwards(apps, schema_editor):
    Customer = apps.get_model("ledger", "Customer")
    Product = apps.get_model("ledger", "Product")
    for model in (Customer, Product):
        for obj in model.objects.all().only("id", "name"):
            model.objects.filter(pk=obj.pk).update(name_norm=name_key(obj.name))

    AppSettings = apps.get_model("ledger", "AppSettings")
    for row in AppSettings.objects.all():
        row.commission_mode = "replace"
        row.commission_self = 3
        row.commission_normal = 1
        row.save(update_fields=["commission_mode", "commission_self", "commission_normal"])


def backwards(apps, schema_editor):
    AppSettings = apps.get_model("ledger", "AppSettings")
    for row in AppSettings.objects.all():
        row.commission_mode = "sum"
        row.commission_self = 2
        row.save(update_fields=["commission_mode", "commission_self"])


class Migration(migrations.Migration):
    dependencies = [("ledger", "0004_dayclose_trashentry_and_more")]

    operations = [migrations.RunPython(forwards, backwards)]
