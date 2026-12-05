"""بازمحاسبهٔ نرخ و مبلغ پورسانت همهٔ فروش‌ها با قاعدهٔ فعلی تنظیمات."""

from __future__ import annotations

from django.core.management.base import BaseCommand

from ledger.services import recalc_all_commissions


class Command(BaseCommand):
    help = "نرخ و مبلغ پورسانت همهٔ فروش‌ها را با درصدهای فعلی تنظیمات بازمحاسبه می‌کند."

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="فقط گزارش تغییرها را چاپ کن و چیزی ذخیره نکن.",
        )

    def handle(self, *args, **options):
        dry_run = options["dry_run"]
        result = recalc_all_commissions(dry_run=dry_run)
        for row in result["rows"]:
            sale = row["sale"]
            self.stdout.write(
                f"#{sale.pk} {sale.sale_datetime:%Y-%m-%d}"
                f" {sale.seller.name}{' [خودم]' if sale.seller_is_self else ''}: "
                f"{row['old_rate']}% → {sale.commission_rate}% | "
                f"{row['old_net']} → {sale.net_commission}"
            )
        prefix = "پیش‌نمایش (بدون ذخیره)" if dry_run else "ذخیره شد"
        self.stdout.write(
            f"{prefix}: {result['changed']} فروش تغییر کرد، "
            f"جمع خالص پورسانت {result['before']} → {result['after']}"
        )
