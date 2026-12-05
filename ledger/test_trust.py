from __future__ import annotations

from decimal import Decimal

from django.test import TestCase
from django.utils import timezone

from .models import AuditLog, Customer, MoneyAccount, MoneyMovement
from .services import (
    LedgerError,
    delete_trust_movement,
    record_trust_movement,
    trust_movement_summary,
)


class TrustAccountTests(TestCase):
    def setUp(self):
        self.customer = Customer.objects.create(name="خانم احمدی")
        self.account = MoneyAccount.load()

    def _record(self, **kwargs):
        data = {
            "direction": MoneyMovement.Direction.IN,
            "amount": Decimal("10000000"),
            "method": MoneyMovement.Method.POS,
            "movement_date": timezone.localdate(),
        }
        data.update(kwargs)
        return record_trust_movement(self.account, **data)

    def test_default_account_is_created_once(self):
        self.assertEqual(self.account.name, "حساب امانی مشترک")
        self.assertEqual(MoneyAccount.load().pk, self.account.pk)
        self.assertEqual(MoneyAccount.objects.count(), 1)

    def test_balances_show_who_gave_what_and_what_went_out(self):
        self._record(person=self.customer, amount=Decimal("10000000"))
        self._record(
            direction=MoneyMovement.Direction.OUT,
            person=self.customer,
            amount=Decimal("8000000"),
        )
        self._record(person_name="همکار", amount=Decimal("5000000"))

        summary = trust_movement_summary(self.account)

        self.assertEqual(summary["in_total"], Decimal("15000000.00"))
        self.assertEqual(summary["out_total"], Decimal("8000000.00"))
        self.assertEqual(summary["balance"], Decimal("7000000.00"))
        rows = {row["label"]: row for row in summary["balances"]}
        self.assertEqual(rows["خانم احمدی"]["balance"], Decimal("2000000.00"))
        self.assertEqual(rows["همکار"]["balance"], Decimal("5000000.00"))
        self.assertEqual(
            AuditLog.objects.filter(entity="money_movement", action="create").count(),
            3,
        )

    def test_outgoing_more_than_incoming_is_marked_as_debt(self):
        self._record(person=self.customer, amount=Decimal("2000000"))
        self._record(
            direction=MoneyMovement.Direction.OUT,
            person=self.customer,
            amount=Decimal("3000000"),
        )
        summary = trust_movement_summary(self.account)
        self.assertEqual(len(summary["negative"]), 1)
        self.assertEqual(summary["negative"][0]["label"], "خانم احمدی")
        self.assertEqual(
            summary["negative"][0]["balance"], Decimal("-1000000.00")
        )

    def test_debt_and_payments_do_not_touch_cash_balance(self):
        self._record(
            direction=MoneyMovement.Direction.DEBT,
            person_name="همکار",
            amount=Decimal("16000000"),
        )
        self._record(
            direction=MoneyMovement.Direction.PAID,
            person_name="همکار",
            amount=Decimal("6000000"),
        )
        summary = trust_movement_summary(self.account)
        self.assertEqual(summary["balance"], Decimal("0.00"))
        self.assertEqual(summary["in_total"], Decimal("0.00"))
        self.assertEqual(summary["debt_total"], Decimal("16000000.00"))
        self.assertEqual(summary["paid_total"], Decimal("6000000.00"))
        self.assertEqual(summary["owed"], Decimal("10000000.00"))
        self.assertEqual(len(summary["debtors"]), 1)
        self.assertEqual(summary["debtors"][0]["label"], "همکار")

    def test_page_shows_debt_tracking(self):
        self._record(
            direction=MoneyMovement.Direction.DEBT,
            person_name="همکار",
            amount=Decimal("16000000"),
        )
        response = self.client.get("/trust/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "طلب من از افراد")
        self.assertContains(response, "طلب من از او")
        self.assertContains(response, "16,000,000")

    def test_person_and_positive_amount_are_required(self):
        with self.assertRaises(LedgerError) as caught:
            self._record(amount=Decimal("1000000"))
        self.assertIn("مشتری", str(caught.exception))
        with self.assertRaises(LedgerError) as caught:
            self._record(person=self.customer, amount=Decimal("0"))
        self.assertIn("بیشتر از صفر", str(caught.exception))

    def test_page_shows_account_and_form(self):
        self._record(person=self.customer, amount=Decimal("10000000"))
        response = self.client.get("/trust/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "حساب امانی مشترک")
        self.assertContains(response, "ثبت واریز یا انتقال")
        self.assertContains(response, "کی به کیه")
        self.assertContains(response, "مانده حساب پس از حرکت")

    def test_page_adds_movement_with_jalali_date(self):
        response = self.client.post(
            "/trust/",
            {
                "direction": MoneyMovement.Direction.IN,
                "person": self.customer.pk,
                "person_name": "",
                "amount": "۴٬۵۰۰٬۰۰۰",
                "method": MoneyMovement.Method.CASH,
                "movement_date": "۱۴۰۵/۰۹/۱۱",
                "reference": "رسید ۱۲",
                "note": "",
            },
            follow=True,
        )
        self.assertContains(response, "ثبت شد")
        movement = MoneyMovement.objects.get()
        self.assertEqual(movement.amount, Decimal("4500000.00"))
        self.assertEqual(movement.person, self.customer)
        self.assertEqual(movement.reference, "رسید ۱۲")

    def test_page_rejects_missing_person(self):
        response = self.client.post(
            "/trust/",
            {
                "direction": MoneyMovement.Direction.IN,
                "person": "",
                "person_name": "",
                "amount": "1000",
                "method": MoneyMovement.Method.CASH,
                "movement_date": "۱۴۰۵/۰۹/۱۱",
                "reference": "",
                "note": "",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "نامش را بنویسید")
        self.assertFalse(MoneyMovement.objects.exists())

    def test_delete_needs_confirmation_and_is_audited(self):
        movement = self._record(person=self.customer)
        response = self.client.post(f"/trust/{movement.pk}/delete/", follow=True)
        self.assertContains(response, "تأیید")
        self.assertTrue(MoneyMovement.objects.filter(pk=movement.pk).exists())

        response = self.client.post(
            f"/trust/{movement.pk}/delete/", {"confirm": "1"}, follow=True
        )
        self.assertContains(response, "حذف شد")
        self.assertFalse(MoneyMovement.objects.filter(pk=movement.pk).exists())
        self.assertTrue(
            AuditLog.objects.filter(entity="money_movement", action="delete").exists()
        )

    def test_direct_delete_helper_audits_before_removing(self):
        movement = self._record(person=self.customer, amount=Decimal("3000000"))
        delete_trust_movement(movement)
        self.assertFalse(MoneyMovement.objects.exists())
        log = AuditLog.objects.get(entity="money_movement", action="delete")
        self.assertEqual(log.before["amount"], "3000000.00")
