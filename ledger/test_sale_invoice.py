from __future__ import annotations

from datetime import datetime, time
from decimal import Decimal
from unittest.mock import patch

import jdatetime
from django.utils import timezone

from .models import Customer, Installment, MoneyAccount, MoneyMovement, Sale
from .services import (
    LedgerError,
    commission_payout_reminders,
    record_month_commission_payout,
    record_trust_movement,
)
from .tests import LedgerTestCase


def _at_jalali(year: int, month: int, day: int, hour: int = 12):
    gregorian = jdatetime.date(year, month, day).togregorian()
    return timezone.make_aware(datetime.combine(gregorian, time(hour, 0)))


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

    def test_proforma_page_shows_price_quote_without_payment_totals(self):
        self.client.post("/sales/new/", self.sale_payload())
        sale = Sale.objects.get()
        response = self.client.get(f"/sales/{sale.pk}/proforma/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "پیش‌فاکتور")
        self.assertContains(response, f"P-{sale.pk}")
        self.assertContains(response, "نسخه مشتری")
        self.assertContains(response, "اعتبار پیش‌فاکتور")
        self.assertContains(response, "28,000,000")
        self.assertNotContains(response, "پرداخت‌شده:")
        self.assertContains(response, "مهر و امضای فروشگاه")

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


class TrustReceivableTests(LedgerTestCase):
    def test_account_balance_includes_due_commission_and_recorded_debt(self):
        self.make_sale(
            "10000000", seller=self.other_seller, sale_datetime=_at_jalali(1405, 7, 10)
        )
        record_trust_movement(
            MoneyAccount.load(),
            direction=MoneyMovement.Direction.DEBT,
            person_name="همکار",
            amount=Decimal("5000000"),
            method=MoneyMovement.Method.CASH,
        )
        response = self.client.get("/trust/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "طلب من از این حساب")
        self.assertContains(response, "5,100,000")
        self.assertContains(response, "مهر ۱۴۰۵")
        self.assertContains(response, "به حساب اضافه شد")

    def test_future_commission_waits_for_its_due_date(self):
        # پورسانت آبان آخر آذر سررسید می‌شود، پس هنوز به حساب اضافه نشده است.
        self.make_sale(
            "10000000", seller=self.other_seller, sale_datetime=_at_jalali(1405, 8, 10)
        )
        response = self.client.get("/trust/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "هنوز سررسید نشده")
        self.assertNotContains(response, "به حساب اضافه شد")


class InstallmentOwnerTests(LedgerTestCase):
    def make_installment_sale(self):
        sale = self.make_sale(
            "10000000",
            seller=self.other_seller,
            sale_datetime=_at_jalali(1405, 7, 10),
            payment_type=Sale.PaymentType.INSTALLMENT,
        )
        Installment.objects.create(
            sale=sale,
            number=1,
            due_date=jdatetime.date(1405, 8, 1).togregorian(),
            amount=Decimal("10000000"),
        )
        return sale

    def test_marking_sale_as_partner_shows_badge_and_moves_owner(self):
        sale = self.make_installment_sale()
        response = self.client.post(
            f"/sales/{sale.pk}/installments-owner/",
            {"owner": "partner", "next": "/installments/"},
        )
        self.assertEqual(response.status_code, 302)
        sale.refresh_from_db()
        self.assertEqual(sale.installments_owner, Sale.InstallmentOwner.PARTNER)
        self.assertTrue(sale.installments_on_partner)

        page = self.client.get("/installments/")
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "همکار")

        self.client.post(
            f"/sales/{sale.pk}/installments-owner/",
            {"owner": "self", "next": "/installments/"},
        )
        sale.refresh_from_db()
        self.assertFalse(sale.installments_on_partner)

    def test_installment_owner_filter(self):
        partner_sale = self.make_installment_sale()
        partner_sale.installments_owner = Sale.InstallmentOwner.PARTNER
        partner_sale.save(update_fields=["installments_owner"])
        mine = self.make_sale(
            "5000000",
            seller=self.other_seller,
            sale_datetime=_at_jalali(1405, 7, 12),
            payment_type=Sale.PaymentType.INSTALLMENT,
        )
        Installment.objects.create(
            sale=mine,
            number=1,
            due_date=jdatetime.date(1405, 8, 5).togregorian(),
            amount=Decimal("5000000"),
        )

        partner_page = self.client.get("/installments/?owner=partner")
        self.assertEqual(partner_page.status_code, 200)
        self.assertEqual(len(partner_page.context["rows"]), 1)
        self.assertEqual(partner_page.context["rows"][0]["item"].sale_id, partner_sale.pk)

        self_page = self.client.get("/installments/?owner=self")
        self.assertEqual(len(self_page.context["rows"]), 1)
        self.assertEqual(self_page.context["rows"][0]["item"].sale_id, mine.pk)


class CommissionPayoutTests(LedgerTestCase):
    def test_aban_commission_is_due_at_end_of_azar(self):
        """پورسانت آبان با یک ماه تأخیر، پایان آذر سررسید می‌شود."""
        sale_date = jdatetime.date(1404, 8, 15).togregorian()
        sale_time = timezone.make_aware(datetime.combine(sale_date, time(12, 0)))
        sale = self.make_sale("10000000", sale_datetime=sale_time)
        self.assertEqual(sale.commission_due_date, jdatetime.date(1404, 9, 30).togregorian())

        today = jdatetime.date(1404, 10, 5).togregorian()
        reminders = commission_payout_reminders(today)
        aban = next(item for item in reminders if item["label"] == "آبان ۱۴۰۴")
        # پورسانت فروش خودم ۳٪ است، مستقل از روز هفته.
        self.assertEqual(aban["amount"], Decimal("300000.00"))
        self.assertEqual(aban["due_date"], jdatetime.date(1404, 9, 30).togregorian())
        self.assertTrue(aban["ready"])

    def test_current_month_is_not_reminded(self):
        """ماه جاری که هنوز تمام نشده نباید در فهرست یادآوری پورسانت باشد."""
        today = jdatetime.date(1405, 9, 13).togregorian()
        reminders = commission_payout_reminders(today)
        self.assertFalse([item for item in reminders if item["month"] == 9])

    def test_unpaid_commission_is_reminded_only_from_payout_date(self):
        azar = {
            "label": "آذر ۱۴۰۵",
            "amount": Decimal("3210000"),
            "due_date": jdatetime.date(1405, 11, 1).togregorian(),
            "ready": False,
        }
        with patch("ledger.views.commission_payout_reminders", return_value=[azar]):
            response = self.client.get("/attention/")
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "آماده دریافت است")

        waiting = dict(azar, ready=True)
        with patch("ledger.views.commission_payout_reminders", return_value=[waiting]):
            response = self.client.get("/attention/")
        self.assertContains(response, "پورسانت آذر ۱۴۰۵ آماده دریافت است")
        self.assertContains(response, "۱۴۰۵/۱۱/۰۱")
        self.assertContains(response, "ثبت دریافت پورسانت")

    def test_month_payout_full_and_partial_stay_in_that_month(self):
        mehr1 = self.make_sale(
            "10000000", seller=self.other_seller, sale_datetime=_at_jalali(1405, 7, 10)
        )
        mehr2 = self.make_sale(
            "20000000", seller=self.other_seller, sale_datetime=_at_jalali(1405, 7, 20)
        )
        aban = self.make_sale(
            "10000000", seller=self.other_seller, sale_datetime=_at_jalali(1405, 8, 5)
        )
        paid_on = jdatetime.date(1405, 9, 1).togregorian()

        payout = record_month_commission_payout(
            year=1405, month=7, amount=Decimal("120000"), paid_at=paid_on
        )
        self.assertEqual(payout.amount, Decimal("120000.00"))
        self.assertEqual(mehr1.commission_paid_amount, Decimal("100000.00"))
        self.assertEqual(mehr2.commission_paid_amount, Decimal("20000.00"))
        self.assertEqual(aban.commission_paid_amount, Decimal("0.00"))

        with self.assertRaises(LedgerError):
            record_month_commission_payout(year=1405, month=7, amount=Decimal("9999999"))

        record_month_commission_payout(year=1405, month=7, full=True, paid_at=paid_on)
        self.assertEqual(mehr2.commission_remaining_amount, Decimal("0.00"))
        self.assertEqual(aban.commission_remaining_amount, Decimal("100000.00"))

        rows = commission_payout_reminders(include_settled=True)
        mehr_row = next(item for item in rows if item["label"] == "مهر ۱۴۰۵")
        self.assertTrue(mehr_row["settled"])
        self.assertEqual(mehr_row["amount"], Decimal("0.00"))

    def test_commission_page_month_tick_marks_month_paid(self):
        self.make_sale("10000000", seller=self.other_seller, sale_datetime=_at_jalali(1405, 8, 5))
        page = self.client.get("/commissions/")
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "month_year")
        response = self.client.post(
            "/commissions/",
            {"month_year": "1405", "month_month": "8", "full": "1"},
            follow=True,
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "پرداخت شد")
        sale = Sale.objects.get()
        self.assertEqual(sale.commission_paid_amount, sale.net_commission)
        self.assertEqual(sale.commission_remaining_amount, Decimal("0.00"))

    def test_commission_page_month_amount_pays_partially(self):
        self.make_sale("10000000", seller=self.other_seller, sale_datetime=_at_jalali(1405, 8, 5))
        response = self.client.post(
            "/commissions/", {"month_year": "1405", "month_month": "8", "amount": "40,000"}
        )
        self.assertEqual(response.status_code, 302)
        sale = Sale.objects.get()
        self.assertEqual(sale.commission_paid_amount, Decimal("40000.00"))
        self.assertEqual(sale.commission_remaining_amount, Decimal("60000.00"))

    def test_commission_is_ready_after_due_date(self):
        sale_date = jdatetime.date(1404, 8, 15).togregorian()
        sale_time = timezone.make_aware(datetime.combine(sale_date, time(12, 0)))
        self.make_sale("10000000", sale_datetime=sale_time)
        today = jdatetime.date(1404, 10, 2).togregorian()
        reminders = commission_payout_reminders(today)
        aban = next(item for item in reminders if item["label"] == "آبان ۱۴۰۴")
        self.assertTrue(aban["ready"])
