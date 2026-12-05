"""ارسال فاکتور PDF به مشتری با ربات روبیکا (Bot API رسمی).

روبیکا ارسال از «حساب شخصی» را با API رسمی پشتیبانی نمی‌کند؛ بنابراین ارسال با
یک ربات شخصی انجام می‌شود که با @BotFather در روبیکا ساخته می‌شود. مشتری باید
یک بار به همان ربات پیام بدهد تا chat_id او ساخته شود.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import urllib.error
import urllib.request
import uuid
from pathlib import Path

from django.conf import settings
from django.template.loader import render_to_string
from django.utils import timezone

from .jalali import format_jalali
from .messengers import MessengerError, MessengerUnreachableError

API_BASE = "https://botapi.rubika.ir/v3"
TIMEOUT = 30
BROWSER_ENV = "HESABDAR_BROWSER"


class RubikaError(MessengerError):
    pass


class RubikaUnreachableError(RubikaError, MessengerUnreachableError):
    """ربوِیکا در دسترس نیست (قطعی شبکه یا تایم‌اوت)."""


# ---------------------------------------------------------------- PDF (مرورگر)
def _invoice_css() -> str:
    path = Path(settings.BASE_DIR) / "static" / "css" / "invoice.css"
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


def invoice_html(sale, shop) -> str:
    """HTML مستقل فاکتور برای تبدیل به PDF (CSS داخل خودش است)."""
    return render_to_string(
        "ledger/sale_invoice_pdf.html",
        {"sale": sale, "shop": shop, "invoice_css": _invoice_css()},
    )


def _find_browser() -> str | None:
    configured = (os.environ.get(BROWSER_ENV) or "").strip()
    if configured and Path(configured).is_file():
        return configured
    local = os.environ.get("LOCALAPPDATA", "")
    program_files = os.environ.get("ProgramFiles", "C:/Program Files")
    program_files_x86 = os.environ.get("ProgramFiles(x86)", "C:/Program Files (x86)")
    candidates = [
        Path(program_files_x86) / "Microsoft/Edge/Application/msedge.exe",
        Path(program_files) / "Microsoft/Edge/Application/msedge.exe",
        Path(local) / "Microsoft/Edge/Application/msedge.exe",
        Path(program_files) / "Google/Chrome/Application/chrome.exe",
        Path(program_files_x86) / "Google/Chrome/Application/chrome.exe",
        Path(local) / "Google/Chrome/Application/chrome.exe",
        Path("/usr/bin/microsoft-edge"),
        Path("/usr/bin/google-chrome"),
        Path("/usr/bin/chromium"),
    ]
    for candidate in candidates:
        try:
            if candidate.is_file():
                return str(candidate)
        except OSError:
            continue
    for name in ("msedge", "chrome", "google-chrome", "chromium"):
        found = shutil.which(name)
        if found:
            return found
    return None


def html_to_pdf(html: str) -> bytes:
    """تبدیل HTML به PDF با Edge/Chrome در حالت headless (بدون سرور یا نصب اضافه)."""
    browser = _find_browser()
    if not browser:
        raise RubikaError(
            "مرورگر Edge یا Chrome پیدا نشد؛ برای ساخت PDF فاکتور لازم است."
        )
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        html_path = root / "invoice.html"
        html_path.write_text(html, encoding="utf-8")
        creationflags = (
            getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        )
        errors: list[str] = []
        # نسخه‌های مختلف Chrome/Edge یکی از این دو حالت headless را می‌پذیرند.
        for index, headless in enumerate(("--headless=new", "--headless"), start=1):
            pdf_path = root / f"invoice-{index}.pdf"
            command = [
                browser,
                headless,
                "--disable-gpu",
                "--no-first-run",
                "--no-default-browser-check",
                f"--user-data-dir={root / 'profile'}",
                "--no-pdf-header-footer",
                "--print-to-pdf-no-header",
                f"--print-to-pdf={pdf_path}",
                "--virtual-time-budget=5000",
                html_path.as_uri(),
            ]
            try:
                result = subprocess.run(
                    command,
                    capture_output=True,
                    timeout=90,
                    check=False,
                    creationflags=creationflags,
                )
            except (OSError, subprocess.SubprocessError) as exc:
                errors.append(str(exc))
                continue
            if pdf_path.is_file() and pdf_path.stat().st_size > 0:
                return pdf_path.read_bytes()
            message = (result.stderr or result.stdout or b"").decode(
                "utf-8", "replace"
            ).strip()
            errors.append(message[-300:] or f"کد خروج {result.returncode}")
    detail = errors[-1] if errors else "بدون جزئیات"
    raise RubikaError(f"ساخت PDF فاکتور ناموفق بود: {detail}")


# ------------------------------------------------------------------ روبیکا API
def _post_json(url: str, payload: dict, *, error_label: str) -> dict:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=data,
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            body = response.read()
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:300].strip()
        raise RubikaError(
            f"{error_label} (کد {exc.code}) {detail}".strip()
        ) from exc
    except (urllib.error.URLError, OSError) as exc:
        raise RubikaUnreachableError(
            f"{error_label}: ارتباط با روبیکا برقرار نشد — {exc}"
        ) from exc
    try:
        result = json.loads(body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise RubikaError(f"{error_label}: پاسخ روبیکا معتبر نبود.") from exc
    if not isinstance(result, dict):
        raise RubikaError(f"{error_label}: پاسخ روبیکا معتبر نبود.")
    return result


def _api(token: str, method: str, payload: dict) -> dict:
    result = _post_json(
        f"{API_BASE}/{token}/{method}",
        payload,
        error_label=f"درخواست «{method}» به روبیکا انجام نشد",
    )
    status = str(result.get("status") or "").upper()
    if status and status != "OK":
        raise RubikaError(f"روبیکا درخواست «{method}» را رد کرد: {status}")
    data = result.get("data")
    return data if isinstance(data, dict) else {}


def _upload(upload_url: str, payload: bytes, file_name: str) -> str:
    boundary = f"----hesabdar{uuid.uuid4().hex}"
    head = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="{file_name}"\r\n'
        "Content-Type: application/pdf\r\n\r\n"
    ).encode("utf-8")
    tail = f"\r\n--{boundary}--\r\n".encode("utf-8")
    request = urllib.request.Request(
        upload_url,
        data=head + payload + tail,
        method="POST",
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            body = response.read()
    except urllib.error.HTTPError as exc:
        raise RubikaError(
            f"آپلود فایل در روبیکا انجام نشد (کد {exc.code})."
        ) from exc
    except (urllib.error.URLError, OSError) as exc:
        raise RubikaError(f"آپلود فایل در روبیکا انجام نشد: {exc}") from exc
    try:
        result = json.loads(body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise RubikaError("پاسخ آپلود روبیکا معتبر نبود.") from exc
    if not isinstance(result, dict):
        raise RubikaError("پاسخ آپلود روبیکا معتبر نبود.")
    status = str(result.get("status") or "").upper()
    if status and status != "OK":
        raise RubikaError(f"آپلود فایل در روبیکا رد شد: {status}")
    data = result.get("data") if isinstance(result.get("data"), dict) else result
    file_id = str((data or {}).get("file_id") or "").strip()
    if not file_id:
        raise RubikaError("روبیکا شناسهٔ فایل را برنگرداند.")
    return file_id


def upload_document(token: str, payload: bytes, file_name: str) -> str:
    data = _api(token, "requestSendFile", {"type": "File"})
    file_id = str(data.get("file_id") or "").strip()
    if file_id:
        return file_id
    upload_url = str(data.get("upload_url") or "").strip()
    if not upload_url:
        raise RubikaError("روبیکا آدرس آپلود فایل را برنگرداند.")
    return _upload(upload_url, payload, file_name)


def caption(sale, shop) -> str:
    total = f"{sale.total_amount:,.0f}".replace(",", "،")
    local = timezone.localtime(sale.sale_datetime)
    return (
        f"فاکتور فروش #{sale.pk}\n"
        f"{shop.store_name}\n"
        f"مبلغ: {total} {shop.get_currency_display()}\n"
        f"تاریخ: {format_jalali(local.date())}"
    )


def send_text(token: str, chat_id: str, text: str) -> dict:
    """ارسال یک پیام متنی ساده با ربات روبیکا."""
    token = (token or "").strip()
    chat_id = (chat_id or "").strip()
    text = (text or "").strip()
    if not token:
        raise RubikaError(
            "توکن ربات روبیکا تنظیم نشده است؛ در تنظیمات آن را ذخیره کنید."
        )
    if not chat_id:
        raise RubikaError("شناسه چت روبیکای مشتری را وارد کنید.")
    if not text:
        raise RubikaError("متن پیام خالی است.")
    data = _api(token, "sendMessage", {"chat_id": chat_id, "text": text})
    return {"message_id": str(data.get("message_id") or "")}


def check_connection(token: str) -> dict:
    """تست اتصال ربات روبیکا با getMe؛ هیچ پیامی ارسال نمی‌شود."""
    token = (token or "").strip()
    if not token:
        raise RubikaError(
            "توکن ربات روبیکا تنظیم نشده است؛ در تنظیمات آن را ذخیره کنید."
        )
    data = _api(token, "getMe", {})
    bot = data.get("bot") if isinstance(data.get("bot"), dict) else data
    for key in ("username", "bot_id"):
        value = str(bot.get(key) or "").strip()
        if value:
            return {"bot": value}
    return {}


def recent_chats(token: str, limit: int = 50) -> list[dict]:
    """گفتگوهای تازهٔ ربات را برمی‌گرداند تا chat_id مشتری بدون جست‌وجوی دستی پیدا شود.

    روبیکا برای هر پیام تازه، chat_id را در خود آپدیت می‌فرستد؛ نام چت با getChat
    گرفته می‌شود تا انتخاب مشتری ساده باشد.
    """
    token = (token or "").strip()
    if not token:
        raise RubikaError(
            "توکن ربات روبیکا تنظیم نشده است؛ در تنظیمات آن را ذخیره کنید."
        )
    data = _api(token, "getUpdates", {"limit": limit})
    updates = data.get("updates")
    if not isinstance(updates, list):
        updates = []
    chats: dict[str, dict] = {}
    for update in updates:
        if not isinstance(update, dict):
            continue
        chat_id = str(update.get("chat_id") or "").strip()
        if not chat_id or chat_id in chats:
            continue
        message = update.get("new_message")
        message = message if isinstance(message, dict) else {}
        chats[chat_id] = {
            "chat_id": chat_id,
            "name": "",
            "text": str(message.get("text") or "").strip()[:80],
        }
    result: list[dict] = []
    for row in chats.values():
        try:
            info = _api(token, "getChat", {"chat_id": row["chat_id"]})
        except RubikaUnreachableError:
            raise
        except RubikaError:
            info = {}
        chat = info.get("chat") if isinstance(info.get("chat"), dict) else info
        parts = [
            str(chat.get(key) or "").strip()
            for key in ("first_name", "last_name", "title")
        ]
        name = " ".join(part for part in parts if part).strip()
        username = str(chat.get("username") or "").strip()
        if username:
            name = f"{name} (@{username})".strip()
        row["name"] = name
        result.append(row)
    return result


def send_invoice(sale, shop, token: str, chat_id: str) -> dict:
    """ساخت PDF فاکتور و ارسال آن به چت مشتری در روبیکا."""
    token = (token or "").strip()
    chat_id = (chat_id or "").strip()
    if not token:
        raise RubikaError(
            "توکن ربات روبیکا تنظیم نشده است؛ در تنظیمات آن را ذخیره کنید."
        )
    if not chat_id:
        raise RubikaError("شناسه چت روبیکای مشتری را وارد کنید.")
    payload = html_to_pdf(invoice_html(sale, shop))
    file_id = upload_document(
        token, payload, f"hesabdar-invoice-{sale.pk}.pdf"
    )
    _api(
        token,
        "sendFile",
        {"chat_id": chat_id, "file_id": file_id, "text": caption(sale, shop)},
    )
    return {"file_id": file_id, "bytes": len(payload)}
