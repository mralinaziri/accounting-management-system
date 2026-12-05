"""پیش‌فرض‌های خنثی و قابل تغییر — هیچ نام یا اطلاعات شخصی در کد نیست.

هر مقدار فقط برای نصب تازه استفاده می‌شود و با متغیرهای محیطی قابل تغییر است؛
نام‌های واقعی کسب‌وکار و فروشنده‌ها را در تنظیمات برنامه وارد کنید.
"""

from __future__ import annotations

import os


def _text(name: str, default: str) -> str:
    value = (os.environ.get(name) or "").strip()
    return value or default


# فروشندهٔ «خودم» (کسی که برنامه برای خودش کار می‌کند) و فروشندهٔ همکار.
DEFAULT_OWNER_SELLER = _text("HESABDAR_OWNER_SELLER", "فروشندهٔ من")
DEFAULT_PARTNER_SELLER = _text("HESABDAR_PARTNER_SELLER", "همکار")

# حساب امانی مشترک: پول مشتری‌ها و انتقال‌های بعدی.
DEFAULT_TRUST_ACCOUNT = _text("HESABDAR_TRUST_ACCOUNT", "حساب امانی مشترک")

# مشخصات فروشگاه (در صفحهٔ تنظیمات قابل ویرایش است).
DEFAULT_STORE_NAME = _text("HESABDAR_STORE_NAME", "فروشگاه لوازم خانگی")
DEFAULT_STORE_PHONE = _text("HESABDAR_STORE_PHONE", "")
DEFAULT_STORE_ADDRESS = _text("HESABDAR_STORE_ADDRESS", "")
