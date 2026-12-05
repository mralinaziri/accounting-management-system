from __future__ import annotations

import json
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from django.test import SimpleTestCase

from . import messengers


class _FakeResponse:
    def __init__(self, payload: bytes):
        self._payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self) -> bytes:
        return self._payload

    def close(self) -> None:
        pass


class TelegramBaleSendTests(SimpleTestCase):
    def test_telegram_uses_its_api_with_token_and_payload(self):
        calls = []

        def fake_urlopen(request, timeout=None):
            calls.append(request)
            return _FakeResponse(
                json.dumps({"ok": True, "result": {"message_id": 42}}).encode()
            )

        with patch.object(
            messengers.urllib.request, "urlopen", side_effect=fake_urlopen
        ):
            result = messengers.send_telegram_text("TG-TOKEN", "123", "سلام")
        self.assertEqual(result["message_id"], "42")
        self.assertEqual(
            calls[0].full_url, "https://api.telegram.org/botTG-TOKEN/sendMessage"
        )
        sent = json.loads(calls[0].data.decode())
        self.assertEqual(sent["chat_id"], "123")
        self.assertEqual(sent["text"], "سلام")

    def test_bale_uses_bale_api(self):
        calls = []

        def fake_urlopen(request, timeout=None):
            calls.append(request)
            return _FakeResponse(json.dumps({"ok": True, "result": {}}).encode())

        with patch.object(
            messengers.urllib.request, "urlopen", side_effect=fake_urlopen
        ):
            messengers.send_bale_text("BL-TOKEN", "456", "خبر")
        self.assertEqual(
            calls[0].full_url, "https://tapi.bale.ai/botBL-TOKEN/sendMessage"
        )

    def test_rejected_message_is_a_normal_error_not_unreachable(self):
        def fake_urlopen(request, timeout=None):
            raise HTTPError(
                request.full_url,
                403,
                "Forbidden",
                {},
                _FakeResponse(
                    json.dumps(
                        {"ok": False, "description": "bot was blocked by the user"}
                    ).encode()
                ),
            )

        with patch.object(
            messengers.urllib.request, "urlopen", side_effect=fake_urlopen
        ):
            with self.assertRaises(messengers.MessengerError) as caught:
                messengers.send_telegram_text("TG", "1", "x")
        self.assertNotIsInstance(caught.exception, messengers.MessengerUnreachableError)
        self.assertIn("blocked", str(caught.exception))

    def test_network_failure_is_unreachable(self):
        with patch.object(
            messengers.urllib.request, "urlopen", side_effect=URLError("offline")
        ):
            with self.assertRaises(messengers.MessengerUnreachableError):
                messengers.send_bale_text("BL", "1", "x")

    def test_missing_token_is_reported_in_persian(self):
        with self.assertRaises(messengers.MessengerError) as caught:
            messengers.send_telegram_text("", "1", "x")
        self.assertIn("توکن ربات تلگرام", str(caught.exception))

    def test_check_telegram_uses_get_me_without_chat_or_payload(self):
        calls = []

        def fake_urlopen(request, timeout=None):
            calls.append(request)
            return _FakeResponse(
                json.dumps({"ok": True, "result": {"username": "my_bot"}}).encode()
            )

        with patch.object(
            messengers.urllib.request, "urlopen", side_effect=fake_urlopen
        ):
            result = messengers.check_telegram("TG-TOKEN")
        self.assertEqual(result["bot"], "my_bot")
        self.assertEqual(
            calls[0].full_url, "https://api.telegram.org/botTG-TOKEN/getMe"
        )
        self.assertIsNone(calls[0].data)

    def test_check_bale_uses_bale_get_me(self):
        calls = []

        def fake_urlopen(request, timeout=None):
            calls.append(request)
            return _FakeResponse(json.dumps({"ok": True, "result": {}}).encode())

        with patch.object(
            messengers.urllib.request, "urlopen", side_effect=fake_urlopen
        ):
            messengers.check_bale("BL-TOKEN")
        self.assertEqual(
            calls[0].full_url, "https://tapi.bale.ai/botBL-TOKEN/getMe"
        )

    def test_check_reports_rejected_token_as_an_error(self):
        def fake_urlopen(request, timeout=None):
            raise HTTPError(
                request.full_url,
                401,
                "Unauthorized",
                {},
                _FakeResponse(
                    json.dumps(
                        {"ok": False, "description": "Unauthorized"}
                    ).encode()
                ),
            )

        with patch.object(
            messengers.urllib.request, "urlopen", side_effect=fake_urlopen
        ):
            with self.assertRaises(messengers.MessengerError) as caught:
                messengers.check_telegram("BAD")
        self.assertIn("Unauthorized", str(caught.exception))
