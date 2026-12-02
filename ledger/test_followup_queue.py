from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone

from .followup import followup_queue
from .jalali import format_jalali
from .models import InstallmentFollowUp, Sale
from .services import create_sale
from .tests import LedgerTestCase


class FollowUpQueueTests(LedgerTestCase):
    def make_installment(self, due_offset: int, total: str = "10000000", customer=None):
        today = timezone.localdate()
        sale = create_sale(
            {
                "customer": customer or self.customer,
                "seller": self.self_seller,
                "product_name": "کالای اقساطی",
                "total_amount": Decimal(total),
                "sale_datetime": timezone.now(),
                "payment_type": Sale.PaymentType.INSTALLMENT,
                "status": Sale.Status.ACTIVE,
                "down_payment": Decimal("0"),
                "installment_count": 1,
                "first_due_date": today + timedelta(days=due_offset),
            }
        )
        return sale.installments.get()

    def test_queue_prioritizes_broken_promise_over_overdue_and_upcoming(self):
        upcoming = self.make_installment(1)
        overdue = self.make_installment(-5)
        promised = self.make_installment(-3)
        InstallmentFollowUp.objects.create(
            installment=promised,
            result=InstallmentFollowUp.Result.PROMISED,
            promise_date=timezone.localdate(),
            note="امروز پرداخت می‌کنم",
        )
        data = followup_queue()
        ids = [row["installment"].pk for row in data["calls"]]
        self.assertEqual(ids[0], promised.pk)
        self.assertEqual(ids[1], overdue.pk)
        self.assertEqual(ids[2], upcoming.pk)
        self.assertEqual(data["counts"]["promise"], 1)
        self.assertEqual(data["counts"]["overdue"], 1)
        self.assertEqual(data["counts"]["upcoming"], 1)

    def test_future_promise_moves_out_of_today_list_and_returns_on_promise_day(self):
        installment = self.make_installment(-10)
        followup = InstallmentFollowUp.objects.create(
            installment=installment,
            result=InstallmentFollowUp.Result.PROMISED,
            promise_date=timezone.localdate() + timedelta(days=4),
        )
        data = followup_queue()
        self.assertNotIn(installment.pk, [row["installment"].pk for row in data["calls"]])
        self.assertIn(installment.pk, [row["installment"].pk for row in data["waiting"]])
        self.assertEqual(data["counts"]["waiting"], 1)

        future = followup_queue(today=timezone.localdate() + timedelta(days=4))
        self.assertEqual(future["calls"][0]["installment"].pk, installment.pk)
        self.assertEqual(future["calls"][0]["priority"], 0)

    def test_message_contains_customer_amount_and_whatsapp_normalized_phone(self):
        installment = self.make_installment(-2)
        row = followup_queue()["calls"][0]
        self.assertIn(self.customer.name, row["message"])
        self.assertIn("۱۰,۰۰۰,۰۰۰", row["message"])
        self.assertEqual(row["wa_phone"], "989120000000")

    def test_followup_post_records_result_and_requires_promise_date(self):
        installment = self.make_installment(-2)
        missing = self.client.post(
            f"/followups/{installment.pk}/",
            {"result": "promised", "promise_date": "", "note": "بدون تاریخ"},
        )
        self.assertEqual(missing.status_code, 302)
        self.assertEqual(InstallmentFollowUp.objects.count(), 0)

        promise = (timezone.localdate() + timedelta(days=3))
        response = self.client.post(
            f"/followups/{installment.pk}/",
            {
                "result": "promised",
                "promise_date": format_jalali(promise),
                "note": "پنجشنبه پرداخت می‌کند",
            },
        )
        self.assertEqual(response.status_code, 302)
        followup = InstallmentFollowUp.objects.get()
        self.assertEqual(followup.installment, installment)
        self.assertEqual(followup.promise_date, promise)
        self.assertIn("پنجشنبه", followup.note)

    def test_queue_page_and_dashboard_render(self):
        self.make_installment(-2)
        self.assertEqual(self.client.get("/followups/").status_code, 200)
        self.assertEqual(self.client.get("/followups/?tab=waiting").status_code, 200)
        self.assertEqual(self.client.get("/").status_code, 200)
