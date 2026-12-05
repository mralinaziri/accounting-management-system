"""تبدیل «مسئول اقساط» از مقدار قدیمی به مقدار خنثی و به‌روزرسانی برچسب‌ها."""

from django.db import migrations, models

KEPT_VALUES = ("self", "partner")
NEW_VALUE = "partner"


def forwards(apps, schema_editor):
    # هر مقدار قدیمی و نام‌دار به مقدار خنثی تبدیل می‌شود؛ نامی در کد نیست.
    Sale = apps.get_model("ledger", "Sale")
    Sale.objects.exclude(installments_owner__in=KEPT_VALUES).update(
        installments_owner=NEW_VALUE
    )


class Migration(migrations.Migration):
    dependencies = [("ledger", "0023_commissionsettlement_outstanding")]

    operations = [
        migrations.RunPython(forwards, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="sale",
            name="installments_owner",
            field=models.CharField(
                choices=[("self", "خودم"), ("partner", "بر عهده همکار")],
                default="self",
                max_length=10,
                verbose_name="مسئول اقساط",
            ),
        ),
    ]
