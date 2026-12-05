from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("ledger", "0026_commissionsettlement_counts_in_balance"),
    ]

    operations = [
        migrations.AddField(
            model_name="commissionsettlement",
            name="counts_from",
            field=models.DateField(
                blank=True,
                help_text="خالی یعنی از تاریخ تسویه. تا این تاریخ، پورسانت در جمع بدهی نمی‌آید.",
                null=True,
                verbose_name="از تاریخ سررسید حساب شود",
            ),
        ),
    ]
