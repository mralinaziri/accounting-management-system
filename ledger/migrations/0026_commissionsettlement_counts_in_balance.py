from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("ledger", "0025_appsettings_commission_mode_default"),
    ]

    operations = [
        migrations.AddField(
            model_name="commissionsettlement",
            name="counts_in_balance",
            field=models.BooleanField(
                default=True,
                help_text="اگر خاموش شود، این پورسانت در جمع بدهی نمی‌آید ولی سابقه‌اش می‌ماند.",
                verbose_name="در ماندهٔ طلب حساب شود",
            ),
        ),
    ]
