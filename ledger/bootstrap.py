"""داده‌های اولیه لازم برای اولین اجرا (بدون داده نمونه)."""

from __future__ import annotations

from .defaults import DEFAULT_OWNER_SELLER, DEFAULT_PARTNER_SELLER
from .models import AppSettings, MoneyAccount, Seller

# یک فروشنده «خودم» (نقش پیش‌فرض) و یک فروشنده همکار. نام‌ها با متغیرهای
# HESABDAR_OWNER_SELLER و HESABDAR_PARTNER_SELLER قابل تغییرند و نام واقعی
# کسب‌وکار در کد منتشر نمی‌شود.
SELLERS = (
    (DEFAULT_PARTNER_SELLER, False),
    (DEFAULT_OWNER_SELLER, True),
)

# نام‌های عمومی نسخه‌های قبلی؛ فقط برای یکسان‌سازی نصب‌های قدیمی.
RENAMES = {
    "خودم": DEFAULT_OWNER_SELLER,
    "جمعه": DEFAULT_OWNER_SELLER,
    "همکار": DEFAULT_PARTNER_SELLER,
}


def ensure_initial_data() -> None:
    AppSettings.load()
    MoneyAccount.load()
    _ensure_sellers()


def _ensure_sellers() -> None:
    existing = {seller.name: seller for seller in Seller.objects.all()}
    if not existing:
        for name, is_self in SELLERS:
            Seller.objects.create(name=name, is_self=is_self)
        return

    # نام‌های قدیمی روی همان رکورد تغییر می‌کنند تا فروش‌های قبلی سالم بمانند؛
    # اگر نام جدید از قبل هست، رکورد قدیمی غیرفعال می‌شود (داده حذف نمی‌شود).
    for old_name, new_name in RENAMES.items():
        seller = existing.get(old_name)
        if seller is None or old_name == new_name:
            continue
        duplicate = Seller.objects.filter(name=new_name).exclude(pk=seller.pk).first()
        if duplicate is not None:
            seller.active = False
            seller.is_self = False
            seller.save(update_fields=["active", "is_self"])
        else:
            seller.name = new_name
            seller.is_self = new_name == DEFAULT_OWNER_SELLER
            seller.active = True
            seller.save(update_fields=["name", "is_self", "active"])

    for name, is_self in SELLERS:
        if not Seller.objects.filter(name=name).exists():
            Seller.objects.create(name=name, is_self=is_self)
