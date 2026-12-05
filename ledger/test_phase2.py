"""تست‌های فاز ۲: کد پستی اختیاری، پیشنهاد/ذخیره کالا، پرداخت و چک در فرم فروش،
و تست سطح صفحه برای قفل دوره، باز کردن قفل، بستن روز و دکمهٔ پاک‌سازی سطل بازیافت.
"""

from __future__ import annotations

import json
from datetime import timedelta
from decimal import Decimal

from django.utils import timezone

from .jalali import format_jalali, to_jalali_date
from .models import Cheque, PeriodLock, Product, Sale, TrashEntry
from .services import LedgerError, create_sale, update_sale
from .tests import LedgerTestCase


def build_sale_payload(test_case, **overrides) -> dict:
    payload = {
        "customer": "",
        "customer_name": "خانم تست فاز دو",
        "customer_phone": "09120000001",
        "customer_national_code": "",
        "customer_postal_code": "",
        "customer_address": "",
        "seller": test_case.self_seller.pk,
        "product": "",
        "product_name": "لباسشویی تست",
        "model": "X1",
        "total_amount": "10000000",
        "invoice_discount": "0",
        "sale_date": format_jalali(timezone.localdate()),
        "sale_time": "12:00",
        "payment_type": "cash",
        "status": "active",
        "down_payment": "0",
        "cash_amount": "0",
        "installment_count": "0",
        "first_due_date": "",
        "notes": "",
        "items_json": "",
        "cheques_json": "",
        # فروش آزمایشی ساعت ۱۲ است؛ اگر تست پیش از ظهر اجرا شود هشدار «تاریخ آینده» می‌دهد.
        "confirm_warnings": "1",
    }
    payload.update(overrides)
    return payload


def cheques_json(*rows) -> str:
    return json.dumps(list(rows), ensure_ascii=False)


class Phase2SaleFormTests(LedgerTestCase):
    def test_postal_code_is_optional_in_sale_form(self):
        response = self.client.post("/sales/new/", build_sale_payload(self))
        self.assertEqual(response.status_code, 302)
        sale = Sale.objects.latest("id")
        self.assertEqual(sale.customer.postal_code, "")

    def test_items_card_is_above_payment(self):
        """طبق طرح جدید، اقلام فاکتور پیش از بخش پرداخت و چک‌ها می‌آید."""
        response = self.client.get("/sales/new/")
        body = response.content.decode()
        self.assertLess(body.index("اقلام فاکتور"), body.index("پرداخت، چک‌ها و اقساط"))

    def test_new_product_name_is_saved_and_price_suggested(self):
        response = self.client.post("/sales/new/", build_sale_payload(self))
        self.assertEqual(response.status_code, 302)
        product = Product.objects.filter(name="لباسشویی تست").first()
        self.assertIsNotNone(product)
        # قیمت ردیف فرم به‌عنوان قیمت پیشنهادی کالای تازه ذخیره می‌شود.
        self.assertEqual(product.default_price, Decimal("10000000.00"))
        sale = Sale.objects.latest("id")
        self.assertEqual(sale.items.get().product_id, product.pk)

    def test_product_suggest_returns_last_price(self):
        self.client.post("/sales/new/", build_sale_payload(self))
        response = self.client.get("/products/suggest/", {"q": "لباسشويي"})
        self.assertEqual(response.status_code, 200)
        rows = response.json()["products"]
        self.assertTrue(rows)
        self.assertEqual(rows[0]["name"], "لباسشویی تست")
        self.assertEqual(rows[0]["last_price"], "10000000.00")

    def test_same_new_product_is_not_duplicated(self):
        self.client.post("/sales/new/", build_sale_payload(self))
        self.client.post(
            "/sales/new/", build_sale_payload(self, customer_name="آقای تست دوم")
        )
        self.assertEqual(Product.objects.filter(name="لباسشویی تست").count(), 1)

    def test_cash_and_cheque_payments_are_split(self):
        due = timezone.localdate() + timedelta(days=30)
        payload = build_sale_payload(
            self,
            payment_type="installment",
            down_payment="2000000",
            cash_amount="3000000",
            cheques_json=cheques_json(
                {
                    "number": "12345",
                    "bank_name": "ملت",
                    "amount": "5000000",
                    "due_date": format_jalali(due),
                }
            ),
        )
        response = self.client.post("/sales/new/", payload)
        self.assertEqual(response.status_code, 302)
        sale = Sale.objects.latest("id")
        self.assertEqual(sale.payment_type, Sale.PaymentType.INSTALLMENT)
        notes = sorted(sale.payments.values_list("note", flat=True))
        self.assertEqual(notes, ["پرداخت نقدی فروش", "پیش‌پرداخت فروش"])
        cheque = sale.cheques.get()
        self.assertEqual(cheque.amount, Decimal("5000000.00"))
        self.assertEqual(cheque.status, Cheque.Status.RECEIVED)
        installment = sale.installments.get()
        self.assertEqual(installment.due_date, due)
        self.assertEqual(installment.amount, Decimal("5000000.00"))

    def test_cheque_sum_mismatch_is_rejected(self):
        due = format_jalali(timezone.localdate() + timedelta(days=30))
        payload = build_sale_payload(
            self,
            down_payment="2000000",
            cash_amount="3000000",
            cheques_json=cheques_json(
                {"number": "1", "bank_name": "ملت", "amount": "4000000", "due_date": due}
            ),
        )
        response = self.client.post("/sales/new/", payload)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "برابر نیست")
        self.assertFalse(Sale.objects.exists())

    def test_service_rejects_mismatched_cheque_sum(self):
        due = timezone.localdate() + timedelta(days=30)
        data = {
            "customer": self.customer,
            "seller": self.self_seller,
            "product_name": "کالای تست",
            "model": "",
            "total_amount": Decimal("10000000"),
            "down_payment": Decimal("2000000"),
            "cash_amount": Decimal("3000000"),
            "payment_type": Sale.PaymentType.INSTALLMENT,
            "sale_datetime": timezone.now(),
            "cheques": [
                {"number": "1", "bank_name": "", "amount": Decimal("4000000"), "due_date": due}
            ],
        }
        with self.assertRaises(LedgerError):
            create_sale(data)


class Phase2EditChequeTests(LedgerTestCase):
    def make_sale_with_cheque(self) -> Sale:
        due = timezone.localdate() + timedelta(days=30)
        return create_sale(
            {
                "customer": self.customer,
                "seller": self.self_seller,
                "product_name": "کالای چک‌دار",
                "model": "C1",
                "total_amount": Decimal("12000000"),
                "down_payment": Decimal("2000000"),
                "cash_amount": Decimal("3000000"),
                "payment_type": Sale.PaymentType.INSTALLMENT,
                "sale_datetime": timezone.now(),
                "cheques": [
                    {
                        "number": "111",
                        "bank_name": "ملت",
                        "amount": Decimal("7000000"),
                        "due_date": due,
                    }
                ],
            }
        )

    def data_for(self, sale: Sale, *, number: str = "111", amount: str = "7000000") -> dict:
        return {
            "customer": sale.customer,
            "seller": sale.seller,
            "product_name": sale.product_name,
            "model": sale.model,
            "total_amount": sale.total_amount,
            "down_payment": sale.down_payment,
            "cash_amount": Decimal("3000000"),
            "payment_type": Sale.PaymentType.INSTALLMENT,
            "sale_datetime": sale.sale_datetime,
            "cheques": [
                {
                    "number": number,
                    "bank_name": "ملت",
                    "amount": Decimal(amount),
                    "due_date": sale.cheques.get().due_date,
                }
            ],
        }

    def test_editing_with_payments_updates_open_cheque_number(self):
        """ویرایش فروش دارای پرداخت، شماره چک واریزنشده را بی‌صدا نادیده نمی‌گیرد."""
        sale = self.make_sale_with_cheque()
        update_sale(sale, self.data_for(sale, number="222"))
        self.assertEqual(sale.cheques.get().number, "222")
        self.assertEqual(sale.installments.get().amount, Decimal("7000000.00"))
        self.assertEqual(
            sale.payments.filter(is_void=False).count(), 2, "پرداخت‌ها باید دست‌نخورده بمانند."
        )

    def test_editing_with_payments_rejects_cheque_amount_change(self):
        """تغییر مبلغ/سررسید چک در فروش دارای پرداخت باید رد شود، نه نیمه‌کاره."""
        sale = self.make_sale_with_cheque()
        with self.assertRaises(LedgerError):
            update_sale(sale, self.data_for(sale, amount="6000000"))
        self.assertEqual(sale.cheques.get().number, "111")
        self.assertEqual(sale.installments.get().amount, Decimal("7000000.00"))
        self.assertEqual(sale.payments.filter(is_void=False).count(), 2)


class Phase2TrashAndPeriodPageTests(LedgerTestCase):
    def make_trash_entry(self, label: str, days_old: int = 0) -> TrashEntry:
        entry = TrashEntry.objects.create(
            entity=TrashEntry.Entity.PRODUCT,
            object_id=1000 + TrashEntry.objects.count(),
            label=label,
            payload={},
        )
        if days_old:
            TrashEntry.objects.filter(pk=entry.pk).update(
                deleted_at=timezone.now() - timedelta(days=days_old)
            )
        return entry

    def test_trash_page_does_not_purge_and_button_counts_expired(self):
        expired = self.make_trash_entry("کالای منقضی", TrashEntry.RETENTION_DAYS + 1)
        fresh = self.make_trash_entry("کالای تازه")
        page = self.client.get("/trash/")
        self.assertEqual(page.status_code, 200)
        # صفحه GET نباید پاک‌سازی خودکار انجام دهد.
        self.assertEqual(TrashEntry.objects.count(), 2)
        self.assertEqual(page.context["expired_count"], 1)
        purge = self.client.post("/trash/purge/")
        self.assertEqual(purge.status_code, 302)
        self.assertEqual(TrashEntry.objects.count(), 1)
        self.assertTrue(TrashEntry.objects.filter(pk=fresh.pk).exists())
        self.assertFalse(TrashEntry.objects.filter(pk=expired.pk).exists())
        self.assertContains(self.client.get("/trash/"), "پاک شد")

    def test_trash_purge_reports_zero_when_nothing_expired(self):
        self.make_trash_entry("کالای تازه")
        self.client.post("/trash/purge/")
        self.assertEqual(TrashEntry.objects.count(), 1)
        self.assertContains(self.client.get("/trash/"), "پاک شد")

    def test_locked_period_blocks_sale_page(self):
        jdate = to_jalali_date(timezone.localdate())
        PeriodLock.objects.create(year=jdate.year, month=jdate.month, active=True)
        response = self.client.post("/sales/new/", build_sale_payload(self))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "قفل است")
        self.assertFalse(Sale.objects.exists())

    def test_unlock_page_unlocks_period(self):
        lock = PeriodLock.objects.create(year=1404, month=2, active=True)
        page = self.client.get(f"/periods/{lock.pk}/unlock/")
        self.assertEqual(page.status_code, 200)
        response = self.client.post(
            f"/periods/{lock.pk}/unlock/", {"reason": "اصلاح اشتباه ثبت"}
        )
        self.assertEqual(response.status_code, 302)
        lock.refresh_from_db()
        self.assertFalse(lock.active)
        self.assertEqual(lock.unlock_reason, "اصلاح اشتباه ثبت")

    def test_period_lock_from_page_locks_month(self):
        response = self.client.post("/periods/lock/", {"year": "1404", "month": "2"})
        self.assertEqual(response.status_code, 302)
        self.assertTrue(PeriodLock.objects.get(year=1404, month=2).active)

    def test_day_close_page_renders_and_saves(self):
        page = self.client.get("/day-close/")
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "بستن روز")
        response = self.client.post(
            "/day-close/",
            {"close_date": format_jalali(timezone.localdate()), "note": "تست فاز دو"},
        )
        self.assertEqual(response.status_code, 302)
