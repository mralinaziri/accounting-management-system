"""ارسال متن با ربات تلگرام و بله (Bot API سازگار تلگرام).

هر دو سرویس توکن ربات از @BotFather می‌گیرند و پاسخ JSON با فیلد ok برمی‌گردانند؛
فقط آدرس پایه متفاوت است. این دو کانال جایگزین روبیکا هستند تا وقتی روبیکا در
دسترس نیست، پیام از یک پیام‌رسان دیگر برود. «تست اتصال» با getMe انجام می‌شود
و هیچ پیامی نمی‌فرستد و به شناسهٔ چت نیاز ندارد.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request

from .services import LedgerError

TELEGRAM_API = "https://api.telegram.org/bot{token}/{method}"
BALE_API = "https://tapi.bale.ai/bot{token}/{method}"
TIMEOUT = 20


class MessengerError(LedgerError):
    pass


class MessengerUnreachableError(MessengerError):
    """پیام‌رسان در دسترس نیست (قطعی شبکه، تایم‌اوت یا خطای ۵xx)."""


def _call(
    api_base: str,
    token: str,
    method: str,
    payload: dict | None,
    label: str,
) -> dict:
    token = (token or "").strip()
    if not token:
        raise MessengerError(
            f"توکن ربات {label} تنظیم نشده است؛ در تنظیمات آن را ذخیره کنید."
        )

    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(
        api_base.format(token=token, method=method),
        data=data,
        method="POST" if data is not None else "GET",
        headers=headers,
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            body = response.read()
    except urllib.error.HTTPError as exc:
        detail = _error_detail(exc.read())
        message = f"{label} درخواست را نپذیرفت (کد {exc.code}) {detail}".strip()
        if exc.code >= 500:
            raise MessengerUnreachableError(message) from exc
        raise MessengerError(message) from exc
    except (urllib.error.URLError, OSError) as exc:
        raise MessengerUnreachableError(f"{label} در دسترس نیست — {exc}") from exc

    try:
        result = json.loads(body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        result = None
    if not isinstance(result, dict):
        raise MessengerError(f"پاسخ {label} معتبر نبود.")
    if not result.get("ok"):
        detail = str(result.get("description") or "").strip()
        raise MessengerError(
            f"{label} درخواست را نپذیرفت{': ' + detail if detail else ''}."
        )
    data = result.get("result")
    return data if isinstance(data, dict) else {}


def _error_detail(body: bytes) -> str:
    try:
        parsed = json.loads(body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return ""
    if not isinstance(parsed, dict):
        return ""
    return str(parsed.get("description") or "").strip()


def _send_text(api_base: str, token: str, chat_id: str, text: str, label: str) -> dict:
    chat_id = (chat_id or "").strip()
    text = (text or "").strip()
    if not chat_id:
        raise MessengerError(f"شناسه چت {label} مشتری خالی است.")
    if not text:
        raise MessengerError("متن پیام خالی است.")
    data = _call(
        api_base, token, "sendMessage", {"chat_id": chat_id, "text": text}, label
    )
    return {"message_id": str(data.get("message_id") or "")}


def _check(api_base: str, token: str, label: str) -> dict:
    """تست توکن با getMe؛ بی‌خطر و بدون ارسال پیام."""
    data = _call(api_base, token, "getMe", None, label)
    name = str(data.get("username") or data.get("first_name") or "").strip()
    return {"bot": name} if name else {}


def send_telegram_text(token: str, chat_id: str, text: str) -> dict:
    return _send_text(TELEGRAM_API, token, chat_id, text, "تلگرام")


def send_bale_text(token: str, chat_id: str, text: str) -> dict:
    return _send_text(BALE_API, token, chat_id, text, "بله")


def check_telegram(token: str) -> dict:
    return _check(TELEGRAM_API, token, "تلگرام")


def check_bale(token: str) -> dict:
    return _check(BALE_API, token, "بله")
