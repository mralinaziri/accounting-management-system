from __future__ import annotations

import importlib
import json
from datetime import datetime, time
from decimal import Decimal

from django.apps import apps as django_apps
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone

from .import_service import normalize_row
from .jalali import parse_jalali_date
from .models import AppSettings, Sale
from .services import create_sale, update_sale
from .tests import LedgerTestCase
from .views import _quick_preview


class MultiItemSaleTests(LedgerTestCase):
    # تاریخ ثابت تا نتیجهٔ تست به روز اجرا وابسته نباشد.
    def weekday_sale_time(self):
        day = parse_jalali_date("۱۴۰۴/۰۲/۱۰")
        return timezone.make_aware(datetime.combine(day, time(12, 0)))

    def payload(self, **overrides):
        data = {
            "customer": self.customer,
            "seller": self.self_seller,
            "sale_datetime": self.weekday_sale_time(),
            "payment_type": Sale.PaymentType.CASH,
            "status": Sale.Status.ACTIVE,
            "down_payment": Decimal("0"),
            "installment_count": 0,
            "store_profit_percent": Decimal("10"),
            "items": [
                {
                    "product_name": "لباسشویی پاکشوما",
                    "model": "WM-100",
                    "quantity": Decimal("2"),
                    "unit_price": Decimal("10000000"),
                    "discount_amount": Decimal("1000000"),
                    "notes": "رنگ سفید",
                },
                {
                    "product_name": "یخچال ساید",
                    "model": "RF-200",
                    "quantity": Decimal("1"),
                    "unit_price": Decimal("11000000"),
                    "discount_amount": Decimal("0"),
                },
            ],
            "invoice_discount": Decimal("2000000"),
        }
        data.update(overrides)
        return data

    def test_multiple_items_and_invoice_discount_drive_final_total_and_commission(self):
        sale = create_sale(self.payload())
        self.assertEqual(sale.items.count(), 2)
        self.assertEqual(sale.items_subtotal, Decimal("30000000.00"))
        self.assertEqual(sale.invoice_discount, Decimal("2000000.00"))
        self.assertEqual(sale.total_amount, Decimal("28000000.00"))
        self.assertEqual(sale.commission_base_amount, Decimal("28000000.00"))
        # فروش خودم ۳٪ است، مستقل از روز هفته.
        self.assertEqual(sale.commission_amount, Decimal("840000.00"))
        first = sale.items.first()
        self.assertEqual(first.line_total, Decimal("19000000.00"))
        self.assertEqual(first.product_name, "لباسشویی پاکشوما")

    def test_invoice_discount_cannot_exceed_items(self):
        from .services import LedgerError

        with self.assertRaises(LedgerError):
            create_sale(self.payload(invoice_discount=Decimal("99999999")))

    def test_dynamic_form_posts_multiple_items(self):
        sale_date = "۱۴۰۴/۰۲/۱۰"
        payload = {
            "customer": str(self.customer.pk),
            "customer_name": self.customer.name,
            "seller": str(self.self_seller.pk),
            "product": "",
            "product_name": "",
            "model": "",
            "total_amount": "",
            "invoice_discount": "۵۰۰۰۰۰",
            "items_json": json.dumps(
                [
                    {
                        "product_name": "تلویزیون",
                        "model": "TV-1",
                        "quantity": "1",
                        "unit_price": "20000000",
                        "discount_amount": "0",
                    },
                    {
                        "product_name": "مایکروویو",
                        "model": "MW-1",
                        "quantity": "2",
                        "unit_price": "5000000",
                        "discount_amount": "500000",
                    },
                ],
                ensure_ascii=False,
            ),
            "sale_date": sale_date,
            "sale_time": "12:00",
            "payment_type": "cash",
            "status": "active",
            "down_payment": "0",
            "installment_count": "0",
            "first_due_date": "",
            "notes": "",
        }
        response = self.client.post("/sales/new/", payload)
        self.assertEqual(response.status_code, 302)
        sale = Sale.objects.order_by("-pk").first()
        self.assertEqual(sale.items.count(), 2)
        self.assertEqual(sale.items_subtotal, Decimal("29500000.00"))
        self.assertEqual(sale.total_amount, Decimal("29000000.00"))

    def test_search_and_list_use_every_item_name(self):
        create_sale(self.payload())
        response = self.client.get("/sales/", {"q": "یخچال ساید"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.customer.name)
        self.assertContains(response, "لباسشویی پاکشوما + ۱ کالای دیگر")

    def test_invoice_prints_all_rows_and_overflow_mode(self):
        data = self.payload()
        data["items"] = [
            {
                "product_name": f"کالای تست {index}",
                "model": f"M-{index}",
                "quantity": Decimal("1"),
                "unit_price": Decimal("1000000"),
                "discount_amount": Decimal("0"),
            }
            for index in range(1, 8)
        ]
        data["invoice_discount"] = Decimal("0")
        sale = create_sale(data)
        response = self.client.get(f"/sales/{sale.pk}/invoice/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "کالای تست 7")
        self.assertContains(response, "جمع اقلام")
        self.assertContains(response, "مبلغ نهایی")
        self.assertContains(response, "sheet long")

    def test_editing_replaces_rows_and_recalculates_commission(self):
        sale = create_sale(self.payload())
        update_sale(
            sale,
            self.payload(
                items=[
                    {
                        "product_name": "فقط یک کالا",
                        "quantity": Decimal("1"),
                        "unit_price": Decimal("5000000"),
                    }
                ],
                invoice_discount=Decimal("0"),
            ),
        )
        sale.refresh_from_db()
        self.assertEqual(sale.items.count(), 1)
        self.assertEqual(sale.total_amount, Decimal("5000000.00"))
        self.assertEqual(sale.commission_amount, Decimal("150000.00"))


class MultiItemAiPreviewTests(TestCase):
    @patch("ledger.views.ai.parse_quick_entry")
    def test_quick_entry_preview_builds_multiple_rows(self, parse_mock):
        parse_mock.return_value = {
            "customer_name": "خانم تست",
            "items": [
                {
                    "product_name": "تلویزیون",
                    "model": "TV-9",
                    "quantity": 1,
                    "unit_price_text": "۲۰ میلیون تومان",
                },
                {
                    "product_name": "مایکروویو",
                    "quantity": 2,
                    "unit_price_text": "۵ میلیون تومان",
                },
            ],
            "date_text": "۱۴۰۴/۰۲/۱۰",
            "confidence": 0.9,
        }
        preview = _quick_preview(None, "تلویزیون و دو مایکروویو")
        self.assertEqual(len(preview["items"]), 2)
        self.assertEqual(Decimal(preview["items"][0]["unit_price"]), Decimal("20000000.00"))
        self.assertEqual(Decimal(preview["items"][1]["line_total"]), Decimal("10000000.00"))
        self.assertEqual(Decimal(preview["total_amount"]), Decimal("30000000.00"))

    def test_ocr_normalization_keeps_items(self):
        data = normalize_row(
            {
                "kind": "sale",
                "customer_name": "آقای عکس",
                "date_text": "۱۴۰۴/۰۲/۱۰",
                "items": [
                    {
                        "product_name": "یخچال",
                        "model": "RF-1",
                        "quantity": 1,
                        "unit_price_text": "۲۵ میلیون تومان",
                    },
                    {
                        "product_name": "لباسشویی",
                        "quantity": 1,
                        "unit_price_text": "۱۵ میلیون تومان",
                    },
                ],
            },
            AppSettings.load(),
        )
        self.assertEqual(len(data["items"]), 2)
        self.assertEqual(data["amount"], Decimal("40000000.00"))


class LegacySaleMigrationTests(LedgerTestCase):
    def test_migration_converts_single_item_without_changing_amounts(self):
        migration = importlib.import_module("ledger.migrations.0010_migrate_single_item_sales")
        sale = self.make_sale("24000000")
        before_total = sale.total_amount
        before_commission = sale.commission_amount
        before_installments = list(
            sale.installments.values_list("number", "amount", "due_date")
        )
        sale.items.all().delete()
        migration.forwards(django_apps, None)
        sale.refresh_from_db()
        self.assertEqual(sale.items.count(), 1)
        item = sale.items.first()
        self.assertEqual(item.quantity, Decimal("1.00"))
        self.assertEqual(item.unit_price, before_total)
        self.assertEqual(item.line_total, before_total)
        self.assertEqual(sale.total_amount, before_total)
        self.assertEqual(sale.commission_amount, before_commission)
        self.assertEqual(
            list(sale.installments.values_list("number", "amount", "due_date")),
            before_installments,
        )
