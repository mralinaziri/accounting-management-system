"""نصب‌کننده حساب‌درای شخصی.

این فایل همراه پوشه ساخته‌شده برنامه (dist/Hesabdar) در یک EXE تک‌فایلی بسته می‌شود.
نصب کاملاً در پوشه کاربر انجام می‌شود و به دسترسی Administrator نیاز ندارد.
"""

from __future__ import annotations

import ctypes
import os
import shutil
import subprocess
import sys
import tempfile
import time
import winreg
from pathlib import Path

APP_NAME = "حساب‌درای شخصی"
APP_ID = "Hesabdar"
VERSION = "1.0.0"
EXE_NAME = "Hesabdar.exe"

LOCALAPPDATA = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
INSTALL_DIR = LOCALAPPDATA / "Programs" / "Hesabdar"
DATA_DIR = LOCALAPPDATA / "Hesabdar"
POWERSHELL = Path(os.environ.get("SystemRoot", r"C:\Windows")) / (
    "System32/WindowsPowerShell/v1.0/powershell.exe"
)

MB_YESNO = 0x00000004
MB_ICONQUESTION = 0x00000020
MB_ICONINFORMATION = 0x00000040
MB_ICONERROR = 0x00000010
IDYES = 6
CREATE_NO_WINDOW = 0x08000000
DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200


LOG_FILE = Path(tempfile.gettempdir()) / "hesabdar-setup.log"


def log(message: str) -> None:
    try:
        with LOG_FILE.open("a", encoding="utf-8") as handle:
            handle.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {message}\n")
    except Exception:
        pass


def message(text: str, flags: int) -> int:
    try:
        return int(ctypes.windll.user32.MessageBoxW(None, text, APP_NAME, flags))
    except Exception:
        return 0


def bundle_root() -> Path:
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))


def app_source() -> Path:
    source = bundle_root() / "app"
    if not (source / EXE_NAME).is_file():
        raise RuntimeError("فایل‌های برنامه در بسته نصب پیدا نشد.")
    return source


def is_running() -> bool:
    try:
        result = subprocess.run(
            ["tasklist", "/FI", f"IMAGENAME eq {EXE_NAME}"],
            capture_output=True,
            text=True,
            creationflags=CREATE_NO_WINDOW,
        )
        return EXE_NAME.lower() in (result.stdout or "").lower()
    except Exception:
        return False


def ps_quote(value: str) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def desktop_dir() -> Path:
    """مسیر واقعی دسکتاپ (ممکن است OneDrive باشد)."""
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders",
        ) as key:
            value = winreg.QueryValueEx(key, "Desktop")[0]
        resolved = Path(os.path.expandvars(value))
        if resolved.is_dir():
            return resolved
    except Exception:
        pass
    return Path(os.environ.get("USERPROFILE", Path.home())) / "Desktop"


def create_shortcut(lnk: Path, target: Path, arguments: str = "", description: str = "") -> bool:
    lnk.parent.mkdir(parents=True, exist_ok=True)
    # WScript.Shell روی برخی سیستم‌ها مسیر فارسی را ذخیره نمی‌کند؛
    # میانبر در پوشه لاتین ساخته و بعد با پایتون به مسیر نهایی منتقل می‌شود.
    staging = INSTALL_DIR / "_links"
    staging.mkdir(parents=True, exist_ok=True)
    temp_lnk = staging / ("shortcut-" + os.urandom(4).hex() + ".lnk")
    script = "\n".join(
        [
            "$ws = New-Object -ComObject WScript.Shell",
            f"$s = $ws.CreateShortcut({ps_quote(str(temp_lnk))})",
            f"$s.TargetPath = {ps_quote(str(target))}",
            f"$s.WorkingDirectory = {ps_quote(str(target.parent))}",
            f"$s.IconLocation = {ps_quote(str(INSTALL_DIR / EXE_NAME) + ',0')}",
            f"$s.Description = {ps_quote(description or APP_NAME)}",
            "$s.Save()",
        ]
    )
    with tempfile.NamedTemporaryFile(
        "w", suffix=".ps1", encoding="utf-8-sig", delete=False
    ) as handle:
        handle.write(script)
        script_path = handle.name
    try:
        result = subprocess.run(
            [str(POWERSHELL), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script_path],
            capture_output=True,
            creationflags=CREATE_NO_WINDOW,
        )
        stderr = (result.stderr or b"").decode("utf-8", "replace").strip()
        if temp_lnk.exists():
            shutil.move(str(temp_lnk), str(lnk))
            log(f"shortcut {lnk.name}: created (rc={result.returncode}) temp_err={stderr[:120]}")
        else:
            log(f"shortcut {lnk.name}: FAILED rc={result.returncode} err={stderr}")
    except Exception as exc:  # noqa: BLE001
        log(f"shortcut {lnk.name}: exception {exc}")
    finally:
        try:
            os.unlink(script_path)
        except OSError:
            pass
    return lnk.exists()


def write_support_files() -> None:
    for name in ("uninstall.ps1", "Uninstall.cmd"):
        source = bundle_root() / name
        if source.is_file():
            target = INSTALL_DIR / name
            # PowerShell 5.1 متن فارسی را فقط با BOM درست می‌خواند.
            target.write_text(source.read_text(encoding="utf-8-sig"), encoding="utf-8-sig")


def register_uninstaller() -> None:
    exe = INSTALL_DIR / EXE_NAME
    uninstall = INSTALL_DIR / "uninstall.ps1"
    size_kb = 0
    for path in INSTALL_DIR.rglob("*"):
        if path.is_file():
            try:
                size_kb += path.stat().st_size // 1024
            except OSError:
                pass
    with winreg.CreateKey(
        winreg.HKEY_CURRENT_USER,
        rf"Software\Microsoft\Windows\CurrentVersion\Uninstall\{APP_ID}",
    ) as key:
        values = {
            "DisplayName": APP_NAME,
            "DisplayVersion": VERSION,
            "Publisher": APP_NAME,
            "InstallLocation": str(INSTALL_DIR),
            "DisplayIcon": f"{exe},0",
            "UninstallString": f'"{POWERSHELL}" -NoProfile -ExecutionPolicy Bypass -File "{uninstall}"',
            "QuietUninstallString": f'"{POWERSHELL}" -NoProfile -ExecutionPolicy Bypass -File "{uninstall}"',
            "NoModify": 1,
            "NoRepair": 1,
            "EstimatedSize": size_kb,
        }
        for name, value in values.items():
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ if isinstance(value, str) else winreg.REG_DWORD, value)


def create_shortcuts() -> None:
    desktop = desktop_dir()
    programs = Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs"
    menu_dir = programs / APP_NAME
    exe = INSTALL_DIR / EXE_NAME
    log(f"shortcuts: desktop={desktop} menu={menu_dir}")
    create_shortcut(desktop / f"{APP_NAME}.lnk", exe, description=APP_NAME)
    create_shortcut(menu_dir / f"{APP_NAME}.lnk", exe, description=APP_NAME)
    create_shortcut(
        menu_dir / "حذف برنامه.lnk",
        INSTALL_DIR / "Uninstall.cmd",
        description="حذف حساب‌درای شخصی",
    )
    shutil.rmtree(INSTALL_DIR / "_links", ignore_errors=True)


def install() -> None:
    source = app_source()
    if INSTALL_DIR.exists():
        shutil.rmtree(INSTALL_DIR)
    INSTALL_DIR.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(source, INSTALL_DIR)
    write_support_files()
    register_uninstaller()
    create_shortcuts()


def launch() -> None:
    subprocess.Popen(
        [str(INSTALL_DIR / EXE_NAME)],
        cwd=str(INSTALL_DIR),
        creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP,
        close_fds=True,
    )


def main() -> int:
    silent = "--silent" in sys.argv
    no_launch = "--no-launch" in sys.argv

    if not silent:
        answer = message(
            f"«{APP_NAME}» روی همین کامپیوتر نصب شود؟\n\n"
            f"محل نصب: {INSTALL_DIR}\n"
            f"داده‌ها: {DATA_DIR}\n\n"
            "نیازی به دسترسی Administrator نیست. میانبر روی دسکتاپ و منوی شروع ساخته می‌شود.",
            MB_YESNO | MB_ICONQUESTION,
        )
        if answer != IDYES:
            return 1

    if is_running():
        if not silent:
            message(
                "برنامه از قبل باز است. ابتدا آن را ببندید و دوباره نصب کنید.\n"
                "داده‌های شما در پوشه کاربر باقی می‌ماند.",
                MB_ICONERROR,
            )
        return 2

    try:
        install()
    except Exception as exc:  # noqa: BLE001 - نمایش خطا به کاربر
        if not silent:
            message(f"نصب انجام نشد:\n{exc}", MB_ICONERROR)
        print(f"install failed: {exc}", file=sys.stderr)
        return 1

    if not silent:
        message(
            "نصب کامل شد.\n\n"
            f"میانبر «{APP_NAME}» روی دسکتاپ و در منوی شروع ساخته شد.\n"
            f"داده‌های شما در این مسیر نگهداری می‌شود:\n{DATA_DIR}",
            MB_ICONINFORMATION,
        )

    if not no_launch:
        launch()
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001
        message(f"خطای نصب:\n{exc}", MB_ICONERROR)
        raise
