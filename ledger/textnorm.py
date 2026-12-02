"""یکسان‌سازی متن فارسی برای جست‌وجو، تطبیق نام و تشخیص مشتری تکراری.

«احمدي» و «احمدی»، «ک» عربی و فارسی، ارقام فارسی/عربی/انگلیسی، نیم‌فاصله و
فاصله‌های اضافه همه به یک شکل تبدیل می‌شوند تا دو رکورد تکراری ساخته نشود.
"""

from __future__ import annotations

import difflib
import re

PERSIAN_DIGITS = "۰۱۲۳۴۵۶۷۸۹"
ARABIC_DIGITS = "٠١٢٣٤٥٦٧٨٩"

_CHAR_MAP = str.maketrans(
    {
        "ي": "ی",
        "ى": "ی",
        "ﻯ": "ی",
        "ك": "ک",
        "ﻙ": "ک",
        "ة": "ه",
        "ۀ": "ه",
        "أ": "ا",
        "إ": "ا",
        "ؤ": "و",
        "ئ": "ی",
        "ـ": "",
        "\u200c": " ",  # نیم‌فاصله
        "\u200d": "",
        "\u200e": "",
        "\u200f": "",
        "\ufeff": "",
    }
)

# پیشوندهای احترامی که در تطبیق نام نادیده گرفته می‌شوند.
NAME_PREFIXES = (
    "آقای",
    "آقا",
    "جناب",
    "خانم",
    "سرکار",
    "مهندس",
    "دکتر",
    "حاج",
    "حاجی",
    "استاد",
    "برادر",
    "خواهر",
)

_PUNCTUATION = re.compile(r"[.,،؛;:!?؟'\"«»()\[\]{}\-_/\\+*#@]")


def normalize_text(value) -> str:
    """متن یکسان‌شده با فاصله‌های معمولی و ارقام لاتین."""
    text = str(value or "")
    for index, digit in enumerate(PERSIAN_DIGITS):
        text = text.replace(digit, str(index))
    for index, digit in enumerate(ARABIC_DIGITS):
        text = text.replace(digit, str(index))
    text = text.translate(_CHAR_MAP)
    text = text.replace("\u066c", ",").replace("\u060c", ",")
    return re.sub(r"\s+", " ", text).strip()


def name_key(value) -> str:
    """کلید مقایسه نام: بدون پیشوند احترام، بدون فاصله و نقطه‌گذاری."""
    text = normalize_text(value)
    text = _PUNCTUATION.sub(" ", text)
    words = text.split()
    while words and words[0] in NAME_PREFIXES:
        words.pop(0)
    compact = "".join(words)
    return compact or re.sub(r"\s+", "", text)


def similarity(first, second) -> float:
    left, right = name_key(first), name_key(second)
    if not left or not right:
        return 0.0
    if left == right:
        return 1.0
    if left in right or right in left:
        return 0.9
    return difflib.SequenceMatcher(None, left, right).ratio()


def similar_names(query: str, names, limit: int = 5, threshold: float = 0.62):
    """نام‌های مشابه با اختلاف املایی یا پیشوند «آقای/خانم» را برمی‌گرداند."""
    scored = []
    for name in names:
        score = similarity(query, name)
        if score >= threshold:
            scored.append((score, name))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [name for _, name in scored[:limit]]


def parse_jalali_month(text) -> tuple[int, int] | None:
    """«۱۴۰۳/۰۵» یا «1403-5» را به (سال، ماه) تبدیل می‌کند."""
    raw = normalize_text(text)
    match = re.fullmatch(r"(\d{4})\s*[/\-.]\s*(\d{1,2})", raw)
    if not match:
        return None
    year, month = int(match.group(1)), int(match.group(2))
    if not 1 <= month <= 12 or not 1300 <= year <= 1500:
        return None
    return year, month
