from django.utils import timezone

from .jalali import format_jalali
from .models import AppSettings
from .services import commission_rate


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
        "self_rate": commission_rate(settings, True) if settings else None,
    }
