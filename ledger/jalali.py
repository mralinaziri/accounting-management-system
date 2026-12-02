from __future__ import annotations

import re
from datetime import date, datetime, time
from decimal import Decimal

import jdatetime
from django.utils import timezone

PERSIAN_DIGITS = "۰۱۲۳۴۵۶۷۸۹"
ARABIC_DIGITS = "٠١٢٣٤٥٦٧٨٩"
MONTHS = [
    "فروردین",
    "اردیبهشت",
    "خرداد",
    "تیر",
    "مرداد",
    "شهریور",
    "مهر",
    "آبان",
    "آذر",
    "دی",
    "بهمن",
    "اسفند",
]


def normalize_digits(value: str) -> str:
    text = str(value or "")
    for index, digit in enumerate(PERSIAN_DIGITS):
        text = text.replace(digit, str(index))
    for index, digit in enumerate(ARABIC_DIGITS):
        text = text.replace(digit, str(index))
    return text.strip()


def as_local(value: datetime | date | None = None) -> datetime:
    if value is None:
        return timezone.localtime()
    if isinstance(value, date) and not isinstance(value, datetime):
        return timezone.make_aware(datetime.combine(value, time(12, 0)))
    if timezone.is_naive(value):
        return timezone.make_aware(value)
    return timezone.localtime(value)


def to_jalali_date(value: date | datetime | None) -> jdatetime.date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        value = timezone.localtime(value).date() if timezone.is_aware(value) else value.date()
    return jdatetime.date.fromgregorian(date=value)


def _to_persian_digits(text: str) -> str:
    return "".join(PERSIAN_DIGITS[int(char)] if char.isdigit() else char for char in text)


def format_jalali(value: date | datetime | None, style: str = "short") -> str:
    if value is None:
        return "—"
    if isinstance(value, datetime):
        local = timezone.localtime(value) if timezone.is_aware(value) else value
        jdate = jdatetime.date.fromgregorian(date=local.date())
        clock = local.strftime("%H:%M")
        if style == "time":
            return clock
        short = _to_persian_digits(f"{jdate.year}/{jdate.month:02d}/{jdate.day:02d}")
        if style == "datetime":
            return f"{short} — {clock}"
        if style == "long":
            return _to_persian_digits(
                f"{jdate.day} {MONTHS[jdate.month - 1]} {jdate.year}"
            )
        return short
    jdate = jdatetime.date.fromgregorian(date=value)
    if style == "long":
        return _to_persian_digits(f"{jdate.day} {MONTHS[jdate.month - 1]} {jdate.year}")
    return _to_persian_digits(f"{jdate.year}/{jdate.month:02d}/{jdate.day:02d}")


def format_time(value: datetime | None) -> str:
    if not value:
        return ""
    local = timezone.localtime(value) if timezone.is_aware(value) else value
    return local.strftime("%H:%M")


def parse_jalali_date(text: str | None, today: date | None = None) -> date | None:
    """پارس تاریخ شمسی؛ سال کوتاه/حذف‌شده با سال جاری تکمیل می‌شود."""
    raw = normalize_digits(str(text or ""))
    if not raw:
        return None
    parts = [part for part in re.split(r"[\/\-.،\s]+", raw) if part]
    if len(parts) not in (2, 3):
        return None
    try:
        numbers = [int(part) for part in parts]
    except ValueError:
        return None

    current = to_jalali_date(today or timezone.localdate())
    assert current is not None
    if len(numbers) == 2:
        year, month, day = current.year, numbers[0], numbers[1]
    else:
        first, second, third = numbers
        if first >= 1000 or len(parts[0]) == 4:
            year, month, day = first, second, third
        elif third >= 1000 or len(parts[2]) == 4:
            day, month, year = first, second, third
        elif first < 100:
            year, month, day = 1400 + first, second, third
        else:
            year, month, day = current.year, first, second
    try:
        jdate = jdatetime.date(year, month, day)
        return jdate.togregorian()
    except (ValueError, TypeError):
        return None


def parse_time(text: str | None) -> time:
    raw = normalize_digits(str(text or ""))
    match = re.search(r"(\d{1,2})\s*[:.]\s*(\d{1,2})", raw)
    if match:
        hour = min(23, int(match.group(1)))
        minute = min(59, int(match.group(2)))
        return time(hour, minute)
    match = re.fullmatch(r"(\d{1,2})", raw)
    if match and 0 <= int(match.group(1)) <= 23:
        return time(int(match.group(1)), 0)
    return time(12, 0)


def parse_jalali_datetime(date_text: str | None, time_text: str | None = None) -> datetime | None:
    parsed = parse_jalali_date(date_text)
    if not parsed:
        return None
    return timezone.make_aware(datetime.combine(parsed, parse_time(time_text)))


def jalali_month_range(anchor: date | None = None) -> tuple[date, date]:
    current = to_jalali_date(anchor or timezone.localdate())
    assert current is not None
    start = jdatetime.date(current.year, current.month, 1).togregorian()
    if current.month == 12:
        next_start = jdatetime.date(current.year + 1, 1, 1).togregorian()
    else:
        next_start = jdatetime.date(current.year, current.month + 1, 1).togregorian()
    return start, next_start


def first_day_of_jalali_month(year: int, month: int) -> date:
    return jdatetime.date(year, month, 1).togregorian()


def commission_payout_date(value: date | datetime | None) -> date | None:
    """پورسانت هر ماه، اول ماه دوم بعد پرداخت می‌شود.

    مثال: پورسانت آبان، اول دی. اگر مقدار ورودی فروش باشد، ماه فروش مبنا است.
    """
    current = to_jalali_date(value)
    if current is None:
        return None
    total = current.year * 12 + (current.month - 1) + 2
    year, month = total // 12, total % 12 + 1
    return first_day_of_jalali_month(year, month)


def add_jalali_months(value: date, months: int) -> date:
    current = to_jalali_date(value)
    assert current is not None
    total = current.year * 12 + (current.month - 1) + months
    year = total // 12
    month = total % 12 + 1
    day = min(current.day, 31 if month <= 6 else 30 if month <= 11 else 29)
    while True:
        try:
            return jdatetime.date(year, month, day).togregorian()
        except ValueError:
            day -= 1


def decimal_or_zero(value) -> Decimal:
    try:
        return Decimal(str(value))
    except Exception:
        return Decimal("0")
