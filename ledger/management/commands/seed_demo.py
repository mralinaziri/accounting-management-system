from django.core.management.base import BaseCommand

from ledger.demo import DEMO_LABEL, create_demo_data, purge_demo_data
from ledger.models import Customer


class Command(BaseCommand):
    help = "ساخت یا حذف داده‌های نمونه با برچسب واضح «آزمایشی»"

    def add_arguments(self, parser):
        parser.add_argument(
            "--force",
            action="store_true",
            help="داده‌های آزمایشی قبلی را پاک و از نو بساز.",
        )
        parser.add_argument(
            "--purge",
            action="store_true",
            help="فقط داده‌های آزمایشی را حذف کن؛ داده واقعی دست‌نخورده می‌ماند.",
        )

    def handle(self, *args, **options):
        if options["purge"]:
            counts = purge_demo_data()
            self.stdout.write(
                self.style.SUCCESS(
                    f"داده آزمایشی حذف شد: {counts['customers']} مشتری، "
                    f"{counts['sales']} فروش، {counts['payments']} پرداخت."
                )
            )
            return
        has_demo = Customer.objects.filter(note__contains=DEMO_LABEL).exists()
        if has_demo and not options["force"]:
            self.stdout.write(
                self.style.WARNING(
                    "داده آزمایشی از قبل وجود دارد. برای بازسازی از --force و برای حذف از --purge استفاده کنید."
                )
            )
            return
        counts = create_demo_data()
        self.stdout.write(
            self.style.SUCCESS(
                f"داده آزمایشی ساخته شد: {counts['sales']} فروش و {counts['payments']} پرداخت. "
                "همه رکوردها با برچسب «آزمایشی» هستند؛ پیش از استفاده واقعی --purge را اجرا کنید."
            )
        )
