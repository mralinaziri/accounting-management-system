import os

from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", include("ledger.urls")),
]

# در نسخه دسکتاپ (بدون DEBUG) هم عکس‌های رسید و دفتر باید نمایش داده شوند.
if settings.DEBUG or os.environ.get("HESABDAR_SERVE_MEDIA") == "1":
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
