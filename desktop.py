"""اجرای حساب‌درای به‌صورت برنامه دسکتاپ.

یک سرور محلی فقط روی 127.0.0.1 بالا می‌آید و رابط کاربری در یک پنجره بومی
(pywebview / WebView2) نمایش داده می‌شود؛ نه تب مرورگر و نه نوار آدرس.

داده‌ها در پوشه کاربر ذخیره می‌شوند:
    %LOCALAPPDATA%\\Hesabdar
"""

from __future__ import annotations

import ctypes
import os
import socket
import subprocess
import sys
import threading
import time
import traceback
import urllib.request
from pathlib import Path

APP_TITLE = "حساب‌درای شخصی"
HOST = "127.0.0.1"


# --------------------------------------------------------------------- paths
def data_dir() -> Path:
    configured = os.environ.get("HESABDAR_DATA_DIR")
    if configured:
        return Path(configured)
    local = os.environ.get("LOCALAPPDATA")
    base = Path(local) if local else Path.home() / "AppData" / "Local"
    return base / "Hesabdar"


def configure_environment() -> Path:
    target = data_dir()
    (target / "media").mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    os.environ["HESABDAR_DATA_DIR"] = str(target)
    os.environ.setdefault("HESABDAR_DEBUG", "0")
    os.environ["HESABDAR_SERVE_MEDIA"] = "1"
    os.environ["HESABDAR_DESKTOP"] = "1"
    return target


def redirect_output(target: Path) -> None:
    """در حالت پنجره‌ای، خروجی خطا باید در فایل باشد نه کنسول ناموجود."""
    if not getattr(sys, "frozen", False):
        return
    log = open(target / "hesabdar.log", "a", encoding="utf-8", buffering=1)
    sys.stdout = log
    sys.stderr = log


# ------------------------------------------------------------------- helpers
def _claim_instance_lock(path: Path):
    """قفل فایلی سبک برای جلوگیری از باز شدن دو پنجره روی یک دیتابیس."""
    if not path.exists() or path.stat().st_size == 0:
        path.write_bytes(b"1")
    handle = open(path, "a+b")
    try:
        handle.seek(0)
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return handle
    except OSError:
        handle.close()
        return None


def _running_port(target: Path) -> int | None:
    try:
        port = int((target / "server-port.txt").read_text(encoding="utf-8").strip())
    except Exception:
        return None
    try:
        with urllib.request.urlopen(f"http://{HOST}:{port}/", timeout=2) as response:
            return port if response.status == 200 else None
    except Exception:
        return None


def _wait_running_port(target: Path, timeout: float = 15.0) -> int | None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        port = _running_port(target)
        if port:
            return port
        time.sleep(0.5)
    return None


def _fatal(message: str) -> None:
    if os.environ.get("HESABDAR_NO_WINDOW") == "1":
        print("FATAL:", message, file=sys.stderr, flush=True)
        return
    try:
        ctypes.windll.user32.MessageBoxW(None, message, APP_TITLE, 0x10)
    except Exception:
        pass


# -------------------------------------------------------------------- server
def start_server(port: int):
    import django

    django.setup()

    from django.contrib.staticfiles.handlers import StaticFilesHandler
    from django.core.management import call_command
    from django.core.wsgi import get_wsgi_application
    from django.db import connection
    from django.db.migrations.executor import MigrationExecutor

    # Backup must happen before any schema change. If it fails, do not migrate.
    try:
        executor = MigrationExecutor(connection)
        pending = executor.migration_plan(executor.loader.graph.leaf_nodes())
        db_file = Path(os.environ["HESABDAR_DATA_DIR"]) / "hesabdar.sqlite3"
        if pending and db_file.exists():
            from ledger.backup import create_backup

            create_backup("pre-update")
    except Exception as exc:
        raise RuntimeError(f"پشتیبان‌گیری پیش از به‌روزرسانی انجام نشد: {exc}") from exc

    call_command("migrate", interactive=False, verbosity=0)
    from ledger.bootstrap import ensure_initial_data

    ensure_initial_data()
    try:
        from ledger.backup import ensure_daily_backup

        ensure_daily_backup()
    except Exception as exc:
        # A failed automatic backup must be visible in the UI, not silently ignored.
        print(f"automatic backup failed: {exc}", flush=True)

    from socketserver import ThreadingMixIn
    from wsgiref.simple_server import WSGIRequestHandler, WSGIServer, make_server

    class QuietHandler(WSGIRequestHandler):
        def log_message(self, *args, **kwargs):  # noqa: D401 - quiet local log
            pass

    class ThreadedServer(ThreadingMixIn, WSGIServer):
        daemon_threads = True

    application = StaticFilesHandler(get_wsgi_application())
    # پورت ۰ یعنی سیستم‌عامل یک پورت آزاد (و مجاز) انتخاب می‌کند؛ روی ویندوز برخی بازه‌ها رزرو شده‌اند.
    httpd = make_server(
        HOST, port, application, server_class=ThreadedServer, handler_class=QuietHandler
    )
    threading.Thread(target=httpd.serve_forever, name="hesabdar-server", daemon=True).start()
    return httpd


def _wait_ready(url: str, timeout: float = 40.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=1.5) as response:
                if response.status == 200:
                    return True
        except Exception:
            time.sleep(0.3)
    return False


def _find_edge() -> str | None:
    candidates = [
        Path(os.environ.get("ProgramFiles(x86)", "C:/Program Files (x86)"))
        / "Microsoft/Edge/Application/msedge.exe",
        Path(os.environ.get("ProgramFiles", "C:/Program Files"))
        / "Microsoft/Edge/Application/msedge.exe",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft/Edge/Application/msedge.exe",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return None


# -------------------------------------------------------------------- window
def show_window(url: str) -> None:
    if os.environ.get("HESABDAR_NO_WINDOW") == "1":
        while True:
            time.sleep(3600)

    try:
        import webview

        webview.create_window(
            APP_TITLE,
            url,
            width=1280,
            height=880,
            min_size=(980, 640),
            text_select=True,
        )
        webview.start(
            private_mode=False,
            storage_path=str(data_dir() / "window"),
        )
        return
    except Exception:
        traceback.print_exc()

    edge = _find_edge()
    if edge:
        profile = data_dir() / "edge-profile"
        subprocess.run(
            [
                edge,
                f"--app={url}",
                "--window-size=1280,880",
                f"--user-data-dir={profile}",
                "--no-first-run",
                "--no-default-browser-check",
            ],
            check=False,
        )
        return

    import webbrowser

    webbrowser.open(url)
    while True:
        time.sleep(3600)


def main() -> int:
    target = configure_environment()
    redirect_output(target)

    lock = _claim_instance_lock(target / "instance.lock")
    if lock is None:
        # برنامه از قبل باز است؛ فقط پنجره همان نمونه را نشان بده.
        port = _wait_running_port(target)
        if not port:
            _fatal(
                "یک نمونه از برنامه از قبل باز است ولی پاسخ نمی‌دهد. "
                "آن را ببندید و دوباره تلاش کنید."
            )
            return 1
        show_window(f"http://{HOST}:{port}/")
        return 0

    try:
        httpd = start_server(0)
    except Exception:
        traceback.print_exc()
        _fatal("برنامه نتوانست پایگاه داده را آماده کند. فایل hesabdar.log را بررسی کنید.")
        return 1

    port = int(httpd.server_port)
    url = f"http://{HOST}:{port}/"
    if not _wait_ready(url):
        _fatal("سرور داخلی برنامه بالا نیامد. فایل hesabdar.log را بررسی کنید.")
        return 1

    (target / "server-port.txt").write_text(str(port), encoding="utf-8")
    try:
        show_window(url)
    except Exception:
        traceback.print_exc()
        _fatal("پنجره برنامه باز نشد. فایل hesabdar.log را بررسی کنید.")
        return 1
    finally:
        try:
            (target / "server-port.txt").unlink(missing_ok=True)
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception:
        traceback.print_exc()
        _fatal("خطای غیرمنتظره در اجرای برنامه. فایل hesabdar.log را بررسی کنید.")
        raise
