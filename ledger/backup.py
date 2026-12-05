from __future__ import annotations

import io
import json
import os
import shutil
import sqlite3
import tempfile
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

from django.conf import settings
from django.db import connections
from django.utils import timezone

from .services import LedgerError

AUTO_KEEP = 14
REASON_LABELS = {
    "auto": "خودکار روزانه",
    "manual": "دستی",
    "pre-update": "قبل از به‌روزرسانی",
    "pre-restore": "قبل از بازیابی",
    "pre-heal": "قبل از تعمیر خودکار",
}
VALID_REASONS = set(REASON_LABELS)
META_NAME = "backup-meta.json"


def _backup_dir() -> Path:
    path = Path(settings.DATA_DIR) / "backups"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _db_path() -> Path:
    return Path(settings.DATABASES["default"]["NAME"])


def _media_root() -> Path:
    return Path(settings.MEDIA_ROOT)


def _iter_media() -> list[Path]:
    root = _media_root()
    if not root.exists():
        return []
    return [path for path in root.rglob("*") if path.is_file()]


def media_files() -> list[Path]:
    """همه فایل‌های واقعی پوشه عکس‌ها."""
    return _iter_media()


def media_references() -> set[str]:
    """مسیر همه عکس‌هایی که دیتابیس به آن‌ها اشاره می‌کند (نسبت به MEDIA_ROOT)."""
    from .models import ImportPage, Payment, Sale

    references: set[str] = set()
    sources = (
        Sale.objects.exclude(attachment="").values_list("attachment", flat=True),
        Payment.objects.exclude(receipt="").values_list("receipt", flat=True),
        ImportPage.objects.values_list("image", flat=True),
    )
    for names in sources:
        for name in names:
            if name:
                references.add(str(name).replace("\\", "/").lstrip("/"))
    return references


def orphan_media() -> list[Path]:
    """عکس‌هایی که هیچ رکوردی در دیتابیس به آن‌ها اشاره نمی‌کند."""
    root = _media_root()
    references = media_references()
    orphans = []
    for path in _iter_media():
        try:
            relative = path.relative_to(root).as_posix()
        except ValueError:
            continue
        if relative not in references:
            orphans.append(path)
    return orphans


def missing_media() -> list[str]:
    """عکس‌هایی که در دیتابیس ثبت شده‌اند ولی فایل‌شان روی دیسک نیست."""
    root = _media_root()
    return sorted(
        name for name in media_references() if not (root / name).is_file()
    )


def cleanup_orphan_media() -> dict:
    """حذف فقط عکس‌های یتیم؛ عکس‌های ارجاع‌دار دست نمی‌خورند."""
    root = _media_root()
    removed: list[str] = []
    for path in orphan_media():
        try:
            path.unlink()
            removed.append(path.name)
        except OSError:
            continue
    if root.exists():
        for directory in sorted(root.rglob("*"), key=lambda item: len(item.parts), reverse=True):
            if directory.is_dir():
                try:
                    directory.rmdir()
                except OSError:
                    pass
    return {"removed": len(removed), "files": removed[:20]}


def cleanup_pending_restores(max_age_hours: int = 6) -> int:
    """پاک‌سازی فایل‌های موقت بازیابی که رها شده‌اند."""
    cutoff = timezone.now() - timedelta(hours=max_age_hours)
    removed = 0
    for path in _backup_dir().glob(".pending-restore-*.zip"):
        try:
            modified = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.get_current_timezone())
            if modified < cutoff:
                path.unlink(missing_ok=True)
                removed += 1
        except OSError:
            continue
    for path in _backup_dir().glob("*.zip.tmp"):
        try:
            path.unlink(missing_ok=True)
            removed += 1
        except OSError:
            pass
    return removed


def repair_backup_files() -> dict:
    """کنار گذاشتن فایل‌های پشتیبان خراب و پاک‌سازی فایل‌های موقت."""
    parked = 0
    for item in list_backups():
        if item.get("healthy"):
            continue
        path = Path(item["path"])
        try:
            os.replace(path, path.with_suffix(path.suffix + ".broken"))
            parked += 1
        except OSError:
            continue
    removed_pending = cleanup_pending_restores(max_age_hours=6)
    return {"parked": parked, "removed_pending": removed_pending}


def _timestamp() -> str:
    # Microseconds avoid collisions when a backup is triggered twice in one second.
    return timezone.localtime().strftime("%Y%m%d-%H%M%S-%f")


def _safe_member(name: str) -> bool:
    if not name or name.startswith("/") or "\\" in name:
        return False
    parts = Path(name).parts
    return ".." not in parts


def _integrity_ok(db_file: Path) -> bool:
    try:
        conn = sqlite3.connect(db_file)
        try:
            row = conn.execute("PRAGMA integrity_check").fetchone()
        finally:
            conn.close()
        return bool(row and row[0] == "ok")
    except sqlite3.Error:
        return False


def _zip_payload(include_ai_key: bool = False, reason: str = "manual") -> bytes:
    """SQLite backup API + media in one archive; never copies a live DB file raw."""
    db_path = _db_path()
    if not db_path.exists():
        raise LedgerError("دیتابیس برای پشتیبان‌گیری پیدا نشد.")
    buffer = io.BytesIO()
    with tempfile.TemporaryDirectory() as temp:
        temp_path = Path(temp) / "db.sqlite3"
        source = sqlite3.connect(db_path)
        target = sqlite3.connect(temp_path)
        try:
            source.backup(target)
            target.commit()
        finally:
            target.close()
            source.close()
        if not _integrity_ok(temp_path):
            raise LedgerError("دیتابیس موقت پشتیبان سالم نیست؛ فایل ساخته نشد.")

        if not include_ai_key:
            conn = sqlite3.connect(temp_path)
            try:
                # A brand-new database may not have these tables yet.
                for statement in (
                    "UPDATE ledger_aiprofile SET api_key = ''",
                    "UPDATE ledger_appsettings SET rubika_token = ''",
                    "UPDATE ledger_appsettings SET telegram_token = ''",
                    "UPDATE ledger_appsettings SET bale_token = ''",
                ):
                    try:
                        conn.execute(statement)
                        conn.commit()
                    except sqlite3.OperationalError:
                        pass
            finally:
                conn.close()

        media_files = _iter_media()
        meta = {
            "created_at": timezone.now().isoformat(),
            "reason": reason if reason in VALID_REASONS else "manual",
            "include_ai_key": include_ai_key,
            "media_files": len(media_files),
            "db_bytes": temp_path.stat().st_size,
            "format": 2,
        }
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.write(temp_path, "db.sqlite3")
            for path in media_files:
                archive.write(path, f"media/{path.relative_to(_media_root()).as_posix()}")
            archive.writestr(META_NAME, json.dumps(meta, ensure_ascii=False, indent=2))
            archive.writestr(
                "BACKUP-README.txt",
                "پشتیبان حساب‌درای شخصی\n"
                f"تاریخ ساخت: {timezone.localtime():%Y-%m-%d %H:%M}\n"
                f"دلیل: {REASON_LABELS.get(meta['reason'], meta['reason'])}\n"
                f"کلید هوش مصنوعی و توکن روبیکا: {'حذف نشده' if include_ai_key else 'حذف شده'}\n"
                "این فایل با SQLite Online Backup API ساخته شده است.\n",
            )
    return buffer.getvalue()


def _validate_bytes(payload: bytes) -> dict:
    if not payload:
        raise LedgerError("فایل پشتیبان خالی است.")
    with tempfile.TemporaryDirectory() as temp:
        archive_path = Path(temp) / "backup.zip"
        archive_path.write_bytes(payload)
        result = validate_backup_archive(archive_path)
    return result


def build_backup(include_ai_key: bool = True) -> bytes:
    """Compatibility API: build a valid ZIP in memory."""
    payload = _zip_payload(include_ai_key=include_ai_key, reason="manual")
    _validate_bytes(payload)
    return payload


def validate_backup_archive(source) -> dict:
    """Validate archive traversal, DB integrity and required files, without restoring."""
    try:
        with zipfile.ZipFile(source) as archive:
            names = archive.namelist()
            for name in names:
                if not _safe_member(name):
                    raise LedgerError("فایل پشتیبان مسیر ناامن دارد و پذیرفته نشد.")
            if "db.sqlite3" not in names:
                raise LedgerError("فایل پشتیبان دیتابیس db.sqlite3 را ندارد.")
            bad = archive.testzip()
            if bad:
                raise LedgerError(f"فایل پشتیبان خراب است: {bad}")
            meta = {}
            if META_NAME in names:
                try:
                    meta = json.loads(archive.read(META_NAME).decode("utf-8"))
                except (ValueError, UnicodeDecodeError):
                    meta = {}
            with tempfile.TemporaryDirectory() as temp:
                archive.extract("db.sqlite3", temp)
                db_file = Path(temp) / "db.sqlite3"
                if not _integrity_ok(db_file):
                    raise LedgerError("PRAGMA integrity_check دیتابیس داخل پشتیبان را سالم اعلام نکرد.")
                return {
                    "db_bytes": db_file.stat().st_size,
                    "media_files": sum(
                        1 for name in names if name.startswith("media/") and not name.endswith("/")
                    ),
                    "created_at": meta.get("created_at"),
                    "reason": meta.get("reason", "external"),
                    "include_ai_key": bool(meta.get("include_ai_key", False)),
                    "healthy": True,
                }
    except zipfile.BadZipFile as exc:
        raise LedgerError("فایل انتخاب‌شده یک ZIP معتبر نیست.") from exc
    except OSError as exc:
        raise LedgerError(f"خواندن فایل پشتیبان ممکن نشد: {exc}") from exc


def backup_info(path: Path) -> dict:
    try:
        stat = path.stat()
    except OSError:
        return {}
    meta = {}
    healthy = False
    try:
        with zipfile.ZipFile(path) as archive:
            if META_NAME in archive.namelist():
                meta = json.loads(archive.read(META_NAME).decode("utf-8"))
            healthy = "db.sqlite3" in archive.namelist() and archive.testzip() is None
    except (OSError, zipfile.BadZipFile, ValueError, UnicodeDecodeError):
        healthy = False
    created = datetime.fromtimestamp(stat.st_mtime, tz=timezone.get_current_timezone())
    return {
        "name": path.name,
        "path": str(path),
        "size": stat.st_size,
        "created_at": created,
        "reason": meta.get("reason", "manual"),
        "reason_label": REASON_LABELS.get(meta.get("reason", "manual"), "پشتیبان"),
        "media_files": int(meta.get("media_files", 0) or 0),
        "healthy": healthy,
    }


def list_backups(reason: str | None = None) -> list[dict]:
    result: list[dict] = []
    for path in sorted(_backup_dir().glob("hesabdar-backup-*.zip"), key=lambda p: p.stat().st_mtime, reverse=True):
        info = backup_info(path)
        if not info:
            continue
        if reason and info["reason"] != reason:
            continue
        result.append(info)
    return result


def latest_backup() -> dict | None:
    items = list_backups()
    return items[0] if items else None


def backup_status(max_age_days: int = 2) -> dict:
    latest = latest_backup()
    if not latest:
        return {
            "latest": None,
            "healthy": False,
            "warning": True,
            "message": "هنوز هیچ پشتیبان سالمی ساخته نشده است.",
        }
    age = timezone.now() - latest["created_at"]
    healthy = bool(latest["healthy"] and age <= timedelta(days=max_age_days))
    if not latest["healthy"]:
        message = "آخرین فایل پشتیبان سالم نیست؛ لطفاً فوراً پشتیبان جدید بگیرید."
    elif age > timedelta(days=max_age_days):
        message = f"آخرین پشتیبان {age.days} روز پیش ساخته شده است."
    else:
        message = "آخرین پشتیبان سالم و به‌روز است."
    return {
        "latest": latest,
        "healthy": healthy,
        "warning": not healthy,
        "message": message,
    }


def _cleanup_auto_backups() -> int:
    autos = [item for item in list_backups(reason="auto") if item.get("created_at")]
    removed = 0
    for item in autos[AUTO_KEEP:]:
        try:
            Path(item["path"]).unlink()
            removed += 1
        except OSError:
            pass
    return removed


def create_backup(
    reason: str = "manual",
    *,
    include_ai_key: bool = False,
) -> dict:
    """Create, validate and retain a full backup; returns its metadata."""
    reason = reason if reason in VALID_REASONS else "manual"
    target = _backup_dir() / f"hesabdar-backup-{_timestamp()}-{reason}.zip"
    payload = _zip_payload(include_ai_key=include_ai_key, reason=reason)
    _validate_bytes(payload)
    temporary = target.with_suffix(".zip.tmp")
    try:
        temporary.write_bytes(payload)
        os.replace(temporary, target)
    finally:
        if temporary.exists():
            temporary.unlink(missing_ok=True)
    _cleanup_auto_backups()
    info = backup_info(target)
    if not info.get("healthy"):
        raise LedgerError("پشتیبان ساخته شد ولی بررسی سلامت آن ناموفق بود.")
    return info


def ensure_daily_backup() -> dict | None:
    """At most one automatic backup per local calendar day."""
    today = timezone.localdate()
    for item in list_backups(reason="auto"):
        if item["created_at"].date() == today and item["healthy"]:
            return None
    return create_backup("auto")


def _pending_path(token: str) -> Path:
    if not token or any(char not in "0123456789abcdef" for char in token):
        raise LedgerError("شناسه بازیابی معتبر نیست.")
    return _backup_dir() / f".pending-restore-{token}.zip"


def save_pending_restore(uploaded_file) -> tuple[str, dict]:
    token = os.urandom(16).hex()
    path = _pending_path(token)
    payload = uploaded_file.read()
    summary = _validate_bytes(payload)
    path.write_bytes(payload)
    return token, summary


def clear_pending_restore(token: str | None) -> None:
    if not token:
        return
    try:
        _pending_path(token).unlink(missing_ok=True)
    except LedgerError:
        pass


def _safety_snapshot() -> Path:
    """A consistent pre-restore SQLite copy, even if the current DB was broken."""
    db_path = _db_path()
    target_path = Path(settings.DATA_DIR) / f"before-restore-{_timestamp()}.sqlite3"
    try:
        source = sqlite3.connect(db_path)
        target = sqlite3.connect(target_path)
        try:
            source.backup(target)
            target.commit()
        finally:
            target.close()
            source.close()
    except Exception:
        try:
            shutil.copy2(db_path, target_path)
        except OSError:
            pass
    return target_path


def apply_pending_restore(token: str) -> dict:
    path = _pending_path(token)
    if not path.exists():
        raise LedgerError("فایل بازیابی منقضی شده است؛ دوباره آپلود کنید.")
    try:
        summary = validate_backup_archive(path)
        # Mandatory snapshots before touching the live database.
        safety = None
        safety_error = None
        try:
            safety = create_backup("pre-restore")
        except Exception as exc:  # a broken current DB can still be restored from a valid archive
            safety_error = exc
        _safety_snapshot()
        db_path = _db_path()
        media_root = _media_root()
        with tempfile.TemporaryDirectory() as temp:
            temp_root = Path(temp)
            with zipfile.ZipFile(path) as archive:
                for name in archive.namelist():
                    if not _safe_member(name):
                        raise LedgerError("فایل پشتیبان مسیر ناامن دارد.")
                archive.extractall(temp_root)
            restored_db = temp_root / "db.sqlite3"
            if not _integrity_ok(restored_db):
                raise LedgerError("دیتابیس داخل پشتیبان سالم نیست.")
            connections.close_all()
            for suffix in ("-wal", "-shm"):
                Path(str(db_path) + suffix).unlink(missing_ok=True)
            source = sqlite3.connect(restored_db)
            try:
                target = sqlite3.connect(db_path)
                try:
                    source.backup(target)
                    target.commit()
                except sqlite3.DatabaseError:
                    # An invalid current file must not block restoring a valid archive.
                    target.close()
                    for suffix in ("", "-wal", "-shm"):
                        Path(str(db_path) + suffix).unlink(missing_ok=True)
                    target = sqlite3.connect(db_path)
                    try:
                        source.backup(target)
                        target.commit()
                    finally:
                        target.close()
                else:
                    target.close()
            finally:
                source.close()
            restored_media = temp_root / "media"
            # پوشه عکس‌ها کامل جایگزین می‌شود تا عکس‌های دیتابیس قبلی
            # به‌عنوان فایل یتیم باقی نمانند. (بکاپ ایمنی همه را دارد.)
            shutil.rmtree(media_root, ignore_errors=True)
            media_root.mkdir(parents=True, exist_ok=True)
            if restored_media.exists():
                shutil.copytree(restored_media, media_root, dirs_exist_ok=True)
        # بعد از بازیابی، مهاجرت‌های جامانده همان‌جا اجرا می‌شوند؛
        # تا زمانی که برنامه دوباره باز شود صفحه‌ها خطای ستون نمی‌دهند.
        connections.close_all()
        # دیتابیس قبلاً بازیابی شده است؛ خطای مهاجرت نباید بازیابی را «ناموفق» نشان دهد.
        try:
            applied = apply_pending_migrations()
            migration_error = ""
        except Exception as exc:  # noqa: BLE001 - در نتیجه بازیابی گزارش می‌شود
            applied = []
            migration_error = str(exc)
        path.unlink(missing_ok=True)
        result = {
            "summary": summary,
            "safety_backup": safety
            if safety is not None
            else {"name": "before-restore (SQLite snapshot)"},
            "migrations": applied,
            "migration_error": migration_error,
        }
        return result
    except Exception:
        # Keep the pending file only if validation failed; it can be retried/cancelled.
        raise


def apply_pending_migrations() -> list[str]:
    """مهاجرت‌های جامانده را با یک اتصال تازه اعمال می‌کند (بعد از بازیابی)."""
    from django.core.management import call_command
    from django.db import connections
    from django.db.migrations.executor import MigrationExecutor

    connections.close_all()
    executor = MigrationExecutor(connections["default"])
    plan = executor.migration_plan(executor.loader.graph.leaf_nodes())
    names = [f"{migration.app_label}.{migration.name}" for migration, backwards in plan if not backwards]
    if names:
        call_command("migrate", interactive=False, verbosity=0)
        from .bootstrap import ensure_initial_data

        ensure_initial_data()
    return names


def restore_backup(uploaded_file) -> dict:
    token, summary = save_pending_restore(uploaded_file)
    try:
        return apply_pending_restore(token)
    except Exception:
        clear_pending_restore(token)
        raise
