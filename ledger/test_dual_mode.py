"""تست‌های الزامی حالت دوگانه، پورسانت جمعه و چرخهٔ تسویه."""

from __future__ import annotations

from datetime import time, timedelta
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone

from .models import AppSettings, AuditLog, Sale
from .services import (
    LedgerError,
    change_sale_status,
    create_payment,
    create_sale,
    record_commission_payout,
)
from .tests import LedgerTestCase, _friday_at


class CommissionRuleMatrixTests(LedgerTestCase):
    """>= سناریوهای ۱ تا ۴: فروشنده و روز هفته."""

    def make(self, seller, when, total="80000000"):
        return self.make_sale(total, seller=seller, sale_datetime=when)

    def test_partner_normal_day_is_one_percent(self):
        sale = self.make(self.other_seller, _friday_at() - timedelta(days=1))
        self.assertEqual(sale.commission_rate, Decimal("1.00"))
        self.assertEqual(sale.commission_amount, Decimal("800000.00"))
        self.assertEqual(sale.commission_reason, "فروش همکار")

    def test_partner_on_friday_is_still_one_percent(self):
        sale = self.make(self.other_seller, _friday_at())
        self.assertEqual(sale.commission_rate, Decimal("1.00"))
        self.assertEqual(sale.commission_amount, Decimal("800000.00"))

    def test_me_normal_day_is_three_percent(self):
        sale = self.make(self.self_seller, _friday_at() - timedelta(days=1))
        self.assertEqual(sale.commission_rate, Decimal("3.00"))
        self.assertEqual(sale.commission_amount, Decimal("2400000.00"))
        self.assertEqual(sale.commission_reason, "فروش خودم")

    def test_me_on_friday_is_three_percent(self):
        sale = self.make(self.self_seller, _friday_at())
        self.assertEqual(sale.commission_rate, Decimal("3.00"))
        self.assertEqual(sale.commission_amount, Decimal("2400000.00"))
        self.assertEqual(sale.commission_reason, "فروش خودم")

    def test_sale_snapshots_mode_and_invoice_number(self):
        sale = self.make(self.self_seller, _friday_at())
        self.assertEqual(sale.operating_mode, AppSettings.OperatingMode.SELLER)
        self.assertTrue(sale.invoice_number)
        self.assertEqual(sale.status, Sale.Status.ACTIVE)
        self.assertTrue(sale.commission_status in {"pending", "due"})


class PaymentShapesTests(LedgerTestCase):
    """>= سناریوهای ۵ تا ۷: نقدی، چک و پیش‌پرداخت/اقساط."""

    def test_cash_sale_records_payment_but_owner_is_store(self):
        sale = self.make_sale(
            "80000000",
            sale_datetime=_friday_at(),
            down_payment=Decimal("80000000"),
            payment_type=Sale.PaymentType.CASH,
        )
        self.assertEqual(sale.paid_amount, Decimal("80000000.00"))
        self.assertEqual(sale.remaining_amount, Decimal("0.00"))
        # مبلغ فروش درآمد فروشنده نیست؛ فقط پورسانت ۳٪ ثابت می‌ماند.
        self.assertEqual(sale.net_commission, Decimal("2400000.00"))
        self.assertEqual(sale.operating_mode, AppSettings.OperatingMode.SELLER)

    def test_cheque_sale_keeps_money_with_store(self):
        sale = self.make_sale(
            "80000000",
            sale_datetime=_friday_at(),
            payment_type=Sale.PaymentType.INSTALLMENT,
            cheques=[
                {
                    "number": "1234",
                    "bank_name": "ملت",
                    "amount": Decimal("80000000"),
                    "due_date": _friday_at().date() + timedelta(days=30),
                }
            ],
        )
        self.assertEqual(sale.cheques.count(), 1)
        self.assertEqual(sale.installments.count(), 1)
        # چک تا واریز، پرداخت محسوب نمی‌شود.
        self.assertEqual(sale.paid_amount, Decimal("0.00"))
        self.assertEqual(sale.net_commission, Decimal("2400000.00"))

    def test_prepayment_and_installments(self):
        sale = self.make_sale(
            "80000000",
            sale_datetime=_friday_at(),
            payment_type=Sale.PaymentType.INSTALLMENT,
            down_payment=Decimal("20000000"),
            installment_count=3,
        )
        self.assertEqual(sale.installments.count(), 3)
        self.assertEqual(sale.paid_amount, Decimal("20000000.00"))
        remaining = sum(item.amount for item in sale.installments.all())
        self.assertEqual(remaining, Decimal("60000000.00"))


class PayoutLifecycleTests(LedgerTestCase):
    """>= سناریوهای ۸ تا ۱۲: تسویه، لغو و تغییر نرخ."""

    def setUp(self):
        super().setUp()
        self.sale = self.make_sale("80000000", sale_datetime=_friday_at())
        self.assertEqual(self.sale.net_commission, Decimal("2400000.00"))

    def test_partial_settlement_keeps_remainder(self):
        record_commission_payout(amount=Decimal("1000000"))
        self.sale.refresh_from_db()
        self.assertEqual(self.sale.commission_paid_amount, Decimal("1000000.00"))
        self.assertEqual(self.sale.commission_remaining_amount, Decimal("1400000.00"))
        self.assertEqual(self.sale.commission_status, "partial")

    def test_full_settlement_marks_paid(self):
        record_commission_payout(amount=Decimal("2400000"))
        self.sale.refresh_from_db()
        self.assertEqual(self.sale.commission_remaining_amount, Decimal("0.00"))
        self.assertEqual(self.sale.commission_status, "paid")

    def test_returned_sale_cancels_commission(self):
        change_sale_status(self.sale, Sale.Status.RETURNED)
        self.sale.refresh_from_db()
        self.assertEqual(self.sale.net_commission, Decimal("0.00"))
        self.assertEqual(self.sale.commission_status, "cancelled")
        self.assertEqual(self.sale.commission_status_label, "لغوشده (برگشت فروش)")

    def test_rate_change_only_affects_future_sales(self):
        settings_obj = AppSettings.load()
        settings_obj.commission_self = Decimal("5.00")
        settings_obj.save()
        self.sale.refresh_from_db()
        self.assertEqual(self.sale.commission_rate, Decimal("3.00"))
        future = self.make_sale("10000000", sale_datetime=_friday_at())
        self.assertEqual(future.commission_rate, Decimal("5.00"))

    def test_second_payout_cannot_exceed_remaining(self):
        record_commission_payout(amount=Decimal("2000000"))
        with self.assertRaises(LedgerError):
            record_commission_payout(amount=Decimal("900000"))


class OperatingModeTests(TestCase):
    """>= سناریوهای ۱۳ و ۱۴: داشبورد فروشنده و تغییر حالت بدون از دست رفتن داده."""

    def setUp(self):
        settings_obj = AppSettings.load()
        settings_obj.operating_mode = AppSettings.OperatingMode.SELLER
        settings_obj.commission_normal = Decimal("1.00")
        settings_obj.commission_self = Decimal("3.00")
        settings_obj.commission_mode_confirmed = True
        settings_obj.save()

    def _settings_payload(self, **overrides):
        payload = {
            "store_name": "فروشگاه تست",
            "store_phone": "",
            "store_address": "",
            "currency": "toman",
            "commission_normal": "1",
            "commission_self": "3",
            "commission_base": "total",
            "commission_mode": "replace",
            "commission_mode_confirmed": "on",
            "followup_days": "2",
            "rubika_token": "",
            "telegram_token": "",
            "bale_token": "",
            "operating_mode": "seller",
        }
        payload.update(overrides)
        return payload

    def test_seller_dashboard_separates_turnover_from_income(self):
        seller = self.client.get("/")
        self.assertEqual(seller.status_code, 200)
        self.assertTrue(seller.context["is_seller_mode"])
        body = seller.content.decode()
        self.assertIn("درآمد شما فقط پورسانت", body)
        self.assertIn("گردش فروش فروشگاه", body)
        self.assertNotIn("فروش امروز فروشگاه</div>", body)

    def test_mode_change_requires_confirmation_and_is_audited(self):
        response = self.client.post(
            "/settings/", self._settings_payload(operating_mode="owner")
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "نیاز به تیک تأیید دارد")
        self.assertEqual(AppSettings.load().operating_mode, "seller")
        self.assertFalse(
            AuditLog.objects.filter(action="operating_mode_change").exists()
        )

        response = self.client.post(
            "/settings/",
            self._settings_payload(operating_mode="owner", confirm_mode_change="1"),
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(AppSettings.load().operating_mode, "owner")
        self.assertTrue(
            AuditLog.objects.filter(action="operating_mode_change").exists()
        )

    def test_mode_change_does_not_touch_sales(self):
        from .tests import LedgerTestCase as _LT

        case = _LT()
        case.setUp()
        sale = case.make_sale("10000000", sale_datetime=_friday_at())
        self.client.post(
            "/settings/",
            self._settings_payload(operating_mode="owner", confirm_mode_change="1"),
        )
        sale.refresh_from_db()
        self.assertEqual(sale.operating_mode, "seller")
        self.assertEqual(sale.commission_amount, Decimal("300000.00"))
        owner = self.client.get("/")
        self.assertFalse(owner.context["is_seller_mode"])
        self.assertIn("بدهی فروشگاه", owner.content.decode())
