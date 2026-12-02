"""تبدیل مبلغ به حروف فارسی؛ برای کنترل خطای صفر کم/زیاد در فرم‌ها."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation

ONES = (
    "",
    "یک",
    "دو",
    "سه",
    "چهار",
    "پنج",
    "شش",
    "هفت",
    "هشت",
    "نه",
)
TEENS = (
    "ده",
    "یازده",
    "دوازده",
    "سیزده",
    "چهارده",
    "پانزده",
    "شانزده",
    "هفده",
    "هجده",
    "نوزده",
)
TENS = ("", "", "بیست", "سی", "چهل", "پنجاه", "شصت", "هفتاد", "هشتاد", "نود")
HUNDREDS = (
    "",
    "صد",
    "دویست",
    "سیصد",
    "چهارصد",
    "پانصد",
    "ششصد",
    "هفتصد",
    "هشتصد",
    "نهصد",
)
SCALES = ("", "هزار", "میلیون", "میلیارد", "هزار میلیارد", "میلیون میلیارد")


def _under_thousand(number: int) -> list[str]:
    parts: list[str] = []
    hundreds, rest = divmod(number, 100)
    if hundreds:
        parts.append(HUNDREDS[hundreds])
    if rest:
        if rest < 10:
            parts.append(ONES[rest])
        elif rest < 20:
            parts.append(TEENS[rest - 10])
        else:
            tens, ones = divmod(rest, 10)
            parts.append(TENS[tens])
            if ones:
                parts.append(ONES[ones])
    return parts


def number_to_words(number: int) -> str:
    if number == 0:
        return "صفر"
    words: list[str] = []
    groups: list[int] = []
    remaining = abs(int(number))
    while remaining:
        remaining, part = divmod(remaining, 1000)
        groups.append(part)
    for index in range(len(groups) - 1, -1, -1):
        part = groups[index]
        if not part:
            continue
        phrase = " و ".join(_under_thousand(part))
        if index:
            phrase = f"{phrase} {SCALES[index]}"
        words.append(phrase)
    text = " و ".join(words)
    return f"منفی {text}" if number < 0 else text


def money_to_words(value, currency: str = "تومان") -> str:
    """«۲٬۰۰۰٬۰۰۰ تومان — دو میلیون تومان» (بدون بخش نمایش عدد)."""
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return ""
    negative = amount < 0
    amount = abs(amount).quantize(Decimal("0.01"))
    whole = int(amount)
    cents = int((amount - whole) * 100)
    text = number_to_words(whole)
    if cents:
        text = f"{text} و {number_to_words(cents)}"
    if negative:
        text = f"منفی {text}"
    return f"{text} {currency}".strip()


def grouped(value, decimals: int = 0) -> str:
    """عدد با جداکننده هزارگان و ارقام فارسی."""
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return ""
    if decimals:
        raw = f"{amount:,.{decimals}f}"
    else:
        raw = f"{amount:,.0f}"
    persian = "۰۱۲۳۴۵۶۷۸۹"
    return "".join(persian[int(char)] if char.isdigit() else char for char in raw)
