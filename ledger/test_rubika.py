from __future__ import annotations

import json
import sqlite3
import tempfile
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch
from urllib.error import URLError

from django.conf import settings as django_settings
from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone

from . import rubika
from .backup import create_backup
from .forms import SettingsForm
from .models import AppSettings, Customer, PosDevice, Sale, Seller
from .services import create_sale


class _FakeResponse:
    def __init__(self, payload: bytes):
        self._payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self) -> bytes:
        return self._payload


class RubikaPdfTests(SimpleTestCase):
    def test_missing_browser_is_reported_in_persian(self):
        with patch.object(rubika, "_find_browser", return_value=None):
            with self.assertRaises(rubika.RubikaError) as caught:
                rubika.html_to_pdf("<html></html>")
        self.assertIn("Edge", str(caught.exception))


class _RubikaSaleCase(TestCase):
    def setUp(self):
        shop = AppSettings.load()
        shop.commission_normal = Decimal("1.00")
        shop.commission_self = Decimal("3.00")
        shop.commission_mode = AppSettings.CommissionMode.REPLACE
        shop.commission_base = AppSettings.CommissionBase.TOTAL
        shop.commission_mode_confirmed = True
        shop.save()
        self.shop = shop
        self.customer = Customer.objects.create(name="خانم احمدی", phone="09120000000")
        self.seller = Seller.objects.create(name="خودم", is_self=True)
        pos = PosDevice.objects.create(name="پوز ملت")
        self.sale = create_sale(
            {
                "customer": self.customer,
                "seller": self.seller,
                "product_name": "یخچال آزمایشی",
                "model": "مدل تست",
                "total_amount": Decimal("28000000"),
                "store_profit_percent": Decimal("12"),
                "sale_datetime": timezone.now(),
                "payment_type": Sale.PaymentType.CASH,
                "status": Sale.Status.ACTIVE,
                "down_payment": Decimal("0"),
                "installment_count": 0,
                "pos": pos,
            }
        )


class RubikaSendTests(_RubikaSaleCase):
    def test_pdf_html_uses_inline_css_and_never_leaks_token(self):
        self.shop.rubika_token = "SECRET-RUBIKA-TOKEN"
        self.shop.save()
        html = rubika.invoice_html(self.sale, self.shop)
        self.assertIn("فاکتور فروش", html)
        self.assertIn(f"<b>شماره</b>{self.sale.pk}", html)
        self.assertIn("نسخه فروشنده — خالی برای تکمیل دستی", html)
        self.assertIn("<style>", html)
        self.assertNotIn("<link", html)
        self.assertNotIn("SECRET-RUBIKA-TOKEN", html)

    def test_send_invoice_requests_upload_and_sends_file(self):
        calls = []
        replies = [
            {"status": "OK", "data": {"upload_url": "https://upload.example/file"}},
            {"status": "OK", "data": {"file_id": "FILE-1"}},
            {"status": "OK", "data": {"message_id": "MSG-1"}},
        ]

        def fake_urlopen(request, timeout=None):
            calls.append(request)
            return _FakeResponse(json.dumps(replies[len(calls) - 1]).encode("utf-8"))

        with patch.object(
            rubika, "html_to_pdf", return_value=b"%PDF-1.4 test"
        ) as made, patch.object(
            rubika.urllib.request, "urlopen", side_effect=fake_urlopen
        ):
            result = rubika.send_invoice(
                self.sale, self.shop, "TOKEN-123", "CHAT-1"
            )

        made.assert_called_once()
        self.assertEqual(result["file_id"], "FILE-1")
        self.assertEqual(len(calls), 3)
        self.assertEqual(
            calls[0].full_url,
            "https://botapi.rubika.ir/v3/TOKEN-123/requestSendFile",
        )
        self.assertEqual(json.loads(calls[0].data.decode())["type"], "File")
        self.assertEqual(calls[1].full_url, "https://upload.example/file")
        self.assertIn(b"%PDF-1.4 test", calls[1].data)
        self.assertIn("multipart/form-data", calls[1].headers["Content-type"])
        sent = json.loads(calls[2].data.decode())
        self.assertEqual(sent["chat_id"], "CHAT-1")
        self.assertEqual(sent["file_id"], "FILE-1")
        self.assertIn(f"فاکتور فروش #{self.sale.pk}", sent["text"])

    def test_rejected_request_raises_persian_error_with_status(self):
        def fake_urlopen(request, timeout=None):
            return _FakeResponse(
                json.dumps({"status": "INVALID_TOKEN"}).encode("utf-8")
            )

        with patch.object(
            rubika, "html_to_pdf", return_value=b"%PDF-1.4 test"
        ), patch.object(rubika.urllib.request, "urlopen", side_effect=fake_urlopen):
            with self.assertRaises(rubika.RubikaError) as caught:
                rubika.send_invoice(self.sale, self.shop, "TOKEN-123", "CHAT-1")
        self.assertIn("INVALID_TOKEN", str(caught.exception))

    def test_network_failure_is_reported(self):
        with patch.object(
            rubika, "html_to_pdf", return_value=b"%PDF-1.4 test"
        ), patch.object(
            rubika.urllib.request, "urlopen", side_effect=URLError("offline")
        ):
            with self.assertRaises(rubika.RubikaError) as caught:
                rubika.send_invoice(self.sale, self.shop, "TOKEN-123", "CHAT-1")
        self.assertIn("برقرار نشد", str(caught.exception))

    def test_token_and_chat_id_are_required(self):
        with self.assertRaises(rubika.RubikaError) as caught:
            rubika.send_invoice(self.sale, self.shop, " ", "CHAT-1")
        self.assertIn("توکن", str(caught.exception))
        with self.assertRaises(rubika.RubikaError) as caught:
            rubika.send_invoice(self.sale, self.shop, "TOKEN-123", " ")
        self.assertIn("شناسه چت", str(caught.exception))

    def test_check_connection_uses_get_me_and_returns_bot_name(self):
        calls = []

        def fake_urlopen(request, timeout=None):
            calls.append(request)
            return _FakeResponse(
                json.dumps(
                    {"status": "OK", "data": {"bot": {"username": "hesabdar_bot"}}}
                ).encode("utf-8")
            )

        with patch.object(
            rubika.urllib.request, "urlopen", side_effect=fake_urlopen
        ):
            result = rubika.check_connection("TOKEN-123")
        self.assertEqual(result["bot"], "hesabdar_bot")
        self.assertEqual(
            calls[0].full_url, "https://botapi.rubika.ir/v3/TOKEN-123/getMe"
        )

    def test_check_connection_requires_token(self):
        with self.assertRaises(rubika.RubikaError) as caught:
            rubika.check_connection(" ")
        self.assertIn("توکن", str(caught.exception))


class RubikaViewTests(_RubikaSaleCase):
    def test_pdf_download_returns_attachment_in_browser_mode(self):
        with patch.object(rubika, "html_to_pdf", return_value=b"%PDF-1.4 demo"):
            response = self.client.get(f"/sales/{self.sale.pk}/invoice.pdf")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertIn("attachment", response["Content-Disposition"])
        self.assertIn("hesabdar-invoice-", response["Content-Disposition"])
        self.assertTrue(response.content.startswith(b"%PDF"))

    def test_desktop_download_saves_the_pdf_in_downloads(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            with patch.object(
                rubika, "html_to_pdf", return_value=b"%PDF-1.4 demo"
            ), override_settings(DESKTOP_MODE=True), patch(
                "ledger.views.Path.home", return_value=home
            ):
                response = self.client.get(f"/sales/{self.sale.pk}/invoice.pdf")
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, "فایل با موفقیت ذخیره شد")
            saved = home / "Downloads" / f"hesabdar-invoice-{self.sale.pk}.pdf"
            self.assertTrue(saved.is_file())
            self.assertEqual(saved.read_bytes(), b"%PDF-1.4 demo")
            # دانلود دوباره نام قبلی را بازنویسی نمی‌کند.
            with patch.object(
                rubika, "html_to_pdf", return_value=b"%PDF-1.4 demo"
            ), override_settings(DESKTOP_MODE=True), patch(
                "ledger.views.Path.home", return_value=home
            ):
                self.client.get(f"/sales/{self.sale.pk}/invoice.pdf")
            second = home / "Downloads" / f"hesabdar-invoice-{self.sale.pk} (1).pdf"
            self.assertTrue(second.is_file())

    def test_desktop_download_does_not_render_pdf_inline(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            with patch.object(
                rubika, "html_to_pdf", return_value=b"%PDF-1.4 demo"
            ), override_settings(DESKTOP_MODE=True), patch(
                "ledger.views.Path.home", return_value=home
            ):
                response = self.client.get(f"/sales/{self.sale.pk}/invoice.pdf")
        self.assertEqual(response["Content-Type"], "text/html; charset=utf-8")
        self.assertNotIn("%PDF", response.content.decode("utf-8", "replace"))

    def test_pdf_failure_redirects_with_message(self):
        with patch.object(
            rubika, "html_to_pdf", side_effect=rubika.RubikaError("مرورگر نیست")
        ):
            response = self.client.get(
                f"/sales/{self.sale.pk}/invoice.pdf", follow=True
            )
        self.assertContains(response, "مرورگر نیست")

    def test_send_saves_chat_id_and_reports_success(self):
        self.shop.rubika_token = "TOKEN-123"
        self.shop.save()
        with patch.object(
            rubika, "send_invoice", return_value={"file_id": "F1", "bytes": 1234}
        ) as sent:
            response = self.client.post(
                f"/sales/{self.sale.pk}/invoice/rubika/",
                {"chat_id": "CHAT-9"},
                follow=True,
            )
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.rubika_chat_id, "CHAT-9")
        self.assertEqual(sent.call_args.args[3], "CHAT-9")
        self.assertContains(response, "ارسال شد")

    def test_send_without_token_points_to_settings(self):
        response = self.client.post(
            f"/sales/{self.sale.pk}/invoice/rubika/",
            {"chat_id": "CHAT-9"},
            follow=True,
        )
        self.assertContains(response, "توکن ربات روبیکا تنظیم نشده")

    def test_invoice_page_shows_rubika_section_only_with_token(self):
        response = self.client.get(f"/sales/{self.sale.pk}/invoice/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "توکن ربات را در")
        self.shop.rubika_token = "TOKEN-123"
        self.shop.save()
        response = self.client.get(f"/sales/{self.sale.pk}/invoice/")
        self.assertContains(response, "ارسال در روبیکا")
        self.assertContains(response, "شناسه چت روبیکای این مشتری")


class RubikaChatDiscoveryTests(_RubikaSaleCase):
    def test_recent_chats_dedupes_updates_and_fetches_names(self):
        replies = [
            {
                "status": "OK",
                "data": {
                    "updates": [
                        {"chat_id": "CHAT-1", "new_message": {"text": "سلام"}},
                        {"chat_id": "CHAT-1", "new_message": {"text": "سلام دوباره"}},
                        {"chat_id": "CHAT-2", "new_message": {"text": "فاکتور را بفرست"}},
                    ]
                },
            },
            {
                "status": "OK",
                "data": {
                    "chat": {
                        "first_name": "مریم",
                        "last_name": "احمدی",
                        "username": "maryam",
                    }
                },
            },
            {"status": "OK", "data": {"chat": {"title": "خرید عمده"}}},
        ]
        calls = []

        def fake_urlopen(request, timeout=None):
            calls.append(request)
            return _FakeResponse(json.dumps(replies[len(calls) - 1]).encode("utf-8"))

        with patch.object(rubika.urllib.request, "urlopen", side_effect=fake_urlopen):
            chats = rubika.recent_chats("TOKEN-123")

        self.assertEqual([row["chat_id"] for row in chats], ["CHAT-1", "CHAT-2"])
        self.assertEqual(chats[0]["name"], "مریم احمدی (@maryam)")
        self.assertEqual(chats[0]["text"], "سلام")
        self.assertEqual(chats[1]["name"], "خرید عمده")
        self.assertEqual(
            calls[0].full_url,
            "https://botapi.rubika.ir/v3/TOKEN-123/getUpdates",
        )
        self.assertEqual(
            calls[1].full_url, "https://botapi.rubika.ir/v3/TOKEN-123/getChat"
        )

    def test_recent_chats_requires_token(self):
        with self.assertRaises(rubika.RubikaError) as caught:
            rubika.recent_chats(" ")
        self.assertIn("توکن", str(caught.exception))

    def test_discovery_lists_chats_on_the_invoice_page(self):
        self.shop.rubika_token = "TOKEN-123"
        self.shop.save()
        with patch.object(
            rubika,
            "recent_chats",
            return_value=[
                {"chat_id": "CHAT-9", "name": "مریم احمدی", "text": "سلام"}
            ],
        ):
            response = self.client.post(
                f"/sales/{self.sale.pk}/invoice/rubika/chats/", follow=True
            )
        self.assertContains(response, "چت مشتری")
        self.assertContains(response, "CHAT-9")
        self.assertContains(response, "ارسال فاکتور به این چت")

    def test_discovery_reports_empty_chat_list(self):
        self.shop.rubika_token = "TOKEN-123"
        self.shop.save()
        with patch.object(rubika, "recent_chats", return_value=[]):
            response = self.client.post(
                f"/sales/{self.sale.pk}/invoice/rubika/chats/", follow=True
            )
        self.assertContains(response, "گفتگویی پیدا نشد")

    def test_discovery_without_token_explains_settings(self):
        response = self.client.post(
            f"/sales/{self.sale.pk}/invoice/rubika/chats/", follow=True
        )
        self.assertContains(response, "توکن ربات روبیکا تنظیم نشده")


class RubikaPersonalAccountTests(_RubikaSaleCase):
    def test_contact_vcard_carries_name_and_phone(self):
        response = self.client.get(f"/sales/{self.sale.pk}/contact.vcf")
        self.assertEqual(response.status_code, 200)
        self.assertIn("text/vcard", response["Content-Type"])
        self.assertIn("contact-", response["Content-Disposition"])
        body = response.content.decode("utf-8")
        self.assertIn("BEGIN:VCARD", body)
        self.assertIn("FN:خانم احمدی", body)
        self.assertIn("TEL;TYPE=CELL:09120000000", body)

    def test_contact_vcard_without_phone_redirects_with_message(self):
        Customer.objects.filter(pk=self.customer.pk).update(phone="")
        response = self.client.get(
            f"/sales/{self.sale.pk}/contact.vcf", follow=True
        )
        self.assertContains(response, "شماره تلفن ثبت نشده")

    def test_invoice_page_offers_personal_rubika_steps(self):
        response = self.client.get(f"/sales/{self.sale.pk}/invoice/")
        self.assertContains(response, "حساب شخصی روبیکا")
        self.assertContains(response, f"/sales/{self.sale.pk}/contact.vcf")
        self.assertContains(response, "https://web.rubika.ir")
        self.assertContains(response, f"فاکتور فروش #{self.sale.pk}")


class RubikaSettingsFormTests(TestCase):
    def test_blank_token_keeps_existing_value_and_masks_it(self):
        obj = AppSettings.load()
        obj.rubika_token = "SECRET-TOKEN-1234"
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
            },
            instance=AppSettings.load(),
        )
        self.assertTrue(form.is_valid(), form.errors)
        saved = form.save()
        self.assertEqual(saved.rubika_token, "SECRET-TOKEN-1234")
        self.assertEqual(saved.masked_rubika_token, "••••••••1234")

    def test_new_token_replaces_the_old_one(self):
        obj = AppSettings.load()
        obj.rubika_token = "OLD"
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
                "rubika_token": "NEW-TOKEN",
            },
            instance=AppSettings.load(),
        )
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.save().rubika_token, "NEW-TOKEN")


class RubikaBackupTests(SimpleTestCase):
    def test_backup_without_secrets_strips_rubika_token(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            db_path = root / "source.sqlite3"
            conn = sqlite3.connect(db_path)
            conn.execute(
                "CREATE TABLE ledger_aiprofile (id integer primary key, api_key text)"
            )
            conn.execute(
                "CREATE TABLE ledger_appsettings (id integer primary key, rubika_token text)"
            )
            conn.execute("INSERT INTO ledger_aiprofile (api_key) VALUES ('sk-test')")
            conn.execute("INSERT INTO ledger_appsettings (rubika_token) VALUES ('RUBIKA-SECRET')")
            conn.commit()
            conn.close()
            original = django_settings.DATABASES["default"]["NAME"]
            django_settings.DATABASES["default"]["NAME"] = str(db_path)
            try:
                with override_settings(DATA_DIR=root):
                    info = create_backup("manual")
            finally:
                django_settings.DATABASES["default"]["NAME"] = original
            import zipfile

            with zipfile.ZipFile(info["path"]) as archive:
                payload = archive.read("db.sqlite3")
            extracted = root / "extracted.sqlite3"
            extracted.write_bytes(payload)
            conn = sqlite3.connect(extracted)
            try:
                self.assertEqual(
                    conn.execute("SELECT api_key FROM ledger_aiprofile").fetchone()[0],
                    "",
                )
                self.assertEqual(
                    conn.execute(
                        "SELECT rubika_token FROM ledger_appsettings"
                    ).fetchone()[0],
                    "",
                )
            finally:
                conn.close()
