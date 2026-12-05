# Installation

## Requirements

- **Python 3.11 or newer** (developed on 3.12).
- Windows, macOS or Linux for the web version.
- The **desktop build is Windows-only** (pywebview + WebView2); Edge or Chrome is
  also needed to render invoice PDFs.
- No Node.js, no bundler, no database server and no internet connection are required
  for the accounting features. Internet is used only when you enable the optional AI
  features or send messages through a bot.

## 1. Clone and install

```bash
git clone <your-repository-url> accounting-management-system
cd accounting-management-system

python -m venv .venv
# Windows (Git Bash):        source .venv/Scripts/activate
# Windows (PowerShell):      .venv\Scripts\Activate.ps1
# macOS / Linux:             source .venv/bin/activate

pip install -r requirements.txt
```

On Windows without activating the environment:

```bash
.venv/Scripts/python.exe -m pip install -r requirements.txt
```

## 2. Create the database

```bash
python manage.py migrate
```

This creates `data/hesabdar.sqlite3` and a per-install session key in
`data/secret_key.txt`. Nothing else is required; there is no default login.

Optional sample data (every row is labelled "demo" so it can be removed later):

```bash
python manage.py seed_demo
python manage.py seed_demo --purge     # remove only the labelled demo rows
```

## 3. Run

```bash
python manage.py runserver 127.0.0.1:8000
```

Open <http://127.0.0.1:8000/>. For development with live static files:

```bash
HESABDAR_DEBUG=1 python manage.py runserver 127.0.0.1:8000
```

Never bind to `0.0.0.0`: this is a single-user local application.

## 4. First-run checklist

1. **Settings → store identity**: name, phone, address.
2. **Settings → operating mode**: `seller` (commission earner) or `owner` (the store's
   revenue is yours), then tick the confirmation box.
3. **Settings → commission rates**: partner rate and own-sale rate.
4. **Settings → sellers**: the "my own" seller must be marked, then add partners by
   their real names (they are never compiled into the code).
5. **Settings → POS devices**: add the terminals you actually use.
6. **Settings → AI (optional)**: Base URL, API key, model, vision model; then use
   **Test connection**.

## 5. Desktop build (Windows, optional)

```bash
.venv/Scripts/python.exe -m pip install -r requirements-desktop.txt
.venv/Scripts/python.exe scripts/make_icon.py
.venv/Scripts/python.exe -m PyInstaller Hesabdar.spec --noconfirm --clean
```

The app then runs from `dist/Hesabdar/`. The installer (`Hesabdar-Setup.exe`) is
built from `installer/setup.py`:

```bash
.venv/Scripts/python.exe -m PyInstaller --noconfirm --onefile --windowed --name Hesabdar-Setup \
  --icon assets/hesabdar.ico --add-data "dist/Hesabdar;app" \
  --add-data "installer/uninstall.ps1;." --add-data "installer/Uninstall.cmd;." \
  installer/setup.py
```

- Installs into `%LOCALAPPDATA%\Programs\Hesabdar` without administrator rights.
- Data stays in `%LOCALAPPDATA%\Hesabdar` and survives updates.
- Uninstall from the Start menu; `uninstall.ps1 -PurgeData` also removes the data.
- The produced binaries are **not code-signed**; SmartScreen may warn.

## 6. Verification

```bash
python manage.py check
python manage.py test ledger
```

The suite contains 238 tests covering money, commission, installments, cheques,
trust movements, imports, backup/restore, reports and AI error handling.

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| `no such column` after updating | run `python manage.py migrate` (a backup is taken automatically first) |
| Static files missing with `HESABDAR_DEBUG=0` | run `python manage.py collectstatic` or use the desktop build |
| Another instance already running message | one window per data folder; close the other window |
| PDF does not open in the desktop build | the PDF is saved to `Downloads`; Edge/Chrome renders it |
| Errors in the desktop build | see `%LOCALAPPDATA%\Hesabdar\hesabdar.log` |
