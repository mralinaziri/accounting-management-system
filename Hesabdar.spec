# -*- mode: python ; coding: utf-8 -*-
import os

import django
from PyInstaller.utils.hooks import collect_submodules

DJANGO_DIR = os.path.dirname(django.__file__)

hiddenimports = [
    "config.settings",
    "jdatetime",
    "django.contrib.humanize",
    "django.contrib.admin",
    "webview.platforms.winforms",
    "webview.platforms.edgechromium",
    "webview.platforms.mshtml",
    "clr",
    "pythonnet",
]
hiddenimports += collect_submodules("ledger")
hiddenimports += collect_submodules("jdatetime")

datas = [
    ("templates", "templates"),
    ("static", "static"),
    (os.path.join(DJANGO_DIR, "contrib", "admin", "templates"), "django/contrib/admin/templates"),
    (os.path.join(DJANGO_DIR, "contrib", "admin", "static"), "django/contrib/admin/static"),
    (os.path.join(DJANGO_DIR, "forms", "templates"), "django/forms/templates"),
]

a = Analysis(
    ["desktop.py"],
    pathex=[],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "numpy", "pandas", "matplotlib", "IPython"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Hesabdar",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon="assets/hesabdar.ico",
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="Hesabdar",
)
