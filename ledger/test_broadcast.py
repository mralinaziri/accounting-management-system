from __future__ import annotations

from unittest.mock import patch

from django.test import TestCase

from . import messengers, rubika
from .forms import SettingsForm
from .models import AppSettings, AuditLog, Customer


class BroadcastTests(TestCase):
    def setUp(self):
        shop = AppSettings.load()
        shop.rubika_token = "TOKEN-1"
        shop.save()
        self.shop = shop
        self.with_chat = Customer.objects.create(
            name="خانم احمدی", phone="09120000000", rubika_chat_id="CHAT-1"
        )
        self.without_chat = Customer.objects.create(
            name="آقای رضایی", phone="09120000001"
        )
        self.deleted = Customer.objects.create(
            name="مشتری حذف‌شده", rubika_chat_id="CHAT-X", is_deleted=True
        )

    def test_form_lists_only_customers_with_chat_id(self):
        response = self.client.get("/broadcast/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "خانم احمدی")
        self.assertNotContains(response, "آقای رضایی")
        self.assertNotContains(response, "مشتری حذف‌شده")
        self.assertContains(response, 'name="text"')

    def test_sends_to_selected_customers_and_logs_it(self):
        with patch.object(
            rubika, "send_text", return_value={"message_id": "MSG-1"}
        ) as sent:
            response = self.client.post(
                "/broadcast/",
                {"text": "تخفیف ویژهٔ پایان فصل", "customers": [self.with_chat.pk]},
                follow=True,
            )
        self.assertContains(response, "مشتری ارسال شد")
        sent.assert_called_once_with("TOKEN-1", "CHAT-1", "تخفیف ویژهٔ پایان فصل")
        log = AuditLog.objects.filter(entity="broadcast").latest("id")
        self.assertEqual(log.action, "send")
        self.assertEqual(log.after["sent"], 1)
        self.assertEqual(log.after["failed"], 0)

    def test_sends_to_every_selected_customer(self):
        second = Customer.objects.create(name="آقای کریمی", rubika_chat_id="CHAT-2")
        with patch.object(
            rubika, "send_text", return_value={"message_id": "MSG"}
        ) as sent, patch("ledger.views.time.sleep"):
            response = self.client.post(
                "/broadcast/",
                {
                    "text": "خبر تازه",
                    "customers": [self.with_chat.pk, second.pk],
                },
                follow=True,
            )
        self.assertContains(response, "مشتری ارسال شد")
        self.assertEqual(sent.call_count, 2)

    def test_without_token_refuses_and_points_to_settings(self):
        self.shop.rubika_token = ""
        self.shop.save()
        with patch.object(rubika, "send_text") as sent:
            response = self.client.post(
                "/broadcast/",
                {"text": "سلام", "customers": [self.with_chat.pk]},
                follow=True,
            )
        sent.assert_not_called()
        self.assertContains(response, "هیچ توکن پیام‌رسانی تنظیم نشده")

    def test_customer_without_chat_id_cannot_be_a_recipient(self):
        with patch.object(rubika, "send_text") as sent:
            response = self.client.post(
                "/broadcast/", {"text": "سلام", "customers": [self.without_chat.pk]}
            )
        self.assertEqual(response.status_code, 200)
        sent.assert_not_called()
        self.assertFalse(AuditLog.objects.filter(entity="broadcast").exists())

    def test_partial_failure_is_reported_per_customer(self):
        second = Customer.objects.create(name="آقای کریمی", rubika_chat_id="CHAT-2")

        def fake_send(token, chat_id, text):
            if chat_id == "CHAT-1":
                raise rubika.RubikaError("روبیکا درخواست «sendMessage» را رد کرد: BLOCKED")
            return {"message_id": "MSG-2"}

        with patch.object(rubika, "send_text", side_effect=fake_send), patch(
            "ledger.views.time.sleep"
        ):
            response = self.client.post(
                "/broadcast/",
                {"text": "خبر", "customers": [self.with_chat.pk, second.pk]},
                follow=True,
            )
        self.assertContains(response, "مورد ناموفق بود")
        self.assertContains(response, "BLOCKED")
        log = AuditLog.objects.filter(entity="broadcast").latest("id")
        self.assertEqual(log.after["failed"], 1)

    def test_falls_back_to_telegram_when_rubika_is_unreachable(self):
        self.shop.telegram_token = "TG-TOKEN"
        self.shop.save()
        self.with_chat.telegram_chat_id = "TG-1"
        self.with_chat.save()
        second = Customer.objects.create(
            name="آقای کریمی", rubika_chat_id="CHAT-2", telegram_chat_id="TG-2"
        )
        with patch.object(
            rubika,
            "send_text",
            side_effect=rubika.RubikaUnreachableError("روبیکا در دسترس نیست"),
        ) as rubika_sent, patch.object(
            messengers, "send_telegram_text", return_value={"message_id": "1"}
        ) as telegram_sent, patch("ledger.views.time.sleep"):
            response = self.client.post(
                "/broadcast/",
                {
                    "text": "خبر",
                    "customers": [self.with_chat.pk, second.pk],
                },
                follow=True,
            )
        self.assertEqual(rubika_sent.call_count, 1)
        self.assertEqual(telegram_sent.call_count, 2)
        self.assertContains(response, "تلگرام")
        self.assertContains(response, "2 مشتری ارسال شد")

    def test_falls_back_to_bale_when_rubika_and_telegram_are_unreachable(self):
        self.shop.telegram_token = "TG-TOKEN"
        self.shop.bale_token = "BALE-TOKEN"
        self.shop.save()
        self.with_chat.telegram_chat_id = "TG-1"
        self.with_chat.bale_chat_id = "BL-1"
        self.with_chat.save()
        with patch.object(
            rubika, "send_text", side_effect=rubika.RubikaUnreachableError("down")
        ) as rubika_sent, patch.object(
            messengers,
            "send_telegram_text",
            side_effect=messengers.MessengerUnreachableError("telegram down"),
        ) as telegram_sent, patch.object(
            messengers, "send_bale_text", return_value={"message_id": "2"}
        ) as bale_sent:
            response = self.client.post(
                "/broadcast/",
                {"text": "خبر", "customers": [self.with_chat.pk]},
                follow=True,
            )
        self.assertEqual(rubika_sent.call_count, 1)
        self.assertEqual(telegram_sent.call_count, 1)
        self.assertEqual(bale_sent.call_count, 1)
        self.assertContains(response, "بله")
        self.assertContains(response, "1 مشتری ارسال شد")

    def test_customer_with_only_telegram_id_is_listed(self):
        self.without_chat.telegram_chat_id = "TG-9"
        self.without_chat.save()
        response = self.client.get("/broadcast/")
        self.assertContains(response, "آقای رضایی")

    def test_settings_form_keeps_channel_tokens_when_left_blank(self):
        obj = AppSettings.load()
        obj.telegram_token = "TG-OLD"
        obj.bale_token = "BL-OLD"
        obj.save()
        form = SettingsForm(
            data={
                "store_name": obj.store_name,
                "store_phone": obj.store_phone,
                "store_address": obj.store_address,
                "currency": obj.currency,
                "commission_normal": "1",
                "commission_self": "3",
                "commission_mode": AppSettings.CommissionMode.REPLACE,
                "commission_base": AppSettings.CommissionBase.TOTAL,
                "followup_days": "2",
                "rubika_token": "",
                "telegram_token": "",
                "bale_token": "",
            },
            instance=AppSettings.load(),
        )
        self.assertTrue(form.is_valid(), form.errors)
        saved = form.save()
        self.assertEqual(saved.telegram_token, "TG-OLD")
        self.assertEqual(saved.bale_token, "BL-OLD")
        self.assertEqual(saved.masked_telegram_token, "••••••••-OLD")

    def _recipients(self, count: int) -> list[Customer]:
        return [
            Customer.objects.create(
                name=f"مشتری {index}", rubika_chat_id=f"CHAT-{index}"
            )
            for index in range(count)
        ]

    def test_unreachable_rubika_stops_after_first_attempt(self):
        recipients = self._recipients(4)
        with patch.object(
            rubika,
            "send_text",
            side_effect=rubika.RubikaUnreachableError(
                "ارتباط با روبیکا برقرار نشد — offline"
            ),
        ) as sent:
            response = self.client.post(
                "/broadcast/",
                {
                    "text": "خبر",
                    "customers": [customer.pk for customer in recipients],
                },
                follow=True,
            )
        self.assertEqual(sent.call_count, 1)
        self.assertContains(
            response, "ارتباط با هیچ‌کدام از پیام‌رسان‌ها برقرار نشد"
        )
        self.assertContains(response, "3 مشتری ارسال نشد")
        log = AuditLog.objects.filter(entity="broadcast").latest("id")
        self.assertEqual(log.after["sent"], 0)
        self.assertEqual(log.after["skipped"], 3)

    def test_three_consecutive_failures_stop_the_loop(self):
        recipients = self._recipients(5)

        def fake_send(token, chat_id, text):
            raise rubika.RubikaError("روبیکا درخواست «sendMessage» را رد کرد: BLOCKED")

        with patch.object(rubika, "send_text", side_effect=fake_send) as sent, patch(
            "ledger.views.time.sleep"
        ):
            response = self.client.post(
                "/broadcast/",
                {
                    "text": "خبر",
                    "customers": [customer.pk for customer in recipients],
                },
                follow=True,
            )
        self.assertEqual(sent.call_count, 3)
        self.assertContains(response, "3 ارسال پشت‌سرهم ناموفق بود")
        self.assertContains(response, "2 مشتری ارسال نشد")
        log = AuditLog.objects.filter(entity="broadcast").latest("id")
        self.assertEqual(log.after["failed"], 3)
        self.assertEqual(log.after["skipped"], 2)

    def test_success_resets_the_consecutive_failure_counter(self):
        recipients = self._recipients(5)
        outcomes = ["fail", "ok", "fail", "fail", "ok"]

        def fake_send(token, chat_id, text):
            if outcomes.pop(0) == "fail":
                raise rubika.RubikaError("خطای موقت")
            return {"message_id": "MSG"}

        with patch.object(rubika, "send_text", side_effect=fake_send) as sent, patch(
            "ledger.views.time.sleep"
        ):
            self.client.post(
                "/broadcast/",
                {
                    "text": "خبر",
                    "customers": [customer.pk for customer in recipients],
                },
            )
        self.assertEqual(sent.call_count, 5)

    def test_customer_form_saves_chat_id_and_customer_becomes_recipient(self):
        response = self.client.post(
            "/customers/new/",
            {
                "name": "مشتری تازه",
                "phone": "09120000009",
                "rubika_chat_id": " CHAT-NEW ",
                "confirm_warnings": "1",
            },
        )
        self.assertEqual(response.status_code, 302)
        customer = Customer.objects.get(name="مشتری تازه")
        self.assertEqual(customer.rubika_chat_id, "CHAT-NEW")
        page = self.client.get("/broadcast/")
        self.assertContains(page, "مشتری تازه")

    def test_customer_edit_updates_chat_id(self):
        response = self.client.post(
            f"/customers/{self.without_chat.pk}/edit/",
            {
                "name": self.without_chat.name,
                "phone": self.without_chat.phone,
                "rubika_chat_id": "CHAT-EDIT",
            },
        )
        self.assertEqual(response.status_code, 302)
        self.without_chat.refresh_from_db()
        self.assertEqual(self.without_chat.rubika_chat_id, "CHAT-EDIT")

    def test_customer_form_shows_chat_id_field(self):
        response = self.client.get("/customers/new/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'name="rubika_chat_id"')
        self.assertContains(response, "شناسه چت روبیکا")

    def test_missing_text_is_rejected(self):
        with patch.object(rubika, "send_text") as sent:
            response = self.client.post(
                "/broadcast/", {"text": "   ", "customers": [self.with_chat.pk]}
            )
        self.assertEqual(response.status_code, 200)
        sent.assert_not_called()

    def test_broadcast_page_shows_connection_test_button(self):
        response = self.client.get("/broadcast/")
        self.assertContains(response, "تست اتصال")
        self.assertContains(response, "/broadcast/test/")

    def test_connection_test_lists_each_channel_without_token_as_missing(self):
        self.shop.rubika_token = ""
        self.shop.save()
        with patch.object(rubika, "check_connection") as rubika_check, patch.object(
            messengers, "check_telegram"
        ) as telegram_check, patch.object(
            messengers, "check_bale"
        ) as bale_check:
            response = self.client.post("/broadcast/test/")
        self.assertEqual(response.status_code, 200)
        rubika_check.assert_not_called()
        telegram_check.assert_not_called()
        bale_check.assert_not_called()
        self.assertContains(response, "توکن تنظیم نشده است", count=3)

    def test_connection_test_reports_reachable_bot_and_unreachable_channel(self):
        self.shop.telegram_token = "TG-TOKEN"
        self.shop.save()
        with patch.object(
            messengers, "check_telegram", return_value={"bot": "hesabdar_bot"}
        ) as telegram_check, patch.object(
            rubika,
            "check_connection",
            side_effect=rubika.RubikaUnreachableError("ارتباط با روبیکا برقرار نشد"),
        ):
            response = self.client.post("/broadcast/test/")
        telegram_check.assert_called_once_with("TG-TOKEN")
        self.assertContains(response, "در دسترس است")
        self.assertContains(response, "hesabdar_bot")
        self.assertContains(response, "در دسترس نیست")
        self.assertNotContains(response, "TOKEN-1")

    def test_customer_without_chat_id_in_active_channels_is_not_a_failure(self):
        # این مشتری‌ها فقط شناسهٔ تلگرام دارند ولی توکن تلگرام ذخیره نشده؛
        # پس در کانال‌های فعال (تنها روبیکا) شناسهٔ چت ندارند.
        without_chat = [
            Customer.objects.create(
                name=f"بی‌شناسه {index}", telegram_chat_id=f"TG-{index}"
            )
            for index in range(3)
        ]
        recipients = without_chat + [self.with_chat]
        with patch.object(
            rubika, "send_text", return_value={"message_id": "MSG"}
        ) as sent, patch("ledger.views.time.sleep"):
            response = self.client.post(
                "/broadcast/",
                {
                    "text": "خبر",
                    "customers": [customer.pk for customer in recipients],
                },
                follow=True,
            )
        sent.assert_called_once_with("TOKEN-1", "CHAT-1", "خبر")
        self.assertContains(response, "3 مشتری شناسهٔ چت نداشت")
        self.assertContains(response, "1 مشتری ارسال شد")
        self.assertContains(response, "شناسهٔ چت ندارد", count=3)
        self.assertNotContains(response, "متوقف شد")
        log = AuditLog.objects.filter(entity="broadcast").latest("id")
        self.assertEqual(log.after["sent"], 1)
        self.assertEqual(log.after["failed"], 0)
        self.assertEqual(log.after["no_chat"], 3)
        self.assertEqual(log.after["skipped"], 0)

    def test_chat_id_only_on_unreachable_channel_is_not_a_failure(self):
        self.shop.telegram_token = "TG-TOKEN"
        self.shop.save()
        self.with_chat.telegram_chat_id = "TG-1"
        self.with_chat.save()
        # این مشتری فقط chat_id روبیکا دارد و پس از «خانم احمدی» پردازش می‌شود
        # تا کانال روبیکا پیش از رسیدن به او از کار افتاده باشد.
        only_rubika = Customer.objects.create(
            name="مشتری فقط‌روبیکا", rubika_chat_id="CHAT-R"
        )
        with patch.object(
            rubika,
            "send_text",
            side_effect=rubika.RubikaUnreachableError("روبیکا در دسترس نیست"),
        ) as rubika_sent, patch.object(
            messengers, "send_telegram_text", return_value={"message_id": "1"}
        ) as telegram_sent, patch("ledger.views.time.sleep"):
            response = self.client.post(
                "/broadcast/",
                {"text": "خبر", "customers": [only_rubika.pk, self.with_chat.pk]},
                follow=True,
            )
        rubika_sent.assert_called_once_with("TOKEN-1", "CHAT-1", "خبر")
        telegram_sent.assert_called_once_with("TG-TOKEN", "TG-1", "خبر")
        self.assertContains(response, "1 مشتری ارسال شد")
        self.assertContains(response, "1 مشتری شناسهٔ چت نداشت")
        self.assertNotContains(response, "متوقف شد")
        log = AuditLog.objects.filter(entity="broadcast").latest("id")
        self.assertEqual(log.after["sent"], 1)
        self.assertEqual(log.after["failed"], 0)
        self.assertEqual(log.after["no_chat"], 1)

    def test_connection_test_reports_rejected_token_error(self):
        self.shop.bale_token = "BL-TOKEN"
        self.shop.save()
        with patch.object(
            rubika, "check_connection", return_value={}
        ), patch.object(
            messengers,
            "check_bale",
            side_effect=messengers.MessengerError(
                "بله درخواست را نپذیرفت (کد 401) Unauthorized"
            ),
        ):
            response = self.client.post("/broadcast/test/")
        self.assertContains(response, "Unauthorized")
        self.assertContains(response, "خطا")
