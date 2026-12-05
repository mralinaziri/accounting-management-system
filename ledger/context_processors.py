from django.utils import timezone

from .jalali import format_jalali
from .models import AppSettings, MoneyAccount
from .services import commission_rate, self_friday_rate


def _trust_account_name() -> str:
    try:
        return MoneyAccount.load().name
    except Exception:
        return ""


def app_context(request):
    try:
        settings = AppSettings.load()
    except Exception:
        settings = None
    return {
        "app_settings": settings,
        "currency_label": settings.get_currency_display() if settings else "تومان",
        "today_label": format_jalali(timezone.localdate(), "long"),
        "other_rate": commission_rate(settings, False) if settings else None,
        "self_rate": self_friday_rate(settings) if settings else None,
        # نام حساب امانی از تنظیمات/داده خوانده می‌شود، نه از نام شخصی در کد.
        "trust_account_name": _trust_account_name(),
    }
