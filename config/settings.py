from pathlib import Path
import os
import secrets

BASE_DIR = Path(__file__).resolve().parent.parent
# در نسخه دسکتاپ، داده‌ها در پوشه کاربر ذخیره می‌شوند تا با به‌روزرسانی برنامه پاک نشوند.
DATA_DIR = Path(os.environ.get("HESABDAR_DATA_DIR") or (BASE_DIR / "data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)
(DATA_DIR / "media").mkdir(parents=True, exist_ok=True)


def _secret_key() -> str:
    """کلید امضای نشست‌ها: از متغیر محیطی، وگرنه کلید تصادفی ماندگار در پوشه داده.

    هیچ کلید ثابتی در مخزن نیست؛ هر نصب کلید خودش را می‌سازد.
    """
    configured = (os.environ.get("HESABDAR_SECRET_KEY") or "").strip()
    if configured:
        return configured
    path = DATA_DIR / "secret_key.txt"
    try:
        stored = path.read_text(encoding="utf-8").strip()
        if len(stored) >= 40:
            return stored
    except OSError:
        pass
    generated = secrets.token_urlsafe(50)
    try:
        path.write_text(generated, encoding="utf-8")
    except OSError:
        # اگر پوشه داده فقط‌خواندنی بود، کلید فقط برای همین اجرا معتبر است.
        pass
    return generated


SECRET_KEY = _secret_key()
# پیش‌فرض برای اجرای محلی امن است؛ برای توسعه HESABDAR_DEBUG=1 بگذارید.
DEBUG = os.environ.get("HESABDAR_DEBUG", "0") == "1"
# در نسخه دسکتاپ، خروجی‌ها مستقیماً در پوشه Downloads ذخیره می‌شوند (WebView2 دیالوگ دانلود ندارد).
DESKTOP_MODE = os.environ.get("HESABDAR_DESKTOP") == "1"
ALLOWED_HOSTS = ["127.0.0.1", "localhost", "testserver"]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.humanize",
    "ledger",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.locale.LocaleMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "ledger.context_processors.app_context",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": DATA_DIR / "hesabdar.sqlite3",
        "OPTIONS": {"timeout": 30},
    }
}

AUTH_PASSWORD_VALIDATORS = []
LANGUAGE_CODE = "fa-ir"
TIME_ZONE = "Asia/Tehran"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = DATA_DIR / "staticfiles"
MEDIA_URL = "media/"
MEDIA_ROOT = DATA_DIR / "media"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
FILE_UPLOAD_MAX_MEMORY_SIZE = 20 * 1024 * 1024
DATA_UPLOAD_MAX_MEMORY_SIZE = 40 * 1024 * 1024

AI_DEFAULT_TIMEOUT = int(os.environ.get("HESABDAR_AI_TIMEOUT", "55"))
AI_QUICK_TIMEOUT = int(os.environ.get("HESABDAR_AI_QUICK_TIMEOUT", "90"))
AI_MAX_IMAGE_SIDE = 1600
MAX_BACKUP_KEEP = 7
