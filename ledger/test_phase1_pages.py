"""تست صفحه‌ها و رفتار فرم‌های فاز ۱ (جلوگیری از خطا)."""

from __future__ import annotations

from decimal import Decimal

from django.test import TestCase
from django.utils import timezone

from .models import Customer, Sale
from .tests import LedgerTestCase


class Phase1PageTests(LedgerTestCase):
    def test_amount_fields_show_live_words(self):
        from .forms import PaymentForm, SaleForm

        self.assertIn("money-input", SaleForm().fields["total_amount"].widget.attrs["class"])
        self.assertIn("money-input", PaymentForm().fields["amount"].widget.attrs["class"])

    def test_money_field_accepts_persian_digits_and_separators(self):
        from .forms import MoneyField

        field = MoneyField()
        self.assertEqual(field.clean("۲٬۵۰۰٬۰۰۰ تومان"), Decimal("2500000.00"))
        self.assertEqual(field.clean("2,500,000"), Decimal("2500000.00"))
        self.assertEqual(field.clean("2500000"), Decimal("2500000.00"))

    def test_new_pages_render(self):
        for url in ["/attention/", "/trash/", "/day-close/", "/customers/merge/"]:
            self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_customer_suggest_finds_close_spelling(self):
        response = self.client.get("/customers/suggest/", {"q": "احمدي"})
        self.assertEqual(response.status_code, 200)
        names = [item["name"] for item in response.json()["suggestions"]]
        self.assertIn("خانم احمدی", names)

    def test_sale_form_shows_warning_and_needs_confirmation(self):
        self.make_sale("10000000")
        self.make_sale("10000000")
        payload = {
            "customer": self.customer.pk,
            "seller": self.self_seller.pk,
            "product": "",
            "product_name": "یخچال آزمایشی",
            "model": "مدل تست",
            "total_amount": "100000000",
            "store_profit_percent": "0",
            "sale_date": "۱۴۰۴/۰۲/۱۰",
            "sale_time": "12:00",
            "payment_type": "cash",
            "status": "active",
            "down_payment": "0",
            "installment_count": "0",
            "first_due_date": "",
            "notes": "",
        }
        first = self.client.post("/sales/new/", payload)
        self.assertEqual(first.status_code, 200)
        self.assertContains(first, "هشدار")
        self.assertEqual(Sale.objects.count(), 2)
        payload["confirm_warnings"] = "1"
        second = self.client.post("/sales/new/", payload)
        self.assertEqual(second.status_code, 302)
        self.assertEqual(Sale.objects.count(), 3)

    def test_new_customer_with_similar_name_needs_confirmation(self):
        response = self.client.post(
            "/customers/new/",
            {"name": "خانم احمدي", "phone": "", "address": "", "note": ""},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "مشتری مشابه")
        self.assertEqual(Customer.objects.filter(is_deleted=False).count(), 2)
        response = self.client.post(
            "/customers/new/",
            {
                "name": "خانم احمدي",
                "phone": "",
                "address": "",
                "note": "",
                "confirm_warnings": "1",
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Customer.objects.filter(is_deleted=False).count(), 3)

    def test_attention_page_lists_overdue_installment(self):
        sale = self.make_sale(
            "12000000",
            payment_type=Sale.PaymentType.INSTALLMENT,
            installment_count=3,
            first_due_date=timezone.localdate(),
        )
        item = sale.installments.order_by("number").first()
        item.due_date = timezone.localdate() - timezone.timedelta(days=5)
        item.save(update_fields=["due_date"])
        response = self.client.get("/attention/")
        self.assertContains(response, "قسط معوق")

    def test_trash_page_lists_deleted_customer(self):
        customer = Customer.objects.create(name="حذفی آزمایشی")
        self.client.post(f"/customers/{customer.pk}/delete/")
        customer.refresh_from_db()
        self.assertTrue(customer.is_deleted)
        response = self.client.get("/trash/")
        self.assertContains(response, "حذفی آزمایشی")

    def test_day_close_form_saves(self):
        response = self.client.post(
            "/day-close/",
            {
                "close_date": "۱۴۰۴/۰۲/۱۰",
                "pos_0": "1000000",
                "pos_1": "0",
                "note": "تست",
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Decimal("1000000.00"), __import__("ledger.models", fromlist=["DayClose"]).DayClose.objects.first().total_reported)
