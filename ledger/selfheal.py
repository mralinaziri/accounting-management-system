"""چت هوشمند عیب‌یاب و تعمیرکار خودکار (Self-Healing AI).

این ماژول وضعیت سلامت برنامه را فقط خواندنی جمع می‌کند و ابزارهای تعمیر
محدود و قابل‌ردیابی را اجرا می‌کند. هر تغییر تعمیری پیش از اجرا یک پشتیبان
ایمنی کامل می‌سازد و در تاریخچه تغییرات ثبت می‌شود.
"""

from __future__ import annotations

import copy
import json
import sqlite3
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.core.management import call_command
from django.db import connections
from django.db.migrations.executor import MigrationExecutor
from django.db.models import F, Sum
from django.utils import timezone

from . import ai, backup
from .models import AiProfile, AppSettings, Installment, Payment, Sale
from .services import audit


class SelfHealError(Exception):
    pass


ACTIONS = {
    "integrity_check": {
        "label": "بررسی سلامت دیتابیس",
        "hint": "PRAGMA integrity_check و بررسی کلیدهای خارجی را اجرا می‌کند.",
        "mutating": False,
    },
    "safety_backup": {
        "label": "بکاپ ایمنی فوری",
        "hint": "از دیتابیس و همه عکس‌ها یک نسخه کامل می‌سازد.",
        "mutating": False,
    },
    "run_migrations": {
        "label": "اجرای مهاجرت‌های جامانده",
        "hint": "مهاجرت‌های اعمال‌نشده را بعد از بکاپ ایمنی اجرا می‌کند.",
        "mutating": True,
    },
    "repair_backups": {
        "label": "رفع مشکل فایل‌های پشتیبان",
        "hint": "فایل‌های ناقص/خراب و فایل‌های موقت بازیابی را کنار می‌گذارد.",
        "mutating": True,
    },
    "cleanup_orphan_media": {
        "label": "پاک‌سازی عکس‌های یتیم",
        "hint": "فقط عکس‌هایی را حذف می‌کند که هیچ فروش، پرداخت یا صفحه‌ای به آن اشاره نمی‌کند.",
        "mutating": True,
    },
    "fix_installment_totals": {
        "label": "اصلاح جمع اقساط",
        "hint": "اختلاف جمع اقساط با مانده فروش را روی قسط آخر (بدون پرداخت) اصلاح می‌کند.",
        "mutating": True,
    },
    "fix_payment_allocations": {
        "label": "اصلاح تخصیص پرداخت‌ها",
        "hint": "تخصیص‌های بیشتر از مبلغ هر پرداخت را از جدیدترین قسط آزاد می‌کند.",
        "mutating": True,
    },
    "rebuild_settings": {
        "label": "بازسازی تنظیمات خراب",
        "hint": "اگر تنظیمات فروشگاه یا درصد پورسانت ناقص باشد، مقدار سالم را برمی‌گرداند.",
        "mutating": True,
    },
}


def available_actions() -> list[dict]:
    return [dict(spec, key=key) for key, spec in ACTIONS.items()]


def _masked_database_path(value) -> str:
    """مسیر کامل دیتابیس ماسک می‌شود؛ فقط نام فایل برای عیب‌یابی می‌ماند.

    جداکننده‌های ویندوز (`\\`) و یونیکس (`/`) هر دو پشتیبانی می‌شوند تا فقط نام
    فایل بماند، حتی اگر مسیر روی سیستم‌عامل دیگری خوانده شود.
    """
    text = str(value or "").strip()
    if not text:
        return ""
    name = text.replace("\\", "/").rsplit("/", 1)[-1]
    return f"<پوشه‌داده>/{name}"


def masked_snapshot(snapshot: dict) -> dict:
    """نسخهٔ ارسالی به AI: مسیر دیتابیس و نام مشتریان ماسک می‌شوند.

    تصویر اصلی برای نمایش در صفحه دست‌نخورده می‌ماند؛ فقط نسخهٔ ارسالی به
    سرویس هوش مصنوعی پاک‌سازی می‌شود تا مسیر کاربر و نام مشتری‌ها بیرون نرود.
    """
    clone = copy.deepcopy(snapshot or {})
    database = clone.get("database")
    if isinstance(database, dict) and database.get("path"):
        database["path"] = _masked_database_path(database["path"])
    accounts = clone.get("accounts")
    if isinstance(accounts, dict) and isinstance(accounts.get("mismatched"), list):
        masked_items = []
        for item in accounts["mismatched"]:
            if not isinstance(item, dict):
                masked_items.append(item)
                continue
            masked = dict(item)
            sale = item.get("sale")
            masked["customer"] = f"مشتری #{sale}" if sale else "مشتری"
            masked_items.append(masked)
        accounts["mismatched"] = masked_items
    return clone


def _db_path() -> Path:
    return Path(settings.DATABASES["default"]["NAME"])


def _media_root() -> Path:
    return Path(settings.MEDIA_ROOT)


def _pending_migrations() -> list[str]:
    try:
        connections.close_all()
        executor = MigrationExecutor(connections["default"])
        plan = executor.migration_plan(executor.loader.graph.leaf_nodes())
        return [f"{migration.app_label}.{migration.name}" for migration, backwards in plan if not backwards]
    except Exception as exc:  # noqa: BLE001 - گزارش باید همیشه برگردد
        return [f"خطا در خواندن مهاجرت‌ها: {exc}"]


def _database_status(full: bool = False) -> dict:
    path = _db_path()
    result = {
        "path": str(path),
        "exists": path.exists(),
        "size": path.stat().st_size if path.exists() else 0,
        "integrity": "",
        "foreign_key_issues": 0,
    }
    if not path.exists():
        result["integrity"] = "فایل دیتابیس پیدا نشد."
        return result
    try:
        conn = sqlite3.connect(path)
        try:
            pragma = "integrity_check" if full else "quick_check"
            row = conn.execute(f"PRAGMA {pragma}").fetchone()
            result["integrity"] = str(row[0]) if row else "بدون پاسخ"
            result["foreign_key_issues"] = len(conn.execute("PRAGMA foreign_key_check").fetchall())
        finally:
            conn.close()
    except sqlite3.Error as exc:
        result["integrity"] = f"خطای بررسی: {exc}"
    return result


def _backup_status() -> dict:
    try:
        status = backup.backup_status()
        items = backup.list_backups()
        pending = sorted(path.name for path in backup._backup_dir().glob(".pending-restore-*.zip"))
        return {
            "healthy": bool(status.get("healthy")),
            "message": status.get("message", ""),
            "latest": status.get("latest", {}).get("name") if status.get("latest") else None,
            "latest_at": status.get("latest", {}).get("created_at") if status.get("latest") else None,
            "count": len(items),
            "unhealthy": [item["name"] for item in items if not item.get("healthy")],
            "pending_restores": pending,
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "healthy": False,
            "message": f"وضعیت پشتیبان خوانده نشد: {exc}",
            "latest": None,
            "latest_at": None,
            "count": 0,
            "unhealthy": [],
            "pending_restores": [],
        }


def _media_status() -> dict:
    try:
        files = backup.media_files()
        orphans = backup.orphan_media()
        missing = backup.missing_media()
        return {
            "files": len(files),
            "orphans": len(orphans),
            "orphan_sample": [path.name for path in orphans[:10]],
            "missing": len(missing),
            "missing_sample": missing[:10],
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "files": 0,
            "orphans": 0,
            "orphan_sample": [],
            "missing": 0,
            "missing_sample": [],
            "error": f"بررسی عکس‌ها انجام نشد: {exc}",
        }


def _account_status() -> dict:
    mismatched: list[dict] = []
    missing_schedule: list[int] = []
    try:
        sales = (
            Sale.objects.filter(payment_type=Sale.PaymentType.INSTALLMENT)
            .exclude(status=Sale.Status.RETURNED)
            .prefetch_related("installments")
        )
        for sale in sales:
            installments = list(sale.installments.all())
            if not installments:
                missing_schedule.append(sale.pk)
                continue
            total = sum((item.amount for item in installments), Decimal("0.00"))
            expected = (sale.total_amount - sale.down_payment).quantize(Decimal("0.01"))
            if total.quantize(Decimal("0.01")) != expected:
                mismatched.append(
                    {
                        "sale": sale.pk,
                        "customer": sale.customer.name,
                        "sum": str(total),
                        "expected": str(expected),
                    }
                )
        over_allocated = (
            Payment.objects.filter(is_void=False)
            .annotate(allocated=Sum("allocations__amount"))
            .filter(allocated__gt=F("amount"))
            .count()
        )
        over_installments = (
            Installment.objects.annotate(paid=Sum("allocations__amount"))
            .filter(paid__gt=F("amount"))
            .count()
        )
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"بررسی حساب‌ها انجام نشد: {exc}"}
    return {
        "ok": not (mismatched or missing_schedule or over_allocated or over_installments),
        "mismatched": mismatched[:10],
        "missing_schedule": missing_schedule[:10],
        "over_allocated_payments": over_allocated,
        "over_paid_installments": over_installments,
    }


def _settings_status() -> dict:
    try:
        obj = AppSettings.load()
        problems = []
        if obj.commission_normal is None or obj.commission_self is None:
            problems.append("درصد پورسانت خالی است.")
        if (obj.store_name or "").strip() == "":
            problems.append("نام فروشگاه خالی است.")
        return {
            "ok": not problems,
            "problems": problems,
            "confirmed": bool(obj.commission_mode_confirmed),
            "mode": obj.get_commission_mode_display(),
        }
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "problems": [f"تنظیمات خوانده نشد: {exc}"]}


def _ai_status() -> dict:
    try:
        profile = AiProfile.objects.filter(active=True).first() or AiProfile.objects.first()
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"پروفایل AI خوانده نشد: {exc}"}
    if not profile:
        return {"ok": False, "name": "", "model": "", "vision_model": "", "masked_key": ""}
    return {
        "ok": bool((profile.api_key or "").strip()),
        "name": profile.name,
        "base_url": profile.base_url,
        "model": profile.model,
        "vision_model": profile.vision_model_name,
        "masked_key": profile.masked_key,
    }


def _log_tail() -> str:
    path = Path(settings.DATA_DIR) / "hesabdar.log"
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return ""
    keywords = ("Traceback", "Error", "error", "FATAL", "Exception", "خطا", "نشد")
    interesting = [line for line in lines if any(word in line for word in keywords)]
    return "\n".join(interesting[-30:])


def health_snapshot(*, full_integrity: bool = False) -> dict:
    """گزارش کامل و فقط خواندنی؛ هر بخش مستقل خطا می‌دهد تا صفحه از کار نیفتد."""
    database = _database_status(full=full_integrity)
    migrations = _pending_migrations()
    backups = _backup_status()
    media = _media_status()
    accounts = _account_status()
    settings_status = _settings_status()
    ai_status = _ai_status()
    issues: list[dict] = []
    if not database["exists"]:
        issues.append({"kind": "database", "title": "دیتابیس پیدا نشد", "detail": database["path"]})
    elif database["integrity"] != "ok":
        issues.append({"kind": "database", "title": "سلامت دیتابیس", "detail": database["integrity"]})
    if database["foreign_key_issues"]:
        issues.append(
            {
                "kind": "database",
                "title": "کلید خارجی نامعتبر",
                "detail": f"{database['foreign_key_issues']} مشکل کلید خارجی",
            }
        )
    if migrations:
        issues.append(
            {"kind": "migrations", "title": "مهاجرت جامانده", "detail": "، ".join(migrations[:5])}
        )
    if not backups["healthy"]:
        issues.append({"kind": "backup", "title": "پشتیبان", "detail": backups["message"]})
    if backups["unhealthy"]:
        issues.append(
            {
                "kind": "backup",
                "title": "فایل پشتیبان ناسالم",
                "detail": "، ".join(backups["unhealthy"][:5]),
            }
        )
    if backups["pending_restores"]:
        issues.append(
            {
                "kind": "backup",
                "title": "فایل بازیابی باقی‌مانده",
                "detail": "، ".join(backups["pending_restores"][:5]),
            }
        )
    if media["orphans"]:
        issues.append(
            {
                "kind": "media",
                "title": "عکس یتیم",
                "detail": f"{media['orphans']} فایل بدون ارجاع در دیتابیس",
            }
        )
    if media["missing"]:
        issues.append(
            {
                "kind": "media",
                "title": "عکس گم‌شده",
                "detail": f"{media['missing']} عکس در دیتابیس هست ولی فایل آن پیدا نشد",
            }
        )
    if not accounts.get("ok"):
        if accounts.get("mismatched"):
            issues.append(
                {
                    "kind": "accounts",
                    "title": "ناسازگاری جمع اقساط",
                    "detail": f"{len(accounts['mismatched'])} فروش",
                }
            )
        if accounts.get("missing_schedule"):
            issues.append(
                {
                    "kind": "accounts",
                    "title": "فروش اقساطی بدون جدول",
                    "detail": f"{len(accounts['missing_schedule'])} فروش",
                }
            )
        if accounts.get("over_allocated_payments"):
            issues.append(
                {
                    "kind": "accounts",
                    "title": "تخصیص بیشتر از پرداخت",
                    "detail": f"{accounts['over_allocated_payments']} پرداخت",
                }
            )
        if accounts.get("over_paid_installments"):
            issues.append(
                {
                    "kind": "accounts",
                    "title": "پرداخت بیشتر از قسط",
                    "detail": f"{accounts['over_paid_installments']} قسط",
                }
            )
        if accounts.get("error"):
            issues.append({"kind": "accounts", "title": "بررسی حساب‌ها", "detail": accounts["error"]})
    if settings_status.get("problems"):
        issues.append(
            {
                "kind": "settings",
                "title": "تنظیمات ناقص",
                "detail": "، ".join(settings_status["problems"]),
            }
        )
    if not ai_status.get("ok"):
        issues.append(
            {
                "kind": "ai",
                "title": "هوش مصنوعی",
                "detail": "کلید API تنظیم نشده است؛ چت عیب‌یاب کار نمی‌کند.",
            }
        )
    return {
        "ok": not issues,
        "generated_at": str(timezone.localtime()),
        "database": database,
        "migrations": migrations,
        "backups": backups,
        "media": media,
        "accounts": accounts,
        "settings": settings_status,
        "ai": ai_status,
        "log": _log_tail(),
        "issues": issues,
    }


def apply_pending_migrations() -> list[str]:
    """اجرای مهاجرت‌های جامانده با بستن اتصال‌ها؛ برای بازیابی هم استفاده می‌شود."""
    connections.close_all()
    executor = MigrationExecutor(connections["default"])
    plan = executor.migration_plan(executor.loader.graph.leaf_nodes())
    names = [
        f"{migration.app_label}.{migration.name}"
        for migration, backwards in plan
        if not backwards
    ]
    if names:
        call_command("migrate", interactive=False, verbosity=0)
        from .bootstrap import ensure_initial_data

        ensure_initial_data()
    return names


def _fix_installment_totals() -> dict:
    changed: list[int] = []
    skipped: list[int] = []
    sales = (
        Sale.objects.filter(payment_type=Sale.PaymentType.INSTALLMENT)
        .exclude(status=Sale.Status.RETURNED)
        .prefetch_related("installments")
    )
    for sale in sales:
        installments = list(sale.installments.order_by("number"))
        if not installments:
            continue  # جدول ناقص را خودکار نمی‌سازیم؛ در گزارش می‌آید.
        total = sum((item.amount for item in installments), Decimal("0.00"))
        expected = (sale.total_amount - sale.down_payment).quantize(Decimal("0.01"))
        difference = (expected - total).quantize(Decimal("0.01"))
        if difference == 0:
            continue
        last = installments[-1]
        new_amount = (last.amount + difference).quantize(Decimal("0.01"))
        if new_amount < 0 or new_amount < last.paid_amount:
            skipped.append(sale.pk)
            continue
        last.amount = new_amount
        last.save(update_fields=["amount", "updated_at"])
        changed.append(sale.pk)
    return {"changed": changed, "skipped": skipped}


def _fix_payment_allocations() -> dict:
    released: list[int] = []
    payments = (
        Payment.objects.filter(is_void=False)
        .annotate(allocated=Sum("allocations__amount"))
        .filter(allocated__gt=F("amount"))
    )
    for payment in payments:
        excess = payment.allocated - payment.amount
        for allocation in payment.allocations.order_by("-created_at", "-pk"):
            if excess <= 0:
                break
            if allocation.amount <= excess:
                excess -= allocation.amount
                allocation.delete()
            else:
                allocation.amount = allocation.amount - excess
                allocation.save(update_fields=["amount", "updated_at"])
                excess = Decimal("0.00")
        released.append(payment.pk)
    return {"released": released}


def _rebuild_settings() -> dict:
    obj = AppSettings.load()
    changed = []
    if (obj.store_name or "").strip() == "":
        obj.store_name = "فروشگاه لوازم خانگی"
        changed.append("store_name")
    if obj.commission_normal is None:
        obj.commission_normal = Decimal("1.00")
        changed.append("commission_normal")
    if obj.commission_self is None:
        obj.commission_self = Decimal("3.00")
        changed.append("commission_self")
    if changed:
        obj.save()
    return {"changed": changed}


def run_action(name: str) -> dict:
    """اجرای یک ابزار تعمیر مجاز؛ تغییرات همیشه پشتیبان ایمنی و تاریخچه دارند."""
    spec = ACTIONS.get(name)
    if not spec:
        raise SelfHealError("ابزار تعمیر شناخته‌شده نیست.")
    safety = None
    if spec["mutating"]:
        info = backup.create_backup("pre-heal")
        safety = info["name"]
    if name == "integrity_check":
        database = _database_status(full=True)
        summary = (
            f"integrity_check: {database['integrity']} — "
            f"مشکل کلید خارجی: {database['foreign_key_issues']}"
        )
    elif name == "safety_backup":
        info = backup.create_backup("manual")
        safety = info["name"]
        summary = f"پشتیبان ایمنی ساخته شد: {info['name']}"
    elif name == "run_migrations":
        applied = apply_pending_migrations()
        summary = "، ".join(applied) if applied else "مهاجرت جامانده‌ای نبود."
    elif name == "repair_backups":
        result = backup.repair_backup_files()
        summary = (
            f"{result['parked']} فایل خراب کنار گذاشته شد، "
            f"{result['removed_pending']} فایل موقت بازیابی پاک شد."
        )
    elif name == "cleanup_orphan_media":
        result = backup.cleanup_orphan_media()
        summary = f"{result['removed']} عکس یتیم پاک شد."
    elif name == "fix_installment_totals":
        result = _fix_installment_totals()
        summary = (
            f"{len(result['changed'])} فروش اصلاح شد"
            + (f"؛ {len(result['skipped'])} فروش به دلیل پرداخت دست نخورد." if result["skipped"] else ".")
        )
    elif name == "fix_payment_allocations":
        result = _fix_payment_allocations()
        summary = f"{len(result['released'])} پرداخت متعادل شد."
    else:  # rebuild_settings
        result = _rebuild_settings()
        summary = (
            "تنظیمات بازسازی شد: " + "، ".join(result["changed"])
            if result["changed"]
            else "تنظیمات سالم بود و تغییری لازم نبود."
        )
    audit(
        "selfheal",
        "",
        name,
        before={},
        after={"summary": summary, "safety_backup": safety},
    )
    return {"action": name, "label": spec["label"], "summary": summary, "safety_backup": safety}


def _system_prompt(profile: AiProfile, snapshot: dict) -> str:
    tools = "\n".join(
        f"- {key}: {spec['label']} — {spec['hint']}" for key, spec in ACTIONS.items()
    )
    extra = (profile.extra_prompt or "").strip()
    base = (
        "تو «عیب‌یاب و پشتیبان» داخل برنامه حساب‌درای شخصی هستی. کاربر مشکل برنامه "
        "(خطا، بازیابی، مهاجرت، اقساط، پشتیبان، عکس یا تنظیمات) را می‌گوید و تو با "
        "توجه به وضعیت سلامت زیر، علت را توضیح می‌دهی و ابزار تعمیر مناسب را پیشنهاد می‌دهی. "
        "فقط JSON معتبر با کلیدهای reply (متن فارسی، کوتاه و روشن) و actions (آرایه‌ای از "
        "نام ابزارهای مجاز) برگردان. اگر اطلاعات کافی نیست، در reply سؤال روشن بپرس و actions را خالی بگذار. "
        "هیچ مبلغ، درصد یا محاسبه مالی انجام نده و هیچ تغییری را خودت ادعا نکن؛ اجرای ابزار را "
        "خود برنامه با تأیید کاربر و پشتیبان ایمنی انجام می‌دهد. کلید API یا شماره کارت را تکرار نکن. "
        "اگر مشکل مالی/حسابداری نیاز به بررسی دستی دارد، صریح بگو."
    )
    if extra:
        base += f"\nدستورالعمل اختصاصی کاربر: {extra}"
    return (
        f"{base}\nابزارهای مجاز:\n{tools}\n"
        "وضعیت سلامت فعلی (JSON):\n"
        f"{json.dumps(masked_snapshot(snapshot), ensure_ascii=False, default=str)}"
    )


def chat(profile: AiProfile, message: str, history: list[dict] | None = None) -> dict:
    if not profile or not (profile.api_key or "").strip():
        raise ai.AIError("کلید API تنظیم نشده است؛ ابتدا در تنظیمات AI آن را وارد کنید.")
    snapshot = health_snapshot()
    messages = [{"role": "system", "content": _system_prompt(profile, snapshot)}]
    for entry in (history or [])[-12:]:
        role = entry.get("role")
        content = (entry.get("content") or "").strip()
        if role in {"user", "assistant"} and content:
            messages.append({"role": role, "content": content})
    messages.append({"role": "user", "content": message})
    result = ai.chat(profile, messages, model=profile.model)
    parsed = ai.parse_json(result.text)
    if not isinstance(parsed, dict):
        raise ai.AIError("پاسخ عیب‌یاب ساختار معتبر نداشت؛ دوباره تلاش کنید.")
    reply = str(parsed.get("reply") or "").strip()
    if not reply:
        raise ai.AIError("پاسخ عیب‌یاب متنی نداشت؛ دوباره تلاش کنید.")
    actions = [
        name
        for name in parsed.get("actions") or []
        if isinstance(name, str) and name in ACTIONS
    ]
    return {"reply": reply, "actions": actions, "snapshot": snapshot}
