from __future__ import annotations

import base64
import io
import json
import mimetypes
import re
import uuid
import urllib.error
import urllib.request
from dataclasses import dataclass

from django.conf import settings

from .models import AiProfile


class AIError(Exception):
    pass


class AITimeout(AIError):
    """سرویس هوش مصنوعی در زمان مقرر پاسخ نداد."""


@dataclass
class AIResult:
    text: str
    usage: dict


def _endpoint(base_url: str) -> str:
    base = (base_url or "").strip().rstrip("/")
    if not base:
        raise AIError("آدرس Base URL خالی است.")
    if base.endswith("/chat/completions"):
        return base
    return f"{base}/chat/completions"


def _error_message(status: int, body: str) -> str:
    body = (body or "").lower()
    if status in (401, 403):
        return "کلید API پذیرفته نشد (خطای احراز هویت). کلید را بررسی کنید."
    if status == 404:
        return "آدرس یا نام مدل پیدا نشد. Base URL و Model Name را بررسی کنید."
    if status == 429:
        return "محدودیت درخواست یا اعتبار سرویس هوش مصنوعی تمام شده است. کمی بعد تلاش کنید."
    if status >= 500:
        return "سرویس هوش مصنوعی در حال حاضر خطا می‌دهد. بعداً دوباره تلاش کنید."
    if "vision" in body or "image" in body or "multimodal" in body:
        return "مدل انتخاب‌شده از تصویر پشتیبانی نمی‌کند. یک مدل Vision انتخاب کنید."
    return f"خطای سرویس هوش مصنوعی (HTTP {status}). جزئیات کلید یا تصویر در برنامه ذخیره نمی‌شود."


def chat(
    profile: AiProfile,
    messages: list[dict],
    *,
    model: str | None = None,
    json_mode: bool = True,
    timeout: int | None = None,
) -> AIResult:
    if not profile.api_key:
        raise AIError("کلید API در تنظیمات هوش مصنوعی وارد نشده است.")
    payload = {
        "model": model or profile.model,
        "messages": messages,
        "temperature": 0.1,
    }
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    request = urllib.request.Request(
        _endpoint(profile.base_url),
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {profile.api_key}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout or settings.AI_DEFAULT_TIMEOUT) as response:
            raw = response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        body = ""
        try:
            body = exc.read().decode("utf-8", errors="replace")
        except Exception:
            pass
        raise AIError(_error_message(exc.code, body)) from exc
    except TimeoutError as exc:
        raise AITimeout(
            "سرویس هوش مصنوعی در زمان مقرر پاسخ نداد (Timeout). اتصال اینترنت را بررسی "
            "کنید و کمی بعد دوباره تلاش کنید."
        ) from exc
    except urllib.error.URLError as exc:
        reason = str(getattr(exc, "reason", "قطع ارتباط"))
        raise AIError(f"ارتباط با سرویس هوش مصنوعی برقرار نشد: {reason}") from exc
    except Exception as exc:
        raise AIError("خطای غیرمنتظره در ارتباط با سرویس هوش مصنوعی رخ داد.") from exc

    try:
        data = json.loads(raw)
        content = data["choices"][0]["message"]["content"]
    except Exception as exc:
        raise AIError("پاسخ سرویس هوش مصنوعی ساختار قابل خواندن نداشت.") from exc
    if isinstance(content, list):
        content = "".join(
            item.get("text", "") for item in content if isinstance(item, dict)
        )
    return AIResult(text=str(content or ""), usage=data.get("usage") or {})


def _audio_endpoint(base_url: str) -> str:
    base = (base_url or "").strip().rstrip("/")
    if not base:
        raise AIError("آدرس Base URL خالی است.")
    if base.endswith("/audio/transcriptions"):
        return base
    return f"{base}/audio/transcriptions"


def transcribe_audio(profile: AiProfile, audio_file, *, timeout: int = 90) -> str:
    """تبدیل صدای ضبط‌شده به متن با endpoint سازگار OpenAI."""
    if not profile.api_key:
        raise AIError("کلید API در تنظیمات هوش مصنوعی وارد نشده است.")
    try:
        audio_file.seek(0)
        content = audio_file.read()
    except Exception as exc:
        raise AIError("فایل صدا قابل خواندن نبود.") from exc
    if not content:
        raise AIError("صدای ضبط‌شده خالی است.")
    if len(content) > 25 * 1024 * 1024:
        raise AIError("حجم صدای ضبط‌شده بیش از حد مجاز (۲۵ مگابایت) است.")
    boundary = f"----hesabdar-{uuid.uuid4().hex}"
    filename = getattr(audio_file, "name", "voice.webm") or "voice.webm"
    content_type = mimetypes.guess_type(filename)[0] or "audio/webm"
    lines: list[bytes] = []

    def add_field(name: str, value: str) -> None:
        lines.extend(
            [
                f"--{boundary}".encode(),
                f'Content-Disposition: form-data; name="{name}"'.encode(),
                b"",
                value.encode("utf-8"),
            ]
        )

    add_field("model", profile.transcription_model or "whisper-1")
    add_field("language", "fa")
    add_field("response_format", "json")
    lines.extend(
        [
            f"--{boundary}".encode(),
            f'Content-Disposition: form-data; name="file"; filename="{filename}"'.encode(),
            f"Content-Type: {content_type}".encode(),
            b"",
            content,
            f"--{boundary}--".encode(),
            b"",
        ]
    )
    body = b"\r\n".join(lines)
    request = urllib.request.Request(
        _audio_endpoint(profile.base_url),
        data=body,
        headers={
            "Authorization": f"Bearer {profile.api_key}",
            "Content-Type": f"multipart/form-data; boundary={boundary}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        try:
            error_body = exc.read().decode("utf-8", errors="replace")
        except Exception:
            error_body = ""
        if exc.code == 404:
            raise AIError(
                "سرویس تبدیل گفتار در این Base URL پیدا نشد یا مدل رونویسی پشتیبانی نمی‌شود. "
                "مدل تبدیل گفتار را در تنظیمات AI بررسی کنید."
            ) from exc
        raise AIError(_error_message(exc.code, error_body)) from exc
    except TimeoutError as exc:
        raise AIError("تبدیل گفتار بیش از حد طول کشید (Timeout). دوباره تلاش کنید.") from exc
    except urllib.error.URLError as exc:
        reason = str(getattr(exc, "reason", "قطع ارتباط"))
        raise AIError(f"ارتباط با سرویس تبدیل گفتار برقرار نشد: {reason}") from exc
    try:
        data = json.loads(raw)
        text = data.get("text") if isinstance(data, dict) else None
    except Exception:
        text = raw.strip()
    if not text:
        raise AIError("سرویس تبدیل گفتار متنی برنگرداند؛ دوباره تلاش کنید.")
    return str(text).strip()


def parse_json(text: str) -> dict | list:
    cleaned = (text or "").strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    candidates = [cleaned]
    if "{" in cleaned:
        candidates.append(cleaned[cleaned.find("{") : cleaned.rfind("}") + 1])
    if "[" in cleaned:
        candidates.append(cleaned[cleaned.find("[") : cleaned.rfind("]") + 1])
    for candidate in candidates:
        try:
            value = json.loads(candidate)
            if isinstance(value, (dict, list)):
                return value
        except Exception:
            continue
    raise AIError("پاسخ هوش مصنوعی JSON معتبر نبود؛ لطفاً دوباره تلاش کنید.")


def image_data_url(image_file, max_side: int | None = None, quality: int = 82) -> str:
    """فشرده‌سازی تصویر پیش از ارسال؛ شماره کارت در پرامپت حذف می‌شود."""
    max_side = max_side or settings.AI_MAX_IMAGE_SIDE
    try:
        from PIL import Image

        image_file.seek(0)
        source = Image.open(image_file)
        source = source.convert("RGB")
        source.thumbnail((max_side, max_side))
        buffer = io.BytesIO()
        source.save(buffer, format="JPEG", quality=quality, optimize=True)
        data = buffer.getvalue()
    except Exception:
        try:
            image_file.seek(0)
            data = image_file.read()
        except Exception as exc:
            raise AIError("تصویر قابل خواندن نبود.") from exc
    encoded = base64.b64encode(data).decode("ascii")
    return f"data:image/jpeg;base64,{encoded}"


def _system(profile: AiProfile, task: str) -> str:
    extra = (profile.extra_prompt or "").strip()
    base = (
        "تو دستیار استخراج اطلاعات یک دفتر حسابداری فارسی لوازم خانگی هستی. "
        "فقط چیزی را که در تصویر یا متن می‌بینی استخراج کن؛ مبلغ، درصد یا پورسانت را محاسبه نکن. "
        "هیچ‌گاه شماره کامل کارت، رمز یا CVV2 را برنگردان. "
        "اگر در خواندن چیزی مطمئن نیستی، فیلد confidence را کم و issues را پر کن. "
        "خروجی باید فقط JSON معتبر باشد."
    )
    if extra:
        base += f"\nدستورالعمل اختصاصی کاربر: {extra}"
    return f"{base}\nوظیفه: {task}"


def extraction_prompt(profile: AiProfile) -> str:
    return _system(
        profile,
        "صفحه دفتر را بخوان و آرایه‌ای با کلید rows برگردان. هر ردیف می‌تواند "
        "kind (sale یا payment)، person_name، customer_name، product_name، model، "
        "amount_text، currency (toman/rial)، percent (فقط اگر صریح نوشته شده)، "
        "date_text، time_text، pos_name و confidence (0 تا 1) داشته باشد. "
        "اگر یک ردیف دفتر چند کالا دارد، همه را در کلید items همان ردیف با "
        "product_name، model، quantity، unit_price_text، discount_text و notes بگذار. "
        "اعداد فارسی/عربی را نگه دار یا به لاتین تبدیل کن، اما مبلغ مبهم را حدس نزن و در issues بنویس. "
        "سال کوتاه یا حذف‌شده را حدس نزن؛ date_text را همان‌طور که هست برگردان. "
        "در دفترهای لوازم خانگی عبارت «۲۸ تومن» یعنی ۲۸ میلیون تومان؛ آن را به "
        "amount_text با شکل «۲۸ میلیون تومان» تبدیل کن و اگر مطمئن نیستی confidence را کم کن. "
        "تفاوت ریال و تومان را با کلید currency مشخص کن، اما مبلغ را محاسبه نکن. "
        "مثال: {\"rows\":[{\"kind\":\"sale\",\"customer_name\":\"خانم احمدی\","
        "\"product_name\":\"لباسشویی پاکشوما\",\"amount_text\":\"۲۸ تومن\","
        "\"currency\":\"toman\",\"date_text\":\"۱۱/۲۵\",\"confidence\":0.8}]}"
    )


def extract_ledger(profile: AiProfile, image_file) -> dict:
    data_url = image_data_url(image_file)
    result = chat(
        profile,
        [
            {"role": "system", "content": extraction_prompt(profile)},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "این صفحه دفتر است؛ ردیف‌ها را استخراج کن."},
                    {"type": "image_url", "image_url": {"url": data_url}},
                ],
            },
        ],
        model=profile.vision_model_name,
    )
    parsed = parse_json(result.text)
    if isinstance(parsed, list):
        parsed = {"rows": parsed}
    if not isinstance(parsed, dict):
        raise AIError("ساختار پاسخ صفحه دفتر معتبر نبود.")
    rows = parsed.get("rows")
    if not isinstance(rows, list):
        raise AIError("پاسخ هوش مصنوعی کلید rows نداشت.")
    return {"rows": rows, "raw": parsed}


def receipt_prompt(profile: AiProfile) -> str:
    return _system(
        profile,
        "رسید کارت‌خوان یا واریز را بخوان. فقط JSON با کلیدهای amount_text، currency، "
        "date_text، time_text، bank_name، pos_name، reference و confidence برگردان. "
        "شماره کارت را حتی اگر دیدی برنگردان و در متن خروجی تکرار نکن."
    )


def extract_receipt(profile: AiProfile, image_file) -> dict:
    data_url = image_data_url(image_file)
    result = chat(
        profile,
        [
            {"role": "system", "content": receipt_prompt(profile)},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "اطلاعات این رسید پرداخت را استخراج کن."},
                    {"type": "image_url", "image_url": {"url": data_url}},
                ],
            },
        ],
        model=profile.vision_model_name,
    )
    parsed = parse_json(result.text)
    if not isinstance(parsed, dict):
        raise AIError("پاسخ رسید ساختار معتبر نداشت.")
    parsed.pop("card_number", None)
    parsed.pop("cvv2", None)
    parsed.pop("password", None)
    return parsed


def quick_entry_prompt(profile: AiProfile) -> str:
    return _system(
        profile,
        "متن خودمانی کاربر را بخوان و بگو به کدام دفتر مربوط است. فقط JSON برگردان. "
        "کلید kind یکی از این چهار حالت است: sale (فروش کالا)، payment (پرداخت/دریافت پول از مشتری)، "
        "customer (ثبت مشتری جدید) یا cheque (چک دریافتی). ساختار: "
        "{\"kind\":\"sale|payment|customer|cheque\",\"customer_name\":\"\",\"customer_phone\":\"\",\"address\":\"\","
        "\"seller_name\":\"\",\"is_self\":true,"
        "\"items\":[{\"product_name\":\"\",\"model\":\"\",\"quantity\":1,"
        "\"unit_price_text\":\"\",\"discount_text\":\"\",\"notes\":\"\"}],"
        "\"product_name\":\"\",\"model\":\"\",\"total_amount_text\":\"\",\"down_payment_text\":\"\","
        "\"payment_type\":\"cash|installment\",\"payment_amount_text\":\"\",\"amount_text\":\"\","
        "\"payment_method\":\"pos|cash|card_to_card|cheque|transfer\","
        "\"pos_name\":\"\",\"date_text\":\"\",\"time_text\":\"\",\"installment_count\":0,"
        "\"cheque_number\":\"\",\"bank_name\":\"\",\"due_date_text\":\"\","
        "\"confidence\":0.0,\"notes\":\"\"}. "
        "برای فروش از items و total_amount_text استفاده کن. برای پرداخت مبلغ را در amount_text بگذار. "
        "برای چک مبلغ در amount_text، شماره در cheque_number، بانک در bank_name و تاریخ چک در due_date_text. "
        "برای مشتری جدید فقط نام، تلفن و آدرس را پر کن. "
        "عبارت‌های خودمانی مثل «۲۸ تومن» یعنی ۲۸ میلیون تومان؛ مبلغ‌ها را با شکل روشن "
        "«۲۸ میلیون تومان» برگردان. هیچ مبلغ یا قسطی را محاسبه نکن؛ فقط برداشت خود را برگردان. "
        "اگر فاکتور چند کالا دارد، همه را در آرایه items با نام، مدل، تعداد، قیمت واحد و تخفیف ردیف بگذار. "
        "اگر نوع متن روشن نیست kind را sale بگذار و confidence را کم کن و در notes بنویس."
    )


def parse_quick_entry(profile: AiProfile, text: str, *, timeout: int | None = None) -> dict:
    timeout = timeout or getattr(settings, "AI_QUICK_TIMEOUT", settings.AI_DEFAULT_TIMEOUT)
    for attempt in range(2):
        try:
            result = chat(
                profile,
                [
                    {"role": "system", "content": quick_entry_prompt(profile)},
                    {"role": "user", "content": text},
                ],
                model=profile.model,
                timeout=timeout,
            )
            break
        except AITimeout:
            if attempt == 1:
                raise AITimeout(
                    "پاسخ هوش مصنوعی در زمان مقرر نرسید (Timeout) حتی پس از تلاش دوباره. "
                    "اتصال اینترنت یا سرویس را بررسی کنید و کمی بعد دوباره بفرستید."
                ) from None
    parsed = parse_json(result.text)
    if not isinstance(parsed, dict):
        raise AIError("پاسخ ثبت سریع ساختار معتبر نداشت.")
    return parsed


def rewrite_reminder(profile: AiProfile, text: str) -> str:
    result = chat(
        profile,
        [
            {
                "role": "system",
                "content": (
                    "متن یادآوری قسط را محترمانه، کوتاه و مناسب واتساپ/پیامک بازنویسی کن. "
                    "هیچ مبلغ یا تاریخی را تغییر نده و هیچ ادعای قانونی نکن. فقط متن نهایی را برگردان."
                ),
            },
            {"role": "user", "content": text},
        ],
        model=profile.model,
        json_mode=False,
    )
    return result.text.strip()


def test_profile(profile: AiProfile) -> dict:
    messages = [{"role": "user", "content": "فقط بنویس: اتصال برقرار است"}]
    text_result = chat(profile, messages, model=profile.model, json_mode=False, timeout=25)
    result = {
        "text_ok": True,
        "text_model": profile.model,
        "text_reply": text_result.text[:80],
        "vision_ok": False,
        "vision_model": profile.vision_model_name,
        "vision_error": "",
    }
    try:
        from PIL import Image

        image = Image.new("RGB", (24, 24), (255, 255, 255))
        buffer = io.BytesIO()
        image.save(buffer, format="JPEG")
        buffer.seek(0)
        data_url = image_data_url(buffer, max_side=32)
        vision_messages = [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "یک کلمه بگو: تصویر"},
                    {"type": "image_url", "image_url": {"url": data_url}},
                ],
            }
        ]
        chat(profile, vision_messages, model=profile.vision_model_name, json_mode=False, timeout=30)
        result["vision_ok"] = True
    except AIError as exc:
        result["vision_error"] = str(exc)
    return result

