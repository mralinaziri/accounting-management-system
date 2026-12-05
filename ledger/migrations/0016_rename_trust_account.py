"""یکسان‌سازی نام حساب امانی با نام پیش‌فرض خنثی (بدون نام شخصی)."""

from django.db import migrations

OLD_NAMES = ("حساب امانی", "حساب کتاب")
NEW_NAME = "حساب امانی مشترک"


def forwards(apps, schema_editor):
    MoneyAccount = apps.get_model("ledger", "MoneyAccount")
    for old_name in OLD_NAMES:
        account = MoneyAccount.objects.filter(name=old_name).first()
        if account is None:
            continue
        fields = []
        duplicate = MoneyAccount.objects.filter(name=NEW_NAME).exclude(pk=account.pk).first()
        if duplicate is None:
            account.name = NEW_NAME
            fields.append("name")
        else:
            account.active = False
            fields.append("active")
        if fields:
            account.save(update_fields=fields)


class Migration(migrations.Migration):
    dependencies = [
        ("ledger", "0015_appsettings_bale_token_appsettings_telegram_token_and_more")
    ]

    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
