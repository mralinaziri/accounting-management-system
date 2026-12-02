"""داده‌های اولیه لازم برای اولین اجرا (بدون داده نمونه)."""

from __future__ import annotations

from .models import AppSettings, Seller


def ensure_initial_data() -> None:
    AppSettings.load()
    if not Seller.objects.exists():
        Seller.objects.create(name="خودم", is_self=True)
        Seller.objects.create(name="همکار", is_self=False)
