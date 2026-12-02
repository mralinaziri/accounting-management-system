"""صف تماس و پیام‌های آماده وصول اقساط.

اولویت‌ها:
۰) وعده امروز یا وعده‌ای که گذشته و پرداخت نشده (بدقولی)
۱) قسط معوق
۲) سررسید نزدیک
وعده‌های آینده از صف امروز خارج و در تب «در انتظار وعده» نگه داشته می‌شوند.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from django.utils import timezone

from .jalali import format_jalali
from .models import AppSettings, Installment, InstallmentFollowUp, Sale
from .services import money
from .textnorm import normalize_text

PERSIAN_DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")


def fa_number(value) -> str:
    return str(value).translate(PERSIAN_DIGITS)


def normalize_wa_phone(phone: str) -> str:
    digits = "".join(char for char in normalize_text(phone) if char.isdigit())
    if digits.startswith("0098"):
        digits = digits[2:]
    if digits.startswith("98"):
        return digits
    if digits.startswith("0") and len(digits) == 11:
        return "98" + digits[1:]
    if digits.startswith("9") and len(digits) == 10:
        return "98" + digits
    return digits


def followup_message(row: dict, settings: AppSettings) -> str:
    customer = row["customer"].name
    amount = f"{row['remaining']:,.0f}".translate(PERSIAN_DIGITS)
    currency = settings.get_currency_display()
    sale = row["sale"]
    number = fa_number(row["installment"].number)
    sale_number = fa_number(sale.pk)
    due = format_jalali(row["installment"].due_date, "long")
    if row["priority"] == 0:
        promise = format_jalali(row["promise_date"], "long")
        body = (
            f"مبلغ {amount} {currency} از قسط {number} فاکتور #{sale_number} "
            f"قرار بود تا {promise} پرداخت شود، اما هنوز پرداخت نشده است."
        )
    elif row["priority"] == 1:
        body = (
            f"مبلغ {amount} {currency} از قسط {number} فاکتور #{sale_number} "
            f"با سررسید {due} پرداخت نشده و معوق شده است."
        )
    else:
        body = (
            f"یادآوری محترمانه: مبلغ {amount} {currency} از قسط {number} "
            f"فاکتور #{sale_number} در تاریخ {due} سررسید می‌شود."
        )
    text = (
        f"سلام {customer} عزیز،\n"
        f"{body}\n"
        "لطفاً در اولین فرصت نسبت به پرداخت اقدام فرمایید. اگر هماهنگی لازم است، پاسخ دهید.\n"
        f"با تشکر — {settings.store_name}"
    )
    if settings.store_phone:
        text += f"\n{settings.store_phone}"
    return text


def followup_queue(*, horizon_days: int | None = None, today: date | None = None) -> dict:
    settings = AppSettings.load()
    today = today or timezone.localdate()
    horizon = settings.followup_days if horizon_days is None else horizon_days
    horizon = max(0, min(int(horizon or 0), 30))
    installments = (
        Installment.objects.select_related("sale__customer", "sale")
        .exclude(sale__status=Sale.Status.RETURNED)
        .prefetch_related("allocations", "followups", "sale__items")
    )
    calls: list[dict] = []
    waiting: list[dict] = []
    for installment in installments:
        remaining = installment.remaining_amount
        if remaining <= 0:
            continue
        followups = list(installment.followups.all())
        last = followups[0] if followups else None
        active_promise = (
            last
            if last and last.result == InstallmentFollowUp.Result.PROMISED and last.promise_date
            else None
        )
        promise_date = active_promise.promise_date if active_promise else None
        if promise_date and promise_date > today:
            priority = 9
            days_late = 0
            days_until = (installment.due_date - today).days
            label = "در انتظار موعد وعده"
            sort_key = (promise_date, -float(remaining))
        elif promise_date and promise_date <= today:
            priority = 0
            days_late = (today - promise_date).days
            days_until = 0
            label = "وعده امروز" if promise_date == today else "وعده گذشته / بدقولی"
            sort_key = (promise_date, -float(remaining))
        elif installment.due_date < today:
            priority = 1
            days_late = (today - installment.due_date).days
            days_until = 0
            label = "معوق"
            sort_key = (-days_late, -float(remaining))
        elif installment.due_date <= today + timedelta(days=horizon):
            priority = 2
            days_late = 0
            days_until = (installment.due_date - today).days
            label = "نزدیک سررسید" if days_until else "سررسید امروز"
            sort_key = (installment.due_date, -float(remaining))
        else:
            continue

        row = {
            "installment": installment,
            "sale": installment.sale,
            "customer": installment.sale.customer,
            "remaining": money(remaining),
            "priority": priority,
            "priority_label": label,
            "days_late": days_late,
            "days_until": days_until,
            "promise_date": promise_date,
            "last_followup": last,
            "phone": installment.sale.customer.phone,
            "wa_phone": normalize_wa_phone(installment.sale.customer.phone),
        }
        row["message"] = followup_message(row, settings)
        if priority == 9:
            waiting.append((sort_key, row))
        else:
            calls.append((sort_key, row))
    calls.sort(key=lambda item: (item[1]["priority"], item[0]))
    waiting.sort(key=lambda item: item[0])
    return {
        "calls": [row for _key, row in calls],
        "waiting": [row for _key, row in waiting],
        "counts": {
            "calls": len(calls),
            "waiting": len(waiting),
            "promise": sum(1 for _key, row in calls if row["priority"] == 0),
            "overdue": sum(1 for _key, row in calls if row["priority"] == 1),
            "upcoming": sum(1 for _key, row in calls if row["priority"] == 2),
        },
        "horizon_days": horizon,
        "today": today,
        "settings": settings,
    }
