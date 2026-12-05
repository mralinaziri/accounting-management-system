"""تست‌های خودکار حساب‌درای شخصی.

اجرا:  python manage.py test
هیچ تستی به اینترنت یا کلید هوش مصنوعی نیاز ندارد؛ فراخوانی AI با Mock جایگزین می‌شود.
"""

from __future__ import annotations

import io
import sqlite3
import tempfile
import zipfile
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from django.conf import settings as django_settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone

from . import ai
from .backup import build_backup, restore_backup
from .demo import create_demo_data, purge_demo_data
from .forms import AiProfileForm
from .import_service import commit_row, normalize_row, process_page
from .jalali import format_jalali, parse_jalali_date, to_jalali_date
from .models import (
    AiProfile,
    AppSettings,
    AuditLog,
    Cheque,
    CommissionSettlement,
    Customer,
    DayClose,
    ImportPage,
    ImportRow,
    MyInstallment,
    Payment,
    PeriodLock,
    PosDevice,
    Product,
    Sale,
    Seller,
    TrashEntry,
)
from .number_words import money_to_words, number_to_words
from .services import (
    DuplicatePaymentError,
    LedgerError,
    anomalies,
    bounce_cheque,
    change_sale_status,
    cheque_totals,
    commission_rate,
    commission_totals,
    recalc_all_commissions,
    record_commission_payout,
    update_sale,
    convert_currency,
    create_cheque,
    create_my_installments,
    create_payment,
    create_sale,
    customer_totals,
    day_close_lines,
    deposit_cheque,
    installment_status,
    legacy_commission_rows,
    merge_customers,
    move_to_trash,
    my_installment_totals,
    restore_from_trash,
    save_day_close,
    parse_amount_text,
    pay_my_installment,
    reset_my_installment,
    undo_cheque_deposit,
    void_payment,
)
from .textnorm import name_key, similar_names
from .warnings import payment_warnings, sale_warnings


def _friday_at(hour: int = 12):
    """یک تاریخ ثابت (نزدیک‌ترین جمعه) برای تست‌هایی که به روز هفته کاری ندارند."""
    now = timezone.now()
    if timezone.is_aware(now):
        now = timezone.localtime(now)
    day = now + timedelta(days=(4 - now.weekday()) % 7)
    return day.replace(hour=hour, minute=0, second=0, microsecond=0)


class LedgerTestCase(TestCase):
    def setUp(self):
        self.settings_obj = AppSettings.load()
        self.settings_obj.commission_normal = Decimal("1.00")
        self.settings_obj.commission_self = Decimal("3.00")
        self.settings_obj.commission_mode = AppSettings.CommissionMode.REPLACE
        self.settings_obj.commission_base = AppSettings.CommissionBase.TOTAL
        self.settings_obj.commission_mode_confirmed = True
        self.settings_obj.save()
        self.customer = Customer.objects.create(name="خانم احمدی", phone="09120000000")
        self.other_customer = Customer.objects.create(name="آقای رضایی")
        self.self_seller = Seller.objects.create(name="جمعه", is_self=True)
        self.other_seller = Seller.objects.create(name="همکار رضا", is_self=False)
        self.pos = PosDevice.objects.create(name="پوز ملت")

    def make_sale(self, total="10000000", seller=None, customer=None, **kwargs) -> Sale:
        data = {
            "customer": customer or self.customer,
            "seller": seller or self.self_seller,
            "product_name": "یخچال آزمایشی",
            "model": "مدل تست",
            "total_amount": Decimal(total),
            "store_profit_percent": Decimal("12"),
            "sale_datetime": timezone.now(),
            "payment_type": Sale.PaymentType.CASH,
            "status": Sale.Status.ACTIVE,
            "down_payment": Decimal("0"),
            "installment_count": 0,
        }
        data.update(kwargs)
        return create_sale(data)

    def make_payment(self, amount, sale=None, customer=None, **kwargs) -> Payment:
        flags = {
            key: kwargs.pop(key)
            for key in ("confirm_duplicate", "confirm_overpay", "manual_allocations")
            if key in kwargs
        }
        data = {
            "customer": customer or (sale.customer if sale else self.customer),
            "sale": sale,
            "amount": Decimal(str(amount)),
            "paid_at": timezone.now(),
            "method": Payment.Method.POS,
            "pos": self.pos,
            "pos_name": "پوز ملت",
            "reference": "",
        }
        data.update(kwargs)
        return create_payment(data, **flags)


class CommissionDefaultSettingsTests(TestCase):
    def setUp(self):
        self.customer = Customer.objects.create(name="خانم احمدی")
        self.self_seller = Seller.objects.create(name="جمعه", is_self=True)
        self.other_seller = Seller.objects.create(name="همکار", is_self=False)

    def make_default_sale(self, seller, when=None):
        return create_sale(
            {
                "customer": self.customer,
                "seller": seller,
                "product_name": "یخچال",
                "total_amount": Decimal("10000000"),
                "store_profit_percent": Decimal("12"),
                "sale_datetime": when or timezone.now(),
                "payment_type": Sale.PaymentType.CASH,
                "status": Sale.Status.ACTIVE,
                "down_payment": Decimal("0"),
                "installment_count": 0,
            }
        )

    def test_defaults_follow_seller_not_weekday(self):
        settings_obj = AppSettings.load()
        self.assertEqual(settings_obj.commission_normal, Decimal("1.00"))
        self.assertEqual(settings_obj.commission_self, Decimal("3.00"))
        self.assertEqual(settings_obj.operating_mode, AppSettings.OperatingMode.SELLER)
        friday = _friday_at()
        normal_day = friday - timedelta(days=1)
        # نرخ فقط به فروشنده بستگی دارد: خودم ۳٪ هر روز، همکار ۱٪ هر روز.
        self.assertEqual(commission_rate(settings_obj, True, friday), Decimal("3.00"))
        self.assertEqual(commission_rate(settings_obj, True, normal_day), Decimal("3.00"))
        self.assertEqual(commission_rate(settings_obj, False, friday), Decimal("1.00"))
        self.assertEqual(commission_rate(settings_obj, False, normal_day), Decimal("1.00"))

    def test_default_sales_follow_seller_only(self):
        friday = _friday_at()
        own = self.make_default_sale(self.self_seller, when=friday)
        self.assertEqual(own.commission_rate, Decimal("3.00"))
        self.assertEqual(own.commission_amount, Decimal("300000.00"))
        own_weekday = self.make_default_sale(self.self_seller, when=friday - timedelta(days=1))
        self.assertEqual(own_weekday.commission_rate, Decimal("3.00"))
        self.assertEqual(own_weekday.commission_amount, Decimal("300000.00"))
        other = self.make_default_sale(self.other_seller, when=friday)
        self.assertEqual(other.commission_rate, Decimal("1.00"))
        self.assertEqual(other.commission_amount, Decimal("100000.00"))


class CommissionTests(LedgerTestCase):
    def test_self_sale_is_3_percent(self):
        sale = self.make_sale("10000000", sale_datetime=_friday_at())
        self.assertEqual(sale.commission_rate, Decimal("3.00"))
        self.assertEqual(sale.commission_amount, Decimal("300000.00"))
        self.assertEqual(sale.commission_base_amount, Decimal("10000000.00"))

    def test_self_sale_on_other_weekdays_is_3_percent(self):
        sale = self.make_sale("10000000", sale_datetime=_friday_at() - timedelta(days=1))
        self.assertEqual(sale.commission_rate, Decimal("3.00"))
        self.assertEqual(sale.commission_amount, Decimal("300000.00"))

    def test_other_seller_on_friday_is_still_1_percent(self):
        sale = self.make_sale(
            "80000000", seller=self.other_seller, sale_datetime=_friday_at()
        )
        self.assertEqual(sale.commission_rate, Decimal("1.00"))
        self.assertEqual(sale.commission_amount, Decimal("800000.00"))

    def test_other_sale_is_1_percent(self):
        sale = self.make_sale("10000000", seller=self.other_seller)
        self.assertFalse(sale.seller_is_self)
        self.assertEqual(sale.commission_rate, Decimal("1.00"))
        self.assertEqual(sale.commission_amount, Decimal("100000.00"))

    def test_custom_friday_rate_is_used(self):
        settings_obj = AppSettings.load()
        settings_obj.commission_normal = Decimal("1.00")
        settings_obj.commission_self = Decimal("5.00")
        settings_obj.save()
        sale = self.make_sale("10000000", sale_datetime=_friday_at())
        self.assertEqual(sale.commission_rate, Decimal("5.00"))
        self.assertEqual(sale.commission_amount, Decimal("500000.00"))
        other = self.make_sale("10000000", seller=self.other_seller)
        self.assertEqual(other.commission_rate, Decimal("1.00"))

    def test_rate_is_snapshotted_on_sale(self):
        sale = self.make_sale("10000000", sale_datetime=_friday_at())
        settings_obj = AppSettings.load()
        settings_obj.commission_mode = AppSettings.CommissionMode.SUM
        settings_obj.commission_normal = Decimal("2.00")
        settings_obj.commission_self = Decimal("5.00")
        settings_obj.save()
        sale.refresh_from_db()
        self.assertEqual(sale.commission_rate, Decimal("3.00"))
        self.assertEqual(sale.commission_amount, Decimal("300000.00"))
        new_sale = self.make_sale("10000000", sale_datetime=_friday_at())
        self.assertEqual(new_sale.commission_rate, Decimal("5.00"))

    def test_settings_recalc_button_updates_old_sales(self):
        sale = self.make_sale("10000000", sale_datetime=_friday_at())
        Sale.objects.filter(pk=sale.pk).update(
            commission_rate=Decimal("1.00"),
            commission_amount=Decimal("100000.00"),
        )
        response = self.client.post("/settings/", {"action": "recalc_commissions"})
        self.assertEqual(response.status_code, 302)
        sale.refresh_from_db()
        self.assertEqual(sale.commission_rate, Decimal("3.00"))
        self.assertEqual(sale.commission_amount, Decimal("300000.00"))

    def test_recalc_all_commissions_fixes_old_snapshots(self):
        sale = self.make_sale("10000000", sale_datetime=_friday_at())
        # فروش قدیمی که با قاعدهٔ قبلی اشتباه ۱٪ ثبت شده بود.
        Sale.objects.filter(pk=sale.pk).update(
            commission_rate=Decimal("1.00"),
            commission_amount=Decimal("100000.00"),
        )
        result = recalc_all_commissions()
        sale.refresh_from_db()
        self.assertEqual(sale.commission_rate, Decimal("3.00"))
        self.assertEqual(sale.commission_amount, Decimal("300000.00"))
        self.assertGreaterEqual(result["changed"], 1)

    def test_return_reverses_commission(self):
        sale = self.make_sale("10000000", sale_datetime=_friday_at())
        change_sale_status(sale, Sale.Status.RETURNED)
        sale.refresh_from_db()
        self.assertEqual(sale.status, Sale.Status.RETURNED)
        self.assertEqual(sale.commission_amount, Decimal("300000.00"))
        self.assertEqual(sale.commission_reversed, Decimal("300000.00"))
        self.assertEqual(sale.net_commission, Decimal("0.00"))
        totals = commission_totals()
        self.assertEqual(totals["earned"], Decimal("300000.00"))
        self.assertEqual(totals["reversed"], Decimal("300000.00"))
        self.assertEqual(totals["net"], Decimal("0.00"))
        self.assertEqual(totals["payable"], Decimal("0.00"))

    def test_payout_document_reduces_payable_and_tracks_sale(self):
        sale = self.make_sale("10000000", sale_datetime=_friday_at())
        record_commission_payout(
            amount=Decimal("120000"), paid_at=timezone.localdate(), note="دریافت آزمایشی"
        )
        sale.refresh_from_db()
        totals = commission_totals()
        self.assertEqual(totals["paid"], Decimal("120000.00"))
        self.assertEqual(totals["unpaid"], Decimal("180000.00"))
        self.assertEqual(totals["payable"], Decimal("180000.00"))
        self.assertEqual(sale.commission_paid_amount, Decimal("120000.00"))
        self.assertEqual(sale.commission_remaining_amount, Decimal("180000.00"))
        self.assertEqual(sale.commission_status, "partial")

    def test_legacy_settlement_is_not_deducted_from_sale_commission(self):
        self.make_sale("10000000", sale_datetime=_friday_at())
        CommissionSettlement.objects.create(
            amount=Decimal("5000000"), title="پورسانت برج", note="پورسانت برج"
        )
        totals = commission_totals()
        # پورسانت برج تا وقتی دریافتی ثبت نشود، طلب پرداخت‌نشده است و از
        # پورسانت فروش‌ها کم نمی‌شود.
        self.assertEqual(totals["legacy_received"], Decimal("0.00"))
        self.assertEqual(totals["legacy_outstanding"], Decimal("5000000.00"))
        self.assertEqual(totals["unpaid"], Decimal("300000.00"))
        self.assertEqual(totals["paid"], Decimal("0.00"))

    def test_legacy_settlement_can_be_left_out_of_the_balance(self):
        CommissionSettlement.objects.create(
            amount=Decimal("64500000"), title="پورسانت برج ۸"
        )
        CommissionSettlement.objects.filter(title="پورسانت برج ۸").update(
            counts_in_balance=False
        )
        totals = commission_totals()
        self.assertEqual(totals["legacy_outstanding"], Decimal("0.00"))
        self.assertEqual(totals["legacy_excluded"], Decimal("64500000.00"))
        rows = legacy_commission_rows()
        self.assertEqual(rows[0]["counts"], False)
        # صفحهٔ حساب امانی باید هر دو سمت ماجرا را نشان دهد: هم برچسب ردیف
        # کنارگذاشته‌شده و هم مبلغی که از جمع بیرون مانده.
        response = self.client.get("/trust/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "در مانده حساب نیست")
        self.assertContains(response, "از جمع کنار گذاشته شده")
        self.assertContains(response, "64,500,000")

    def test_legacy_settlement_with_future_due_date_counts_only_from_that_date(self):
        # پورسانت برج ۸ (آبان) از آخر آذر به مانده اضافه می‌شود.
        CommissionSettlement.objects.create(
            amount=Decimal("64500000"),
            title="پورسانت برج ۸",
            counts_from=date(2026, 12, 21),
        )
        before = commission_totals(today=date(2026, 12, 5))
        self.assertEqual(before["legacy_outstanding"], Decimal("0.00"))
        self.assertEqual(before["legacy_scheduled"], Decimal("64500000.00"))
        self.assertEqual(before["legacy_excluded"], Decimal("0.00"))
        rows = legacy_commission_rows(today=date(2026, 12, 5))
        self.assertTrue(rows[0]["scheduled"])
        self.assertFalse(rows[0]["counts"])
        after = commission_totals(today=date(2026, 12, 22))
        self.assertEqual(after["legacy_outstanding"], Decimal("64500000.00"))
        self.assertEqual(after["legacy_scheduled"], Decimal("0.00"))
        response = self.client.get("/trust/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "64,500,000")

    def _edit(self, sale, **changes):
        data = {
            "customer": sale.customer,
            "seller": sale.seller,
            "product_name": sale.product_name,
            "total_amount": sale.total_amount,
            "store_profit_percent": Decimal("12"),
            "sale_datetime": sale.sale_datetime,
            "payment_type": Sale.PaymentType.CASH,
            "status": Sale.Status.ACTIVE,
            "down_payment": Decimal("0"),
            "installment_count": 0,
        }
        data.update(changes)
        return update_sale(sale, data)

    def test_changing_seller_to_partner_recalculates_rate(self):
        sale = self.make_sale("10000000", sale_datetime=_friday_at())
        self.assertEqual(sale.commission_rate, Decimal("3.00"))
        self._edit(sale, seller=self.other_seller)
        sale.refresh_from_db()
        self.assertFalse(sale.seller_is_self)
        self.assertEqual(sale.commission_rate, Decimal("1.00"))
        self.assertEqual(sale.commission_amount, Decimal("100000.00"))

    def test_edit_keeps_self_rate_on_any_weekday(self):
        sale = self.make_sale("10000000", sale_datetime=_friday_at())
        self.assertEqual(sale.commission_rate, Decimal("3.00"))
        self._edit(sale, sale_datetime=_friday_at() - timedelta(days=1))
        sale.refresh_from_db()
        self.assertEqual(sale.commission_rate, Decimal("3.00"))
        self.assertEqual(sale.commission_amount, Decimal("300000.00"))
        self._edit(sale, sale_datetime=_friday_at())
        sale.refresh_from_db()
        self.assertEqual(sale.commission_rate, Decimal("3.00"))
        self.assertEqual(sale.commission_amount, Decimal("300000.00"))

    def test_payout_cannot_exceed_unpaid_commission(self):
        self.make_sale("10000000", sale_datetime=_friday_at())
        with self.assertRaises(LedgerError):
            record_commission_payout(amount=Decimal("400000"), paid_at=timezone.localdate())

    def test_collected_base_recalculates_on_payment(self):
        settings_obj = AppSettings.load()
        settings_obj.commission_base = AppSettings.CommissionBase.COLLECTED
        settings_obj.save()
        sale = self.make_sale("10000000", sale_datetime=_friday_at())
        self.assertEqual(sale.commission_amount, Decimal("0.00"))
        self.make_payment("5000000", sale=sale)
        sale.refresh_from_db()
        self.assertEqual(sale.commission_base_amount, Decimal("5000000.00"))
        self.assertEqual(sale.commission_amount, Decimal("150000.00"))
        self.make_payment("2000000", sale=sale)
        sale.refresh_from_db()
        self.assertEqual(sale.commission_amount, Decimal("210000.00"))


class InstallmentTests(LedgerTestCase):
    def test_installment_split_sums_to_total(self):
        sale = self.make_sale(
            "10000000",
            payment_type=Sale.PaymentType.INSTALLMENT,
            installment_count=3,
        )
        items = list(sale.installments.order_by("number"))
        self.assertEqual(len(items), 3)
        self.assertEqual(sum(item.amount for item in items), Decimal("10000000.00"))
        self.assertEqual(items[0].amount, Decimal("3333333.33"))
        self.assertEqual(items[-1].amount, Decimal("3333333.34"))

    def test_down_payment_reduces_installment_base(self):
        sale = self.make_sale(
            "12000000",
            payment_type=Sale.PaymentType.INSTALLMENT,
            installment_count=3,
            down_payment="3000000",
        )
        self.assertEqual(sum(item.amount for item in sale.installments.all()), Decimal("9000000.00"))
        self.assertEqual(sale.paid_amount, Decimal("3000000.00"))
        self.assertEqual(sale.remaining_amount, Decimal("9000000.00"))

    def test_installment_plan_never_exceeds_sale_total(self):
        sale = self.make_sale(
            "10000000",
            payment_type=Sale.PaymentType.INSTALLMENT,
            installment_count=4,
            down_payment="1000000",
        )
        total_plan = sale.down_payment + sum(item.amount for item in sale.installments.all())
        self.assertEqual(total_plan, sale.total_amount)
        with self.assertRaises(LedgerError):
            self.make_sale(
                "10000000",
                payment_type=Sale.PaymentType.INSTALLMENT,
                installment_count=2,
                down_payment="10000000",
            )

    def test_partial_installment_payment(self):
        sale = self.make_sale(
            "12000000",
            payment_type=Sale.PaymentType.INSTALLMENT,
            installment_count=3,
        )
        first = sale.installments.order_by("number").first()
        payment = self.make_payment("1500000", sale=sale)
        first.refresh_from_db()
        self.assertEqual(first.paid_amount, Decimal("1500000.00"))
        self.assertEqual(first.remaining_amount, Decimal("2500000.00"))
        self.assertEqual(installment_status(first), "partial")
        self.assertEqual(payment.allocated_amount, Decimal("1500000.00"))

    def test_void_payment_frees_installment_and_audits(self):
        sale = self.make_sale(
            "12000000",
            payment_type=Sale.PaymentType.INSTALLMENT,
            installment_count=3,
        )
        first = sale.installments.order_by("number").first()
        payment = self.make_payment("1500000", sale=sale)
        void_payment(payment)
        first.refresh_from_db()
        self.assertEqual(first.paid_amount, Decimal("0.00"))
        self.assertEqual(installment_status(first), "pending")
        self.assertTrue(AuditLog.objects.filter(entity="payment", action="void").exists())

    def test_manual_allocation_targets_specific_installment(self):
        sale = self.make_sale(
            "12000000",
            payment_type=Sale.PaymentType.INSTALLMENT,
            installment_count=3,
        )
        items = list(sale.installments.order_by("number"))
        create_payment(
            {
                "customer": self.customer,
                "sale": sale,
                "amount": Decimal("4000000"),
                "paid_at": timezone.now(),
                "method": Payment.Method.POS,
                "pos": self.pos,
            },
            manual_allocations={items[1].pk: Decimal("4000000")},
        )
        items[0].refresh_from_db()
        items[1].refresh_from_db()
        self.assertEqual(items[0].paid_amount, Decimal("0.00"))
        self.assertEqual(items[1].paid_amount, Decimal("4000000.00"))

    def test_manual_allocation_cannot_exceed_payment(self):
        sale = self.make_sale(
            "12000000",
            payment_type=Sale.PaymentType.INSTALLMENT,
            installment_count=3,
        )
        first = sale.installments.order_by("number").first()
        with self.assertRaises(LedgerError):
            create_payment(
                {
                    "customer": self.customer,
                    "sale": sale,
                    "amount": Decimal("1000000"),
                    "paid_at": timezone.now(),
                    "method": Payment.Method.CASH,
                },
                manual_allocations={first.pk: Decimal("2000000")},
            )


class PaymentTests(LedgerTestCase):
    def test_duplicate_payment_is_blocked_until_confirmed(self):
        sale = self.make_sale("10000000")
        self.make_payment("1000000", sale=sale)
        with self.assertRaises(DuplicatePaymentError):
            self.make_payment("1000000", sale=sale)
        self.make_payment("1000000", sale=sale, confirm_duplicate=True)
        self.assertEqual(sale.payments.filter(is_void=False).count(), 2)
        self.assertEqual(sale.paid_amount, Decimal("2000000.00"))

    def test_overpay_requires_confirmation(self):
        sale = self.make_sale("10000000")
        with self.assertRaises(LedgerError):
            self.make_payment("11000000", sale=sale)
        payment = self.make_payment("11000000", sale=sale, confirm_overpay=True)
        self.assertEqual(payment.amount, Decimal("11000000.00"))
        self.assertEqual(sale.remaining_amount, Decimal("0.00"))

    def test_payment_for_other_customers_sale_is_rejected(self):
        sale = self.make_sale("10000000")
        with self.assertRaises(LedgerError):
            self.make_payment(
                "1000000", sale=sale, customer=self.other_customer
            )

    def test_unlinked_payment_is_allowed_and_flagged(self):
        payment = self.make_payment("2000000", customer=self.other_customer, sale=None)
        self.assertTrue(payment.is_unlinked)
        totals = customer_totals(self.other_customer)
        self.assertEqual(totals["total_paid"], Decimal("2000000.00"))
        self.assertEqual(totals["balance"], Decimal("-2000000.00"))

    def test_duplicate_and_unlinked_anomalies_are_detected(self):
        sale = self.make_sale("10000000")
        self.make_payment("3000000", sale=sale)
        self.make_payment("3000000", sale=sale, confirm_duplicate=True)
        self.make_payment("1000000", customer=self.other_customer, sale=None)
        kinds = {item["kind"] for item in anomalies()}
        self.assertIn("duplicate_payment", kinds)
        self.assertIn("unlinked_payment", kinds)


class AiKeyFormTests(LedgerTestCase):
    def test_blank_key_keeps_existing_secret(self):
        profile = AiProfile.objects.create(
            name="پروفایل تست",
            base_url="https://api.openai.com/v1",
            api_key="sk-secret-1234",
            model="gpt-4o-mini",
        )
        form = AiProfileForm(
            data={
                "name": "پروفایل تست",
                "base_url": "https://api.openai.com/v1",
                "api_key": "",
                "model": "gpt-4o-mini",
                "vision_model": "gpt-4o-mini",
                "extra_prompt": "",
                "active": "on",
            },
            instance=profile,
        )
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        profile.refresh_from_db()
        self.assertEqual(profile.api_key, "sk-secret-1234")
        self.assertEqual(profile.masked_key, "••••••••1234")


class JalaliAndAmountTests(SimpleTestCase):
    def test_short_jalali_date_uses_current_year(self):
        parsed = parse_jalali_date("۱۱/۲۵")
        self.assertIsNotNone(parsed)
        rendered = format_jalali(parsed)
        self.assertTrue(rendered.endswith("/۱۱/۲۵"))
        self.assertTrue(rendered.startswith("۱۴"))

    def test_full_jalali_date_roundtrip(self):
        parsed = parse_jalali_date("۱۴۰۳/۰۵/۱۲")
        self.assertIsNotNone(parsed)
        self.assertEqual(format_jalali(parsed), "۱۴۰۳/۰۵/۱۲")

    def test_amount_units_and_ambiguity(self):
        amount, currency, reason = parse_amount_text("۲۸ میلیون تومان")
        self.assertEqual(amount, Decimal("28000000.00"))
        self.assertEqual(currency, "toman")
        self.assertEqual(reason, "")
        amount, _, _ = parse_amount_text("۵ م")
        self.assertEqual(amount, Decimal("5000000.00"))
        amount, _, _ = parse_amount_text("۱۲ هزار")
        self.assertEqual(amount, Decimal("12000.00"))
        amount, _, reason = parse_amount_text("۲/۵۰۰")
        self.assertIsNone(amount)
        self.assertTrue(reason)

    def test_rial_to_toman_conversion(self):
        self.assertEqual(
            convert_currency(Decimal("50000000"), "rial", "toman"), Decimal("5000000.00")
        )
        self.assertEqual(
            convert_currency(Decimal("5000000"), "toman", "rial"), Decimal("50000000.00")
        )


class AiJsonTests(SimpleTestCase):
    def test_parse_json_accepts_fenced_and_wrapped_json(self):
        self.assertEqual(ai.parse_json('```json\n{"rows": []}\n```'), {"rows": []})
        self.assertEqual(ai.parse_json('پاسخ: {"rows": [1]} پایان'), {"rows": [1]})

    def test_parse_json_rejects_invalid(self):
        with self.assertRaises(ai.AIError):
            ai.parse_json("این JSON نیست")

    def test_error_messages_are_persian_and_safe(self):
        self.assertIn("کلید", ai._error_message(401, "invalid key"))
        self.assertIn("مدل", ai._error_message(404, "model not found"))
        self.assertIn("سرویس", ai._error_message(500, "timeout"))


class AiImportTests(LedgerTestCase):
    def setUp(self):
        super().setUp()
        self.profile = AiProfile.objects.create(
            name="پروفایل تست",
            base_url="https://example.invalid/v1",
            api_key="sk-test",
            model="gpt-4o-mini",
            vision_model="gpt-4o-mini",
        )
        self.page = ImportPage.objects.create(
            image=SimpleUploadedFile("page.jpg", b"fake-image", content_type="image/jpeg")
        )

    def test_ai_rows_never_touch_ledger_before_approval(self):
        rows = [
            {
                "kind": "sale",
                "customer_name": "خانم رضایی",
                "seller_name": "همکار رضا",
                "product_name": "یخچال ساید",
                "amount_text": "۲۸ میلیون تومان",
                "currency": "toman",
                "date_text": "۱۴۰۳/۰۵/۱۲",
                "confidence": 0.92,
            },
            {
                "kind": "sale",
                "customer_name": "آقای کریمی",
                "product_name": "ماشین لباسشویی",
                "amount_text": "۲/۵۰۰",
                "date_text": "۱۱/۲۵",
                "confidence": 0.35,
            },
        ]
        with patch("ledger.import_service.ai.extract_ledger", return_value={"rows": rows, "raw": {}}):
            process_page(self.page, self.profile)

        self.page.refresh_from_db()
        self.assertEqual(self.page.status, ImportPage.Status.REVIEWED)
        self.assertEqual(self.page.rows.count(), 2)
        # قانون طلایی: هیچ فروش/پرداختی ساخته نمی‌شود
        self.assertEqual(Sale.objects.count(), 0)
        self.assertEqual(Payment.objects.count(), 0)

        first, second = list(self.page.rows.order_by("id"))
        self.assertEqual(first.amount, Decimal("28000000.00"))
        self.assertEqual(first.parsed_date, parse_jalali_date("۱۴۰۳/۰۵/۱۲"))
        self.assertEqual(first.issues, [])
        self.assertEqual(second.amount, None)
        self.assertTrue(second.issues)
        self.assertTrue(any("مبهم" in issue for issue in second.issues))
        self.assertEqual(second.status, ImportRow.Status.PENDING)

    def test_process_page_records_error_without_crashing(self):
        with patch("ledger.import_service.ai.extract_ledger", side_effect=ai.AIError("قطع ارتباط")):
            process_page(self.page, self.profile)
        self.page.refresh_from_db()
        self.assertEqual(self.page.status, ImportPage.Status.ERROR)
        self.assertIn("قطع ارتباط", self.page.error)
        self.assertEqual(Sale.objects.count(), 0)

    def test_commit_requires_approval_and_links_source_page(self):
        row = ImportRow.objects.create(
            page=self.page,
            kind=ImportRow.Kind.SALE,
            customer_name="خانم رضایی",
            product_name="یخچال ساید",
            amount=Decimal("28000000"),
            currency=AppSettings.Currency.TOMAN,
            parsed_date=parse_jalali_date("۱۴۰۳/۰۵/۱۲"),
            time_text="17:00",
            issues=[],
        )
        with self.assertRaises(LedgerError):
            commit_row(row)

        row.status = ImportRow.Status.APPROVED
        row.save()
        commit_row(row)
        row.refresh_from_db()
        self.assertEqual(row.status, ImportRow.Status.COMMITTED)
        sale = row.committed_sale
        self.assertIsNotNone(sale)
        self.assertEqual(sale.total_amount, Decimal("28000000.00"))
        self.assertEqual(sale.source_import_page_id, self.page.pk)
        self.assertEqual(sale.seller.name, "جمعه")
        self.assertTrue(
            AuditLog.objects.filter(entity="sale", source=AuditLog.Source.AI_IMPORT).exists()
        )

        # ثبت دوباره همان ردیف ممکن نیست (جلوگیری از دوباره‌شماری)
        with self.assertRaises(LedgerError):
            commit_row(row)
        self.assertEqual(Sale.objects.count(), 1)

    def test_duplicate_import_needs_explicit_confirmation(self):
        self.make_sale(
            "5000000",
            product_name="یخچال ساید",
            sale_datetime=timezone.make_aware(
                timezone.datetime(2024, 8, 2, 12, 0)
            ),
        )
        row = ImportRow.objects.create(
            page=self.page,
            kind=ImportRow.Kind.SALE,
            customer_name=self.customer.name,
            customer=self.customer,
            product_name="یخچال ساید",
            amount=Decimal("5000000"),
            currency=AppSettings.Currency.TOMAN,
            parsed_date=parse_jalali_date("۱۴۰۳/۰۵/۱۲"),
            status=ImportRow.Status.APPROVED,
        )
        with self.assertRaises(LedgerError):
            commit_row(row)
        row.duplicate_confirmed = True
        row.save()
        commit_row(row)
        self.assertEqual(Sale.objects.count(), 2)

    def test_normalize_missing_fields_are_flagged(self):
        data = normalize_row({"kind": "sale", "confidence": 0.9}, AppSettings.load())
        self.assertIsNone(data["amount"])
        self.assertIsNone(data["parsed_date"])
        self.assertTrue(any("نام مشتری" in issue for issue in data["issues"]))
        self.assertTrue(any("مبلغ" in issue for issue in data["issues"]))


class DemoDataTests(LedgerTestCase):
    def test_demo_data_is_created_and_only_demo_rows_are_purged(self):
        real_sale = self.make_sale("7000000")
        create_demo_data()
        self.assertTrue(Customer.objects.filter(note__contains="آزمایشی").exists())
        self.assertGreater(Sale.objects.count(), 1)
        self.assertTrue(PosDevice.objects.filter(name__contains="آزمایشی").exists())

        counts = purge_demo_data()
        self.assertGreater(counts["sales"], 0)
        self.assertFalse(Customer.objects.filter(note__contains="آزمایشی").exists())
        self.assertFalse(PosDevice.objects.filter(name__contains="آزمایشی").exists())
        self.assertEqual(Sale.objects.count(), 1)
        self.assertTrue(Sale.objects.filter(pk=real_sale.pk).exists())

    def test_demo_endpoint_requires_confirmation_for_purge(self):
        create_demo_data()
        self.client.post("/settings/demo/", {"action": "purge"})
        self.assertTrue(Customer.objects.filter(note__contains="آزمایشی").exists())
        self.client.post("/settings/demo/", {"action": "purge", "confirm": "1"})
        self.assertFalse(Customer.objects.filter(note__contains="آزمایشی").exists())


class BackupTests(SimpleTestCase):
    def _write_fake_db(self, path: Path) -> None:
        conn = sqlite3.connect(path)
        conn.execute("CREATE TABLE ledger_aiprofile (id integer primary key, api_key text)")
        conn.execute("INSERT INTO ledger_aiprofile (api_key) VALUES ('sk-super-secret')")
        conn.commit()
        conn.close()

    def test_backup_contains_db_and_media_and_can_drop_the_key(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            db_path = root / "source.sqlite3"
            self._write_fake_db(db_path)
            media = root / "media"
            (media / "ledger" / "pages").mkdir(parents=True)
            (media / "ledger" / "pages" / "a.jpg").write_bytes(b"image-bytes")

            original_name = django_settings.DATABASES["default"]["NAME"]
            django_settings.DATABASES["default"]["NAME"] = str(db_path)
            try:
                with override_settings(MEDIA_ROOT=media, DATA_DIR=root):
                    without_key = build_backup(include_ai_key=False)
                    with_key = build_backup(include_ai_key=True)
            finally:
                django_settings.DATABASES["default"]["NAME"] = original_name

            with zipfile.ZipFile(io.BytesIO(without_key)) as archive:
                names = archive.namelist()
                self.assertIn("db.sqlite3", names)
                self.assertIn("media/ledger/pages/a.jpg", names)
                self.assertIn("BACKUP-README.txt", names)
                extracted = root / "extracted.sqlite3"
                extracted.write_bytes(archive.read("db.sqlite3"))

            conn = sqlite3.connect(extracted)
            try:
                self.assertEqual(
                    conn.execute("SELECT api_key FROM ledger_aiprofile").fetchone()[0], ""
                )
            finally:
                conn.close()

            with zipfile.ZipFile(io.BytesIO(with_key)) as archive:
                extracted_with_key = root / "extracted-key.sqlite3"
                extracted_with_key.write_bytes(archive.read("db.sqlite3"))
            conn = sqlite3.connect(extracted_with_key)
            try:
                self.assertEqual(
                    conn.execute("SELECT api_key FROM ledger_aiprofile").fetchone()[0],
                    "sk-super-secret",
                )
            finally:
                conn.close()


class RestoreTests(SimpleTestCase):
    def _archive(self, db_path: Path) -> bytes:
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.write(db_path, "db.sqlite3")
            archive.writestr("media/new-receipt.txt", "ok")
        return buffer.getvalue()

    def test_restore_replaces_database_and_media(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "incoming.sqlite3"
            conn = sqlite3.connect(source)
            conn.execute("CREATE TABLE marker (value text)")
            conn.execute("INSERT INTO marker (value) VALUES ('restored')")
            conn.commit()
            conn.close()

            target = root / "target.sqlite3"
            target.write_bytes(b"old-database")
            media = root / "media"
            media.mkdir()
            payload = self._archive(source)

            original_name = django_settings.DATABASES["default"]["NAME"]
            django_settings.DATABASES["default"]["NAME"] = str(target)
            try:
                with override_settings(MEDIA_ROOT=media, DATA_DIR=root):
                    restore_backup(SimpleUploadedFile("backup.zip", payload))
            finally:
                django_settings.DATABASES["default"]["NAME"] = original_name

            conn = sqlite3.connect(target)
            try:
                self.assertEqual(
                    conn.execute("SELECT value FROM marker").fetchone()[0], "restored"
                )
            finally:
                conn.close()
            self.assertTrue((media / "new-receipt.txt").exists())
            self.assertTrue(list(root.glob("before-restore-*.sqlite3")))

    def test_restore_rejects_invalid_zip_and_zip_slip(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            media = root / "media"
            media.mkdir()
            with override_settings(MEDIA_ROOT=media, DATA_DIR=root):
                with self.assertRaises(LedgerError):
                    restore_backup(SimpleUploadedFile("bad.zip", b"not-a-zip"))

                buffer = io.BytesIO()
                with zipfile.ZipFile(buffer, "w") as archive:
                    archive.writestr("../evil.txt", "x")
                    archive.writestr("db.sqlite3", b"x")
                with self.assertRaises(LedgerError):
                    restore_backup(SimpleUploadedFile("evil.zip", buffer.getvalue()))
            self.assertFalse((root.parent / "evil.txt").exists())


class MyInstallmentTests(LedgerTestCase):
    def make_mine(self, amount="2000000", days=5, title="قسط یخچال خانه"):
        return create_my_installments(
            [
                {
                    "title": title,
                    "creditor": "فروشگاه لوازم خانگی",
                    "amount": Decimal(amount),
                    "due_date": timezone.localdate() + timedelta(days=days),
                }
            ]
        )[0]

    def test_create_pay_and_totals(self):
        first = self.make_mine()
        second = self.make_mine(amount="3000000", days=-3, title="قسط ماشین لباسشویی")
        self.assertEqual(MyInstallment.objects.count(), 2)
        totals = my_installment_totals()
        self.assertEqual(totals["open_count"], 2)
        self.assertEqual(totals["open_total"], Decimal("5000000.00"))
        self.assertEqual(totals["overdue_count"], 1)
        self.assertEqual(totals["overdue_total"], Decimal("3000000.00"))

        pay_my_installment(first)
        first.refresh_from_db()
        self.assertEqual(first.status, MyInstallment.Status.PAID)
        self.assertEqual(first.remaining_amount, Decimal("0.00"))
        self.assertIsNotNone(first.paid_date)
        totals = my_installment_totals()
        self.assertEqual(totals["open_total"], Decimal("3000000.00"))
        self.assertEqual(totals["open_count"], 1)
        self.assertTrue(AuditLog.objects.filter(entity="my_installment", action="pay").exists())

        with self.assertRaises(LedgerError):
            pay_my_installment(first)

        reset_my_installment(first)
        first.refresh_from_db()
        self.assertEqual(first.status, MyInstallment.Status.OPEN)
        self.assertEqual(first.paid_amount, Decimal("0.00"))

    def test_partial_payment_cannot_exceed_amount(self):
        item = self.make_mine(amount="1000000")
        pay_my_installment(item, amount=Decimal("400000"))
        item.refresh_from_db()
        self.assertEqual(item.remaining_amount, Decimal("600000.00"))
        self.assertEqual(item.status, MyInstallment.Status.OPEN)
        with self.assertRaises(LedgerError):
            pay_my_installment(item, amount=Decimal("700000"))

    def test_my_installment_pages(self):
        item = self.make_mine()
        self.assertEqual(self.client.get("/installments/mine/").status_code, 200)
        self.assertEqual(self.client.get("/installments/mine/new/").status_code, 200)
        self.client.post(
            "/installments/mine/new/",
            {
                "title": "قسط فرش",
                "creditor": "",
                "amount": "1500000",
                "due_date": "۱۴۰۴/۰۲/۱۰",
                "count": "3",
                "note": "",
            },
        )
        self.assertEqual(MyInstallment.objects.filter(title="قسط فرش").count(), 3)
        self.client.post(f"/installments/mine/{item.pk}/pay/")
        item.refresh_from_db()
        self.assertEqual(item.status, MyInstallment.Status.PAID)


class ChequeTests(LedgerTestCase):
    def make_cheque(self, amount="4000000", sale=None, customer=None, due_days=3):
        return create_cheque(
            {
                "customer": customer or (sale.customer if sale else self.customer),
                "sale": sale,
                "amount": Decimal(amount),
                "number": "چک ۱۲۳۴۵۶",
                "bank_name": "ملت",
                "due_date": timezone.localdate() + timedelta(days=due_days),
                "pos": self.pos,
                "note": "",
            }
        )

    def test_cheque_is_not_money_until_deposited(self):
        sale = self.make_sale(
            "12000000",
            payment_type=Sale.PaymentType.INSTALLMENT,
            installment_count=3,
            down_payment="0",
        )
        cheque = self.make_cheque("4000000", sale=sale)
        first = sale.installments.order_by("number").first()
        self.assertEqual(Payment.objects.count(), 0)
        self.assertEqual(first.paid_amount, Decimal("0.00"))
        self.assertEqual(cheque_totals()["received_total"], Decimal("4000000.00"))
        self.assertEqual(cheque_totals()["received_count"], 1)

        deposit_cheque(cheque)
        cheque.refresh_from_db()
        self.assertEqual(cheque.status, Cheque.Status.DEPOSITED)
        self.assertIsNotNone(cheque.deposited_date)
        self.assertEqual(cheque.payment.method, Payment.Method.CHEQUE)
        self.assertEqual(cheque.payment.amount, Decimal("4000000.00"))
        self.assertEqual(cheque.payment.reference, "چک ۱۲۳۴۵۶")
        first.refresh_from_db()
        self.assertEqual(first.paid_amount, Decimal("4000000.00"))
        self.assertEqual(
            customer_totals(self.customer)["total_paid"], Decimal("4000000.00")
        )
        self.assertTrue(AuditLog.objects.filter(entity="cheque", action="deposit").exists())

        with self.assertRaises(LedgerError):
            deposit_cheque(cheque)

    def test_undo_deposit_voids_the_payment(self):
        cheque = self.make_cheque()
        deposit_cheque(cheque)
        payment = cheque.payment
        undo_cheque_deposit(cheque)
        cheque.refresh_from_db()
        payment.refresh_from_db()
        self.assertEqual(cheque.status, Cheque.Status.RECEIVED)
        self.assertIsNone(cheque.payment_id)
        self.assertIsNone(cheque.deposited_date)
        self.assertTrue(payment.is_void)
        self.assertEqual(customer_totals(self.customer)["total_paid"], Decimal("0.00"))

    def test_bounced_cheque_cannot_be_deposited(self):
        cheque = self.make_cheque()
        bounce_cheque(cheque)
        cheque.refresh_from_db()
        self.assertEqual(cheque.status, Cheque.Status.BOUNCED)
        with self.assertRaises(LedgerError):
            deposit_cheque(cheque)

    def test_deposited_cheque_cannot_bounce_before_undo(self):
        cheque = self.make_cheque()
        deposit_cheque(cheque)
        with self.assertRaises(LedgerError):
            bounce_cheque(cheque)

    def test_cheque_pages(self):
        self.assertEqual(self.client.get("/cheques/").status_code, 200)
        self.assertEqual(self.client.get("/cheques/new/").status_code, 200)
        self.client.post(
            "/cheques/new/",
            {
                "customer": self.customer.pk,
                "sale": "",
                "amount": "2500000",
                "number": "۹۹۸۸۷",
                "bank_name": "صادرات",
                "due_date": "۱۴۰۴/۰۳/۰۱",
                "pos": self.pos.pk,
                "note": "",
            },
        )
        cheque = Cheque.objects.get(number="۹۹۸۸۷")
        self.client.post(f"/cheques/{cheque.pk}/deposit/")
        cheque.refresh_from_db()
        self.assertEqual(cheque.status, Cheque.Status.DEPOSITED)
        self.assertEqual(Payment.objects.filter(method=Payment.Method.CHEQUE).count(), 1)


class PersianTextTests(SimpleTestCase):
    def test_name_key_ignores_arabic_letters_prefixes_and_spaces(self):
        self.assertEqual(name_key("خانم احمدي"), name_key("احمدی"))
        self.assertEqual(name_key("آقاي  رضائي"), name_key("رضایی"))
        self.assertEqual(name_key("  كريمي "), name_key("کریمی"))
        self.assertEqual(name_key("محمدرضا"), name_key("محمد رضا"))

    def test_similar_names_suggests_close_spellings(self):
        names = ["خانم احمدی", "آقای رضایی", "خانم کریمی"]
        self.assertIn("خانم احمدی", similar_names("احمدي", names))
        self.assertIn("آقای رضایی", similar_names("رضايي", names))
        self.assertNotIn("خانم کریمی", similar_names("احمدي", names))

    def test_amount_in_words(self):
        self.assertEqual(number_to_words(0), "صفر")
        self.assertEqual(number_to_words(2000000), "دو میلیون")
        self.assertEqual(number_to_words(125000), "صد و بیست و پنج هزار")
        self.assertEqual(number_to_words(1234567), "یک میلیون و دویست و سی و چهار هزار و پانصد و شصت و هفت")
        self.assertEqual(money_to_words(3000000), "سه میلیون تومان")



class WarningTests(LedgerTestCase):
    def sale_data(self, total="10000000", **kwargs):
        data = {
            "customer": self.customer,
            "seller": self.self_seller,
            "product_name": "یخچال آزمایشی",
            "model": "مدل تست",
            "total_amount": Decimal(total),
            "store_profit_percent": Decimal("0"),
            "sale_datetime": timezone.now(),
        }
        data.update(kwargs)
        return data

    def test_price_outlier_is_warned_not_blocked(self):
        self.make_sale("10000000")
        self.make_sale("10000000")
        warnings = sale_warnings(self.sale_data(total="100000000"))
        self.assertIn("price_high", {item["code"] for item in warnings})
        # هشدار مانع ثبت نیست
        self.make_sale("100000000")
        self.assertEqual(Sale.objects.count(), 3)

    def test_future_sale_date_is_warned(self):
        warnings = sale_warnings(
            self.sale_data(sale_datetime=timezone.now() + timedelta(days=3))
        )
        self.assertIn("future_date", {item["code"] for item in warnings})

    def test_payment_warnings_cover_overpay_future_and_duplicate(self):
        sale = self.make_sale("10000000")
        self.make_payment("1000000", sale=sale)
        warnings = payment_warnings(
            {
                "customer": self.customer,
                "sale": sale,
                "amount": Decimal("20000000"),
                "paid_at": timezone.now() + timedelta(days=1),
                "method": Payment.Method.POS,
            }
        )
        codes = {item["code"] for item in warnings}
        self.assertIn("overpay", codes)
        self.assertIn("future_date", codes)


class CustomerMergeTests(LedgerTestCase):
    def test_merge_moves_records_and_keeps_totals(self):
        sale = self.make_sale("10000000")
        self.make_payment("2000000", sale=sale)
        target = Customer.objects.create(name="خانم احمدی")
        before = customer_totals(self.customer)
        counts = merge_customers(self.customer, target)
        self.assertEqual(counts["sales"], 1)
        self.assertEqual(counts["payments"], 1)
        self.customer.refresh_from_db()
        self.assertTrue(self.customer.is_deleted)
        self.assertEqual(Sale.objects.get(pk=sale.pk).customer_id, target.pk)
        self.assertEqual(
            Payment.objects.filter(customer=target, is_void=False).count(), 1
        )
        after = customer_totals(target)
        self.assertEqual(after["total_sales"], before["total_sales"])
        self.assertEqual(after["total_paid"], before["total_paid"])
        self.assertTrue(AuditLog.objects.filter(entity="customer", action="merge").exists())

    def test_merge_rejects_same_customer(self):
        with self.assertRaises(LedgerError):
            merge_customers(self.customer, self.customer)


class TrashTests(LedgerTestCase):
    def test_customer_trash_and_restore(self):
        customer = Customer.objects.create(name="مشتری بی‌خرید")
        entry = move_to_trash(TrashEntry.Entity.CUSTOMER, customer)
        customer.refresh_from_db()
        self.assertTrue(customer.is_deleted)
        self.assertEqual(entry.days_left, 30)
        restore_from_trash(entry)
        customer.refresh_from_db()
        self.assertFalse(customer.is_deleted)

    def test_customer_with_sales_cannot_be_deleted(self):
        self.make_sale("5000000")
        with self.assertRaises(LedgerError):
            move_to_trash(TrashEntry.Entity.CUSTOMER, self.customer)

    def test_product_trash_and_restore(self):
        product = Product.objects.create(name="کالای حذفی", default_price=Decimal("1000"))
        entry = move_to_trash(TrashEntry.Entity.PRODUCT, product)
        product.refresh_from_db()
        self.assertTrue(product.is_deleted)
        restore_from_trash(entry)
        product.refresh_from_db()
        self.assertFalse(product.is_deleted)


class PeriodLockTests(LedgerTestCase):
    def test_locked_month_blocks_edits_until_unlocked(self):
        sale = self.make_sale("10000000")
        jdate = to_jalali_date(sale.sale_datetime.date())
        lock = PeriodLock.objects.create(year=jdate.year, month=jdate.month)
        with self.assertRaises(LedgerError):
            change_sale_status(sale, Sale.Status.CORRECTED)
        with self.assertRaises(LedgerError):
            self.make_payment("1000000", sale=sale)
        lock.active = False
        lock.save(update_fields=["active"])
        change_sale_status(sale, Sale.Status.CORRECTED)
        sale.refresh_from_db()
        self.assertEqual(sale.status, Sale.Status.CORRECTED)


class DayCloseTests(LedgerTestCase):
    def test_day_close_compares_reported_and_actual(self):
        self.make_payment("3000000")
        today = timezone.localdate()
        lines = day_close_lines(today, {"پوز ملت": Decimal("3500000")})
        row = next(line for line in lines if line["name"] == "پوز ملت")
        self.assertEqual(row["actual"], "3000000.00")
        self.assertEqual(row["reported"], "3500000.00")
        self.assertEqual(row["difference"], "-500000.00")
        close = save_day_close(today, {"پوز ملت": Decimal("3500000")})
        self.assertEqual(close.total_actual, Decimal("3000000.00"))
        self.assertEqual(close.total_reported, Decimal("3500000.00"))
        self.assertEqual(close.difference, Decimal("-500000.00"))
        self.assertEqual(DayClose.objects.count(), 1)


class QuickEntryKindsTests(LedgerTestCase):
    """ثبت سریع متن آزاد: AI نوع رکورد را تشخیص می‌دهد و فقط بعد از تأیید ذخیره می‌شود."""

    def setUp(self):
        super().setUp()
        AiProfile.objects.create(
            name="پروفایل تست",
            base_url="https://example.invalid/v1",
            api_key="sk-test",
            model="gpt-4o-mini",
            vision_model="gpt-4o-mini",
        )

    def preview(self, payload):
        with patch("ledger.views.ai.parse_quick_entry", return_value=payload):
            return self.client.post("/quick-entry/", {"text": "متن آزمایشی"})

    def test_payment_text_saves_only_after_confirm(self):
        response = self.preview(
            {
                "kind": "payment",
                "customer_name": "خانم احمدی",
                "amount_text": "۲ میلیون تومان",
                "payment_method": "pos",
                "pos_name": "پوز ملت",
                "time_text": "17:30",
            }
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "پرداخت / دریافت")
        self.assertEqual(Payment.objects.count(), 0)

        response = self.client.post("/quick-entry/", {"action": "confirm"})
        self.assertEqual(response.status_code, 302)
        payment = Payment.objects.get()
        self.assertEqual(payment.amount, Decimal("2000000.00"))
        self.assertEqual(payment.method, Payment.Method.POS)
        self.assertEqual(payment.customer, self.customer)
        self.assertIsNone(payment.sale)

    def test_cheque_text_creates_received_cheque(self):
        response = self.preview(
            {
                "kind": "cheque",
                "customer_name": "خانم احمدی",
                "amount_text": "۵ میلیون تومان",
                "cheque_number": "123456",
                "bank_name": "ملت",
                "due_date_text": "۱۴۰۵/۰۹/۱۵",
            }
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Cheque.objects.count(), 0)

        response = self.client.post("/quick-entry/", {"action": "confirm"})
        self.assertEqual(response.status_code, 302)
        cheque = Cheque.objects.get()
        self.assertEqual(cheque.amount, Decimal("5000000.00"))
        self.assertEqual(cheque.number, "123456")
        self.assertEqual(cheque.bank_name, "ملت")
        self.assertEqual(cheque.due_date, parse_jalali_date("۱۴۰۵/۰۹/۱۵"))
        self.assertEqual(cheque.status, Cheque.Status.RECEIVED)

    def test_customer_text_creates_new_customer(self):
        self.preview(
            {
                "kind": "customer",
                "customer_name": "آقای سلطانی",
                "customer_phone": "09121234567",
                "address": "تهران",
            }
        )
        self.assertFalse(Customer.objects.filter(name="آقای سلطانی").exists())

        response = self.client.post("/quick-entry/", {"action": "confirm"})
        self.assertEqual(response.status_code, 302)
        customer = Customer.objects.get(name="آقای سلطانی")
        self.assertEqual(customer.phone, "09121234567")
        self.assertEqual(customer.address, "تهران")

    def test_payment_without_customer_name_is_not_saved(self):
        response = self.preview(
            {
                "kind": "payment",
                "amount_text": "۲ میلیون تومان",
                "payment_method": "cash",
            }
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "نام مشتری را در متن بنویسید")
        self.assertContains(response, "بدون نام مشتری")
        self.assertEqual(Payment.objects.count(), 0)

        response = self.client.post("/quick-entry/", {"action": "confirm"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "نام مشتری در متن مشخص نیست")
        self.assertEqual(Payment.objects.count(), 0)
        self.assertFalse(Customer.objects.filter(name="مشتری ثبت سریع").exists())

    def test_cheque_without_customer_name_is_not_saved(self):
        self.preview(
            {
                "kind": "cheque",
                "amount_text": "۵ میلیون تومان",
                "cheque_number": "987654",
                "due_date_text": "۱۴۰۵/۰۹/۱۵",
            }
        )
        response = self.client.post("/quick-entry/", {"action": "confirm"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "نام مشتری در متن مشخص نیست")
        self.assertEqual(Cheque.objects.count(), 0)
        self.assertFalse(Customer.objects.filter(name="مشتری ثبت سریع").exists())

    def test_timeout_keeps_typed_text_and_shows_message(self):
        text = "۲ میلیون تومان از خانم احمدی گرفتم"
        with patch(
            "ledger.views.ai.parse_quick_entry",
            side_effect=ai.AITimeout(
                "پاسخ هوش مصنوعی در زمان مقرر نرسید (Timeout) حتی پس از تلاش دوباره."
            ),
        ):
            response = self.client.post("/quick-entry/", {"text": text})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, text)
        self.assertContains(response, "Timeout")
        self.assertIsNone(response.context["preview"])
        self.assertNotIn("quick_preview", self.client.session)

    def test_payment_links_single_open_sale(self):
        sale = self.make_sale("10000000")
        response = self.preview(
            {
                "kind": "payment",
                "customer_name": "خانم احمدی",
                "amount_text": "۲ میلیون تومان",
                "payment_method": "cash",
            }
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["preview"]["linked_sale_id"], sale.pk)
        self.assertContains(response, f"فروش #{sale.pk}")

        response = self.client.post("/quick-entry/", {"action": "confirm"})
        self.assertEqual(response.status_code, 302)
        payment = Payment.objects.get()
        self.assertEqual(payment.sale_id, sale.pk)

    def test_payment_with_several_open_sales_is_left_unlinked(self):
        self.make_sale("10000000")
        self.make_sale("5000000")
        response = self.preview(
            {
                "kind": "payment",
                "customer_name": "خانم احمدی",
                "amount_text": "۲ میلیون تومان",
                "payment_method": "cash",
            }
        )
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.context["preview"]["linked_sale_id"])
        self.assertContains(response, "چند فروش باز دارد")

        response = self.client.post("/quick-entry/", {"action": "confirm"})
        self.assertEqual(response.status_code, 302)
        payment = Payment.objects.get()
        self.assertIsNone(payment.sale_id)

    def test_cheque_links_single_open_sale(self):
        sale = self.make_sale("10000000")
        self.preview(
            {
                "kind": "cheque",
                "customer_name": "خانم احمدی",
                "amount_text": "۵ میلیون تومان",
                "cheque_number": "555111",
                "due_date_text": "۱۴۰۵/۰۹/۱۵",
            }
        )
        response = self.client.post("/quick-entry/", {"action": "confirm"})
        self.assertEqual(response.status_code, 302)
        cheque = Cheque.objects.get()
        self.assertEqual(cheque.sale_id, sale.pk)


class AiQuickTimeoutTests(SimpleTestCase):
    def _profile(self):
        return AiProfile(
            name="تست",
            base_url="https://example.invalid/v1",
            api_key="sk-test",
            model="gpt-4o-mini",
        )

    def test_chat_turns_read_timeout_into_persian_timeout_error(self):
        profile = self._profile()
        with patch("ledger.ai.urllib.request.urlopen", side_effect=TimeoutError):
            with self.assertRaises(ai.AITimeout) as ctx:
                ai.chat(profile, [{"role": "user", "content": "سلام"}], json_mode=False)
        self.assertIsInstance(ctx.exception, ai.AIError)
        self.assertIn("Timeout", str(ctx.exception))
        self.assertIn("اینترنت", str(ctx.exception))

    def test_quick_entry_retries_once_after_timeout(self):
        profile = self._profile()
        calls = []

        def fake_chat(*args, **kwargs):
            calls.append(kwargs.get("timeout"))
            if len(calls) == 1:
                raise ai.AITimeout("timeout")
            return ai.AIResult(text='{"kind": "payment"}', usage={})

        with patch("ledger.ai.chat", side_effect=fake_chat):
            data = ai.parse_quick_entry(profile, "۲ میلیون تومان از خانم احمدی گرفتم")
        self.assertEqual(data["kind"], "payment")
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0], calls[1])
        self.assertEqual(calls[0], django_settings.AI_QUICK_TIMEOUT)

    def test_quick_entry_reports_timeout_after_two_attempts(self):
        profile = self._profile()
        with patch("ledger.ai.chat", side_effect=ai.AITimeout("timeout")) as fake:
            with self.assertRaises(ai.AITimeout) as ctx:
                ai.parse_quick_entry(profile, "متن آزمایشی")
        self.assertEqual(fake.call_count, 2)
        self.assertIn("Timeout", str(ctx.exception))
        self.assertIn("دوباره", str(ctx.exception))

    def test_other_ai_errors_are_not_retried(self):
        profile = self._profile()
        with patch("ledger.ai.chat", side_effect=ai.AIError("کلید اشتباه")) as fake:
            with self.assertRaises(ai.AIError):
                ai.parse_quick_entry(profile, "متن آزمایشی")
        self.assertEqual(fake.call_count, 1)
