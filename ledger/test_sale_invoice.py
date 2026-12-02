from __future__ import annotations

from datetime import datetime, time
from decimal import Decimal

import jdatetime
from django.test import TestCase
from django.utils import timezone

from .models import Customer, Sale
from .services import commission_payout_reminders
from .tests import LedgerTestCase


class InlineCustomerAndInvoiceTests(LedgerTestCase):
    def sale_payload(self, **overrides):
        payload = {
            "customer": "",
            "customer_name": "خانم مشتری جدید",
            "customer_phone": "09121112233",
            "customer_national_code": "0012345678",
            "customer_postal_code": "1234567890",
            "customer_address": "تهران، خیابان آزمایشی",
            "seller": self.self_seller.pk,
            "product": "",
            "product_name": "لباسشویی پاکشوما",
            "model": "WM-123",
            "total_amount": "۲۸۰۰۰۰۰۰",
            "sale_date": "۱۴۰۴/۰۲/۱۰",
            "sale_time": "12:00",
            "payment_type": "cash",
            "status": "active",
            "down_payment": "0",
            "installment_count": "0",
            "first_due_date": "",
            "notes": "تحویل درب منزل",
        }
        payload.update(overrides)
        return payload

    def test_sale_creates_customer_inline_and_prints_buyer_copy(self):
        response = self.client.post("/sales/new/", self.sale_payload())
        self.assertEqual(response.status_code, 302)
        customer = Customer.objects.get(name="خانم مشتری جدید")
        self.assertEqual(customer.national_code, "0012345678")
        sale = Sale.objects.get(customer=customer)
        invoice = self.client.get(f"/sales/{sale.pk}/invoice/")
        self.assertEqual(invoice.status_code, 200)
        self.assertContains(invoice, "خانم مشتری جدید")
        self.assertContains(invoice, "نسخه خریدار")
        self.assertContains(invoice, "نسخه فروشنده — خالی برای تکمیل دستی")
        self.assertContains(invoice, "28,000,000")

    def test_save_and_print_redirects_to_auto_print_invoice(self):
        response = self.client.post("/sales/new/", self.sale_payload(save_print="1"))
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.url.endswith("?print=1"))

    def test_sale_form_rejects_empty_customer(self):
        response = self.client.post(
            "/sales/new/", self.sale_payload(customer_name="", customer_phone="")
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "نام مشتری را وارد کنید")


class CommissionPayoutTests(LedgerTestCase):
    def test_aban_commission_is_due_on_first_of_dey(self):
        sale_date = jdatetime.date(1404, 8, 15).togregorian()
        sale_time = timezone.make_aware(datetime.combine(sale_date, time(12, 0)))
        sale = self.make_sale("10000000", sale_datetime=sale_time)
        self.assertEqual(sale.commission_due_date, jdatetime.date(1404, 10, 1).togregorian())

        today = jdatetime.date(1404, 9, 10).togregorian()
        reminders = commission_payout_reminders(today)
        aban = next(item for item in reminders if item["label"] == "آبان ۱۴۰۴")
        self.assertEqual(aban["amount"], Decimal("300000.00"))
        self.assertEqual(aban["due_date"], jdatetime.date(1404, 10, 1).togregorian())
        self.assertFalse(aban["ready"])

    def test_commission_is_ready_after_due_date(self):
        sale_date = jdatetime.date(1404, 8, 15).togregorian()
        sale_time = timezone.make_aware(datetime.combine(sale_date, time(12, 0)))
        self.make_sale("10000000", sale_datetime=sale_time)
        today = jdatetime.date(1404, 10, 2).togregorian()
        reminders = commission_payout_reminders(today)
        aban = next(item for item in reminders if item["label"] == "آبان ۱۴۰۴")
        self.assertTrue(aban["ready"])
